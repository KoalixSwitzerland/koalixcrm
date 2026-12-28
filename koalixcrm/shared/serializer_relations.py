"""Writing the relations that REST clients send as ``{"id": ...}``."""
from __future__ import annotations

from typing import Any

from django.utils.translation import gettext as _
from rest_framework import serializers


def apply_update(instance: Any, validated_data: dict[str, Any], relations: dict[str, Any]) -> Any:
    """Sets what the request contains on ``instance`` and saves it. What a
    partial update leaves out stays as it is.

    ``relations`` maps a field name to the model of the referenced row. A
    reference without an id empties a field that may be empty."""
    for name, value in validated_data.items():
        if name not in relations:
            setattr(instance, name, value)
        elif value and value.get('id'):
            setattr(instance, name, relations[name].objects.get(id=value['id']))
        elif instance._meta.get_field(name).null:
            setattr(instance, name, None)
        else:
            require_ids(validated_data, (name,))
    instance.save()
    return instance


def require_ids(data: dict[str, Any], names: Any) -> None:
    """Refuses a relation of ``names`` that is missing in ``data`` or has no id."""
    missing = [name for name in names if not (data.get(name) or {}).get('id')]
    if missing:
        raise serializers.ValidationError({name: [_('The id is required.')] for name in missing})
