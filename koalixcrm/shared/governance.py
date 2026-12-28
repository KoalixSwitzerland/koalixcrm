# -*- coding: utf-8 -*-
"""Master-data governance registry (ADR-0024 §2).

Splits the products/stock domain into two classes with very different blast
radii:

* **schema models** define the vocabulary — what a product *is*. A mistake
  here is structural: it affects every product bound to the affected set,
  compounds silently, and is only repairable by migrating live tenant data.
* **instance models** carry the data itself. A mistake here is local, cheap
  and self-correcting.

Write access to the first class is granted separately from, and far more
sparingly than, the second. Many people create products; very few define
what a product is.

**Why Django model permissions rather than the `Role` enum.**
`core.access.permissions_for_role()` and `effective_roles()` look like the
natural home for this, but neither is consumed by anything outside its own
tests — the enum is currently decorative. Real enforcement runs through
`ModelPermissionsWithListView` (DRF's `DjangoModelPermissions`) against
Django's per-model permissions, in both the admin and the API. Expressing
the split there means it is enforced the day it lands rather than the day
someone wires the roles up.
"""
from __future__ import annotations

from django.apps import apps
from rest_framework import permissions

#: Models that define vocabulary rather than carry data (ADR-0024 §2).
#: `(app_label, model_name)`, lower-cased to match Django's own conventions.
SCHEMA_MODELS: frozenset[tuple[str, str]] = frozenset({
    ('products', 'attributedefinition'),
    ('products', 'attributegroup'),
    ('products', 'attributeset'),
    ('products', 'attributesetgroup'),
    ('products', 'attributesetdefault'),
    ('products', 'attributevalidationrule'),
    ('products', 'classification'),
    ('products', 'classificationnode'),
    ('products', 'productattributemapping'),
})

#: Domains the schema/instance split is defined over. Models outside these
#: apps are out of scope and are neither schema nor instance here.
GOVERNED_APP_LABELS: frozenset[str] = frozenset({'products', 'stock'})

#: Django group holding write access to the vocabulary.
SCHEMA_AUTHOR_GROUP = 'catalog-schema-authors'

#: Django group holding write access to catalogue and stock data, and
#: read-only access to the vocabulary that shapes it.
DATA_EDITOR_GROUP = 'catalog-data-editors'

_WRITE_PERMISSIONS = ('add', 'change', 'delete')
_READ_PERMISSION = 'view'


def is_schema_model(model) -> bool:
    """True when `model` defines vocabulary rather than carrying data."""
    meta = model._meta
    return (meta.app_label, meta.model_name) in SCHEMA_MODELS


def governed_models() -> list:
    """Every concrete model in the governed apps, schema and instance alike."""
    return [
        model
        for app_label in sorted(GOVERNED_APP_LABELS)
        for model in apps.get_app_config(app_label).get_models()
    ]


def schema_models() -> list:
    return [model for model in governed_models() if is_schema_model(model)]


def instance_models() -> list:
    return [model for model in governed_models() if not is_schema_model(model)]


def unknown_schema_entries() -> set[tuple[str, str]]:
    """Entries in `SCHEMA_MODELS` that match no installed model.

    A rename that leaves a stale entry behind would silently drop that model
    back into the permissive class, so this is asserted rather than assumed.
    """
    installed = {(m._meta.app_label, m._meta.model_name) for m in governed_models()}
    return set(SCHEMA_MODELS) - installed


#: Master data shared by all workspaces, read by everybody with the model right
#: and written by superusers only, over REST and in the admin. For a model with
#: a ``workspace`` field only the rows without a workspace are shared.
SHARED_MASTER_DATA: frozenset[tuple[str, str]] = frozenset({
    ('core', 'currency'),
    ('core', 'tax'),
    ('core', 'unit'),
    ('products', 'attributedefinition'),
    ('products', 'attributegroup'),
    ('products', 'classification'),
    ('products', 'classificationnode'),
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
