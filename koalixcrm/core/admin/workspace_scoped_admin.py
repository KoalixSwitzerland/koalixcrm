# -*- coding: utf-8 -*-
"""
Admin side of the workspace separation: mixins for models with a ``workspace``
and for those reaching it through a relation, for workspaces and roles, and for
shared master data.

CR-9 §9.5.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django import forms
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from koalixcrm.core.access import user_workspaces
from koalixcrm.core.admin.action_permissions import ActionPermissionsMixin
from koalixcrm.core.own_rows import own_choices, restrict_to_own
from koalixcrm.core.role_policy import calculated_models
from koalixcrm.shared.governance import is_shared
from koalixcrm.shared.workspace_guard import (
    FOREIGN_REFERENCE_MESSAGE,
    foreign_references,
    has_workspace_field,
    own_or_shared,
)

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet
    from django.forms import ModelForm
    from django.http import HttpRequest


def _bind_to_workspace(form: Any, workspace_id: Any, superuser: bool) -> None:
    """A new row of ``form`` belongs to ``workspace_id``, which nobody chooses.
    The scope stays a choice of superusers."""
    row = form.instance
    if row.workspace_id is None and getattr(row, 'scope', None) != 'GLOBAL':
        row.workspace_id = workspace_id
    if 'workspace' in form.fields:
        form.fields['workspace'].disabled = True
        form.fields['workspace'].widget = forms.HiddenInput()
        form.initial['workspace'] = row.workspace_id
    if 'scope' in form.fields and not superuser:
        form.fields['scope'].disabled = True


def _bound_form(form_class: type, workspace: Any, superuser: bool) -> type:
    class WorkspaceBoundForm(form_class):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            _bind_to_workspace(self, workspace.pk, superuser)

        def _get_validation_exclusions(self) -> set:
            # Unique constraints that contain the workspace are checked, too.
            exclusions = super()._get_validation_exclusions()
            if self.instance.workspace_id is not None:
                exclusions.discard('workspace')
            return exclusions

        def _post_clean(self) -> None:
            # The chosen scope decides whether there is a workspace at all, and
            # the model validation has to see the result.
            scope = self.cleaned_data.get('scope')
            if scope is not None:
                is_global = scope == 'GLOBAL'
                self.instance.workspace_id = None if is_global else self.instance.workspace_id or workspace.pk
                if 'workspace' in self.cleaned_data:
                    self.cleaned_data['workspace'] = None if is_global else (
                        self.cleaned_data['workspace'] or workspace)
            super()._post_clean()

    return WorkspaceBoundForm


def _bound_formset(formset_class: type, active: Any, superuser: bool) -> type:
    """Inline rows belong to the workspace of their parent, taken from the
    parent as it is about to be saved: a new one has it from its own form."""

    class RowForm(formset_class.form):
        def clean(self) -> Any:
            cleaned = super().clean()
            # Inline rows are saved without ``save_model``.
            if self.has_changed() and self.instance.workspace_id is not None:
                foreign = foreign_references(
                    type(self.instance), cleaned, self.instance.workspace, self.instance)
                for name in foreign:
                    self.add_error(name if name in self.fields else None, FOREIGN_REFERENCE_MESSAGE)
            return cleaned

        def _get_validation_exclusions(self) -> set:
            # Unique constraints that contain the workspace are checked, too.
            exclusions = super()._get_validation_exclusions()
            if self.instance.workspace_id is not None:
                exclusions.discard('workspace')
            return exclusions

    class ParentWorkspaceFormSet(formset_class):
        form = RowForm

        def add_fields(self, form: Any, index: Any) -> None:
            super().add_fields(form, index)
            workspace_id = getattr(self.instance, 'workspace_id', None) or getattr(active, 'pk', None)
            _bind_to_workspace(form, workspace_id, superuser)

    return ParentWorkspaceFormSet


def _is_within_reach(request: HttpRequest, obj: Any, action: str) -> bool:
    if obj is None:
        return True
    return restrict_to_own(type(obj)._base_manager.filter(pk=obj.pk), request.user, action).exists()


class OwnRowsInline:
    """An inline that lists only the rows the role reaches."""

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        return restrict_to_own(super().get_queryset(request), request.user)


class _ScopedChoices(ActionPermissionsMixin):
    """Choice fields offer rows of the active workspace and shared ones, and own
    rows only where the role says so."""

    def get_deleted_objects(self, objs: Any, request: HttpRequest) -> tuple:
        deleted, counts, rights_needed, protected = super().get_deleted_objects(objs, request)
        # Calculated rows go with the row they are calculated from. Nobody has
        # a right to delete them, and none is needed for this.
        calculated = {str(model._meta.verbose_name) for model in calculated_models()}
        rights_needed = {name for name in rights_needed if str(name) not in calculated}
        return deleted, counts, rights_needed, protected

    def formfield_for_foreignkey(self, db_field: Any, request: HttpRequest, **kwargs: Any) -> Any:
        active = getattr(request, 'active_workspace', None)
        related = db_field.related_model
        if active is not None and related is not None and has_workspace_field(related):
            kwargs['queryset'] = related._default_manager.filter(own_or_shared(active))
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if field is not None:
            field.queryset = own_choices(field.queryset, request.user, self.model, db_field.name, 'add')
        return field

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        return restrict_to_own(super().get_queryset(request), request.user)

    # A user may see more rows than he may change: one role reads all, another
    # writes his own.
    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return super().has_change_permission(request, obj) and _is_within_reach(request, obj, 'change')

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return super().has_delete_permission(request, obj) and _is_within_reach(request, obj, 'delete')

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[Any]) -> None:
        if restrict_to_own(queryset, request.user, 'delete').count() != queryset.count():
            raise PermissionDenied('Only own rows may be deleted.')
        super().delete_queryset(request, queryset)


class WorkspaceScopedModelAdmin(_ScopedChoices):
    """Mixin to scope ModelAdmin to the request's active workspace."""

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        active = getattr(request, 'active_workspace', None)
        if active is None:
            return qs.none()
        return qs.filter(own_or_shared(active))

    def get_list_filter(self, request: HttpRequest) -> Any:
        # The filter would list the names of all workspaces.
        filters = super().get_list_filter(request)
        if request.user.is_superuser:
            return filters
        return [item for item in filters if item != 'workspace']

    def get_form(self, request: HttpRequest, obj: Any = None, change: bool = False, **kwargs: Any) -> type:
        form = super().get_form(request, obj, change=change, **kwargs)
        active = getattr(request, 'active_workspace', None)
        if active is None:
            return form
        return _bound_form(form, active, request.user.is_superuser)

    def get_formsets_with_inlines(self, request: HttpRequest, obj: Any = None) -> Any:
        active = getattr(request, 'active_workspace', None)
        for formset, inline in super().get_formsets_with_inlines(request, obj):
            if has_workspace_field(formset.model):
                formset = _bound_formset(formset, active, request.user.is_superuser)
            yield formset, inline

    def save_model(self, request: HttpRequest, obj: Model, form: ModelForm, change: bool) -> None:
        active = getattr(request, 'active_workspace', None)

        # Assign workspace if not yet set; GLOBAL rows have none.
        if obj.workspace_id is None and getattr(obj, 'scope', None) != 'GLOBAL':
            if active is None:
                raise PermissionDenied('No active workspace.')
            obj.workspace_id = active.id

        # Validate the object and what it refers to against the active workspace.
        if active is not None:
            shared_by_superuser = request.user.is_superuser and is_shared(type(obj), obj)
            if obj.workspace_id != active.id and not shared_by_superuser:
                raise PermissionDenied(
                    'Object workspace does not match the active workspace.'
                )
            # Unset relations, such as the parent link of a new row, are skipped.
            references = {
                field.name: getattr(obj, field.name)
                for field in obj._meta.fields
                if field.name != 'workspace' and (not field.is_relation or getattr(obj, field.attname) is not None)
            }
            foreign = foreign_references(type(obj), references, active)
            if foreign:
                raise PermissionDenied(
                    f'Not part of the active workspace: {", ".join(foreign)}.'
                )

        super().save_model(request, obj, form, change)


class WorkspaceRowsInline:
    """For an inline on data shared by all workspaces: it lists and creates only
    rows of the active workspace, and is read-only together with its parent."""

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        active = getattr(request, 'active_workspace', None)
        qs = super().get_queryset(request)
        return qs.none() if active is None else qs.filter(workspace=active)

    def get_formset(self, request: HttpRequest, obj: Any = None, **kwargs: Any) -> type:
        formset = super().get_formset(request, obj, **kwargs)
        return _bound_formset(formset, getattr(request, 'active_workspace', None), request.user.is_superuser)

    def _writable(self, request: HttpRequest, obj: Any) -> bool:
        parent = self.admin_site._registry[self.parent_model]
        return (getattr(request, 'active_workspace', None) is not None
                and parent.has_change_permission(request, obj))

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self._writable(request, obj) and super().has_add_permission(request, obj)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self._writable(request, obj) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self._writable(request, obj) and super().has_delete_permission(request, obj)


class RelationScopedModelAdmin(_ScopedChoices):
    """For models that reach their workspace through a relation. Without an
    active workspace nothing is shown."""

    #: Path from the model to its workspace.
    workspace_lookup: str

    def visible_in(self, workspace: Any) -> Q:
        return Q(**{self.workspace_lookup: workspace})

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        qs = super().get_queryset(request)
        active = getattr(request, 'active_workspace', None)
        return qs.none() if active is None else qs.filter(self.visible_in(active))


class SuperuserWritesAdmin:
    """Only superusers add, change and delete, whatever rights were handed out."""

    def has_add_permission(self, request: HttpRequest) -> bool:
        return request.user.is_superuser and super().has_add_permission(request)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return request.user.is_superuser and super().has_change_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return request.user.is_superuser and super().has_delete_permission(request, obj)


class SuperuserManagedAdmin(SuperuserWritesAdmin):
    """Workspaces and roles: read with the model right and only for the own
    workspaces, managed by superusers."""

    #: Path from the model to its workspace.
    workspace_lookup = 'workspace'

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        return qs.filter(**{f'{self.workspace_lookup}__in': user_workspaces(request.user)})

    def get_list_filter(self, request: HttpRequest) -> Any:
        filters = super().get_list_filter(request)
        if request.user.is_superuser:
            return filters
        return [item for item in filters if item != 'workspace']


class SharedMasterDataAdmin:
    """Admin side of ``shared.governance.SHARED_MASTER_DATA``."""

    def _is_reserved(self, request: HttpRequest, obj: Any = None) -> bool:
        return not request.user.is_superuser and is_shared(self.model, obj)

    def has_add_permission(self, request: HttpRequest) -> bool:
        return not self._is_reserved(request) and super().has_add_permission(request)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return not self._is_reserved(request, obj) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return not self._is_reserved(request, obj) and super().has_delete_permission(request, obj)
