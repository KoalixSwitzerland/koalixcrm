# -*- coding: utf-8 -*-
"""Admin side of ``contracts.document_access`` for the rows of a document or contract."""
from __future__ import annotations

from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest

from koalixcrm.contracts.document_access import documents_q, may, restrict_to_documents
from koalixcrm.contracts.models.commercial_document import CommercialDocument


class ParentRightInline:
    """An inline of rows without rights of their own: it asks for the right on
    the model of the page it sits on."""

    def _may_parent(self, request: HttpRequest, action: str) -> bool:
        opts = self.parent_model._meta
        return request.user.has_perm(f'{opts.app_label}.{action}_{opts.model_name}')

    def has_view_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self._may_parent(request, 'view') and super().has_view_permission(request, obj)

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self._may_parent(request, 'change') and super().has_add_permission(request, obj)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self._may_parent(request, 'change') and super().has_change_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self._may_parent(request, 'change') and super().has_delete_permission(request, obj)


class DocumentRowAdminMixin:
    """The admin of a model whose rows hang on a document."""

    def get_queryset(self, request: HttpRequest) -> Any:
        return restrict_to_documents(super().get_queryset(request), request.user, 'view', 'commercial_document__')

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return (obj is None or may(request.user, 'change', obj.commercial_document)) \
            and super().has_change_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return (obj is None or may(request.user, 'change', obj.commercial_document)) \
            and super().has_delete_permission(request, obj)

    def formfield_for_foreignkey(self, db_field: Any, request: HttpRequest, **kwargs: Any) -> Any:
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.related_model is CommercialDocument:
            field.queryset = field.queryset.filter(documents_q(request.user, 'change'))
        return field

    def save_model(self, request: HttpRequest, obj: Any, form: Any, change: bool) -> None:
        if not may(request.user, 'change', obj.commercial_document):
            raise PermissionDenied
        super().save_model(request, obj, form, change)
