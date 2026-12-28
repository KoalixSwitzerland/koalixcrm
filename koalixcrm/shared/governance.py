# -*- coding: utf-8 -*-
"""Shared master data: rows that belong to no workspace (ADR-0024)."""
from __future__ import annotations

from rest_framework import permissions

#: Master data shared by all workspaces, read by everybody with the model right
#: and written by superusers only, over REST and in the admin. For a model with
#: a ``workspace`` field only the rows without a workspace are shared.
#: `(app_label, model_name)`, lower-cased to match Django's own conventions.
SHARED_MASTER_DATA: frozenset[tuple[str, str]] = frozenset({
    ('core', 'currency'),
    ('core', 'tax'),
    ('core', 'unit'),
    ('products', 'attributedefinition'),
    ('products', 'attributegroup'),
    ('products', 'classification'),
    ('products', 'classificationnode'),
    ('reporting', 'agreementstatus'),
    ('reporting', 'agreementtype'),
    ('reporting', 'estimationstatus'),
    ('reporting', 'projectlinktype'),
    ('reporting', 'projectstatus'),
    ('reporting', 'reportingperiodstatus'),
    ('reporting', 'resourcetype'),
    ('reporting', 'tasklinktype'),
    ('reporting', 'taskstatus'),
    ('stock', 'movementreasoncode'),
})


def is_shared(model, row=None) -> bool:
    """True when ``row``, or every row of ``model``, is shared master data."""
    meta = model._meta
    if (meta.app_label, meta.model_name) not in SHARED_MASTER_DATA:
        return False
    if any(field.name == 'workspace' for field in meta.fields):
        return row is not None and row.workspace_id is None
    return True


class SharedMasterDataPermission(permissions.BasePermission):
    """REST side of :data:`SHARED_MASTER_DATA`."""

    message = 'Shared master data is changed by superusers only.'

    def has_permission(self, request, view) -> bool:
        model = getattr(getattr(view, 'queryset', None), 'model', None)
        if request.method in permissions.SAFE_METHODS or request.user.is_superuser or model is None:
            return True
        return not is_shared(model)

    def has_object_permission(self, request, view, obj) -> bool:
        if request.method in permissions.SAFE_METHODS or request.user.is_superuser:
            return True
        return not is_shared(type(obj), obj)
