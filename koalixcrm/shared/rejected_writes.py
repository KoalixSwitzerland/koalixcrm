# -*- coding: utf-8 -*-
"""A faulty write over REST is refused with HTTP 400 in DRF field-error form.

For the serializers: :class:`StrictModelSerializer` / :class:`StrictInputMixin`
refuse unknown fields and changed read-only fields.

For the view sets: :class:`RejectedWritesViewSetMixin` validates the
uniqueness and check constraints of the model before the write and again when
the database refuses it, answers the ``ValidationError`` of a service with its
field keys and reads the input of actions through a serializer.

References into nothing or into another workspace are refused by
``workspace_guard``.
"""
from __future__ import annotations

from typing import Any, Mapping

from django.core.exceptions import FieldDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.db.models import F, Model, Q, UniqueConstraint
from django.utils.translation import gettext as _
from rest_framework import serializers
from rest_framework.fields import SkipField, empty
from rest_framework.settings import api_settings

from koalixcrm.shared.write_transaction import write_transaction

from koalixcrm.shared.permissions import WorkspaceMembershipPermission

#: Decided by the backend; what a client sends for them is ignored.
_SERVER_DECIDED = frozenset({'workspace', 'scope'})
#: Sent along by HTML forms; not a field of any resource.
_FORM_FIELDS = frozenset({'csrfmiddlewaretoken'})


class StrictInputMixin:
    """Serializer mixin: nothing a client sends is dropped silently."""

    def to_internal_value(self, data: Any) -> Any:
        if isinstance(data, Mapping):
            errors = self._refused_input(data)
            if errors:
                raise serializers.ValidationError(errors)
        return super().to_internal_value(data)

    def get_unique_together_validators(self) -> list:
        # The model constraints are validated by the view set, with the
        # workspace, and answered on a field.
        return []

    def _refused_input(self, data: Mapping) -> dict[str, list[str]]:
        errors = {}
        for name in data:
            if name in _SERVER_DECIDED or name in _FORM_FIELDS:
                continue
            field = self.fields.get(name)
            if field is None:
                errors[name] = [_('Unknown field.')]
            elif field.read_only and not self._is_stored_value(field, data[name]):
                errors[name] = [_('This field cannot be written.')]
        return errors

    def _is_stored_value(self, field: serializers.Field, value: Any) -> bool:
        if self.instance is None:
            return False
        try:
            stored = field.get_attribute(self.instance)
        except SkipField:
            return False
        shown = None if stored is None else field.to_representation(stored)
        if value == shown:
            return True
        if value is None or shown is None:
            return False
        if isinstance(shown, (int, str)) and str(value) == str(shown):
            return True
        # The same value in another spelling, such as "1" for "1.0000".
        try:
            return field.to_internal_value(value) == stored
        except (serializers.ValidationError, DjangoValidationError, AssertionError, NotImplementedError,
                TypeError, ValueError):
            return False


class StrictModelSerializer(StrictInputMixin, serializers.ModelSerializer):
    pass


class NoInput(StrictInputMixin, serializers.Serializer):
    """Input of an action that takes none."""


def field_errors(error: DjangoValidationError) -> dict[str, list[str]]:
    """The messages of ``error`` under its field keys."""
    if not hasattr(error, 'error_dict'):
        return {api_settings.NON_FIELD_ERRORS_KEY: error.messages}
    return {
        api_settings.NON_FIELD_ERRORS_KEY if name == '__all__' else name: messages
        for name, messages in error.message_dict.items()
    }


def _names_in(condition: Q) -> list[str]:
    names = []
    for child in condition.children:
        found = _names_in(child) if isinstance(child, Q) else [child[0].split('__')[0]]
        names.extend(name for name in found if name not in names)
    return names


def _names_of(expressions: Any) -> list[str]:
    """The fields an expression constraint is made of."""
    names = []
    for expression in expressions:
        if isinstance(expression, F):
            names.append(expression.name)
        elif hasattr(expression, 'get_source_expressions'):
            names.extend(_names_of(expression.get_source_expressions()))
    return names


def violations(row: Model, client_fields: list[str]) -> dict[str, list[str]]:
    """The unique and check constraints ``row`` would violate, each under the
    last field of the constraint that the client can set. No message contains a
    stored value."""
    errors: dict[str, list[str]] = {}

    def add(names: Any, message: str) -> None:
        settable = [name for name in names if name in client_fields]
        key = settable[-1] if settable else api_settings.NON_FIELD_ERRORS_KEY
        errors.setdefault(key, []).append(message)

    try:
        row.validate_unique()
    except DjangoValidationError as error:
        for name in error.message_dict:
            add([name], _('This value is already in use.'))
    for constraint in row._meta.constraints:
        try:
            constraint.validate(type(row), row)
        except DjangoValidationError:
            if isinstance(constraint, UniqueConstraint):
                add(constraint.fields or _names_of(constraint.expressions), _('This value is already in use.'))
            else:
                names = _names_in(constraint.condition)
                add(names, _('This combination of values is not allowed: %(fields)s.') % {'fields': ', '.join(names)})
    return errors


def _candidate(serializer: serializers.ModelSerializer, server_values: dict) -> Model:
    """The row as the write would leave it, without saving it."""
    model = serializer.Meta.model
    instance = serializer.instance
    row = model() if instance is None else model._base_manager.get(pk=instance.pk)
    for name, value in {**serializer.validated_data, **server_values}.items():
        if value is empty:
            continue
        try:
            field = model._meta.get_field(name)
        except FieldDoesNotExist:
            continue
        if not field.concrete or field.many_to_many:
            continue
        if field.is_relation and isinstance(value, Mapping):
            # A relation given as {"id": ...}.
            if value.get('id') is not None or field.null:
                setattr(row, field.attname, value.get('id'))
            continue
        setattr(row, name, value)
    return row


class RejectedWritesViewSetMixin:
    """View set mixin; it comes before ``WorkspaceScopedViewSetMixin``."""

    #: Action name to the serializer of its input; an action not named takes none.
    input_serializers: dict[str, type] = {}

    def perform_create(self, serializer: serializers.ModelSerializer) -> None:
        self._write_or_refuse(serializer, super().perform_create)

    def perform_update(self, serializer: serializers.ModelSerializer) -> None:
        self._write_or_refuse(serializer, super().perform_update)

    def _write_or_refuse(self, serializer: serializers.ModelSerializer, write: Any) -> None:
        workspace = None
        if hasattr(self, '_resolve_workspace'):
            workspace = self._resolve_workspace()
            if workspace is not None:
                # First, so that no later answer depends on a foreign row.
                self._refuse_foreign_references(serializer, workspace)
        self._refuse_violations(serializer, workspace)
        try:
            with write_transaction():
                write(serializer)
        except IntegrityError:
            # A parallel write was first. Anything else stays an error.
            self._refuse_violations(serializer, workspace)
            raise

    def _refuse_violations(self, serializer: serializers.ModelSerializer, workspace: Any) -> None:
        server_values = {} if workspace is None else self._server_values(serializer, workspace)
        client_fields = [field.source for field in serializer.fields.values() if not field.read_only]
        errors = violations(_candidate(serializer, server_values), client_fields)
        if errors:
            raise serializers.ValidationError(errors)

    def action_input(self) -> dict:
        """The validated input of the running action."""
        input_class = self.input_serializers.get(self.action, NoInput)
        serializer = input_class(data=self.request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    def handle_exception(self, exc: Exception) -> Any:
        if isinstance(exc, DjangoValidationError):
            exc = serializers.ValidationError(field_errors(exc))
        return super().handle_exception(exc)


class ReadOnlyResourceMixin:
    """View set mixin for a resource that is never written over REST: every
    write is answered with 405, whatever rights the caller has."""

    http_method_names = ['get', 'head', 'options']

    def check_permissions(self, request: Any) -> None:
        # Before the model right, which nobody holds for these resources, and
        # after the workspace: without a role in it the answer stays 403.
        if (request.user.is_authenticated and request.method.lower() not in self.http_method_names
                and WorkspaceMembershipPermission().has_permission(request, self)):
            self.http_method_not_allowed(request)
        super().check_permissions(request)
