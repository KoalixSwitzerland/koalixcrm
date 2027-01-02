# -*- coding: utf-8 -*-
"""
The one check that a write only refers to rows of its own workspace, used by the
REST view sets, the admin and the stock posting service.

Rows without a workspace (shared master data) may be referred to from anywhere.
"""
from __future__ import annotations

from typing import Any, Mapping

from django.db.models import Model, Q, QuerySet
from django.utils.translation import gettext_lazy as _

from koalixcrm.shared.governance import is_shared

#: ``(content type field, id field)`` pairs that form a generic reference.
_GENERIC_REFERENCES = (('content_type', 'object_id'), ('document_type', 'document_id'))

FOREIGN_REFERENCE_MESSAGE = _('This object does not exist in this workspace.')


def has_workspace_field(model: type[Model]) -> bool:
    return any(field.name == 'workspace' for field in model._meta.fields)


def own_or_shared(workspace: Any) -> Q:
    return Q(workspace=workspace) | Q(workspace__isnull=True)


def _is_foreign(value: Any, workspace: Any) -> bool:
    if isinstance(value, Model):
        return getattr(value, 'workspace_id', None) not in (None, workspace.pk)
    # Real collections only: a file is iterable too, and iterating reads it.
    if isinstance(value, (list, tuple, set, frozenset, QuerySet)):
        return any(_is_foreign(item, workspace) for item in value)
    return False


def _is_usable_nested(model: type[Model], name: str, value: Mapping, workspace: Any) -> bool:
    """A relation given as ``{"id": ...}``: the row has to exist and be usable."""
    field = next((f for f in model._meta.fields if f.name == name and f.is_relation), None)
    if field is None or value.get('id') is None:
        return True
    row = field.related_model._base_manager.filter(pk=value['id']).first()
    return row is not None and not _is_foreign(row, workspace)


def _is_usable_target(content_type: Any, object_id: Any, workspace: Any) -> bool:
    """A generic reference: rows that can be told apart by workspace, and
    shared master data."""
    target = content_type.model_class()
    if target is None:
        return False
    if not has_workspace_field(target):
        return is_shared(target) and target._base_manager.filter(pk=object_id).exists()
    row = target._base_manager.filter(pk=object_id).first()
    return row is not None and not _is_foreign(row, workspace)


def foreign_references(
    model: type[Model], data: Mapping[str, Any], workspace: Any, instance: Model | None = None
) -> list[str]:
    """Names of the entries of ``data`` that refer to something outside ``workspace``."""
    bad = []
    for name, value in data.items():
        if name == 'workspace':
            continue
        if isinstance(value, Mapping):
            if not _is_usable_nested(model, name, value, workspace):
                bad.append(name)
        elif _is_foreign(value, workspace):
            bad.append(name)
    for type_field, id_field in _GENERIC_REFERENCES:
        if type_field not in data and id_field not in data:
            continue
        content_type = data.get(type_field, getattr(instance, type_field, None))
        object_id = data.get(id_field, getattr(instance, id_field, None))
        if content_type is not None and object_id is not None:
            if not _is_usable_target(content_type, object_id, workspace):
                bad.append(id_field)
    return bad
