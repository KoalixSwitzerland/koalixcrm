# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from rest_framework import serializers

from koalixcrm.products.models.attribute_definition import GLOBAL_GROUP_MESSAGE, AttributeDefinition
from koalixcrm.products.models.choices import AttributeDataType
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class AttributeDefinitionJSONSerializer(StrictModelSerializer):
    enum_values = serializers.JSONField(required=False, allow_null=True)

    class Meta:
        model = AttributeDefinition
        fields = (
            'id', 'workspace', 'scope', 'key', 'canonical_key', 'label', 'data_type',
            'unit', 'group', 'order', 'min_value', 'max_value', 'regex', 'enum_values',
            'is_localized', 'is_required', 'is_multivalued',
        )
        read_only_fields = ('workspace', 'scope')

    def validate_group(self, group):
        # A new definition belongs to a workspace; only a stored one can be shared.
        if self.instance is not None and not self.instance.accepts_group(group):
            raise serializers.ValidationError(GLOBAL_GROUP_MESSAGE)
        return group

    def validate_enum_values(self, value: Any) -> list:
        # An emptied input counts as an empty list.
        if value in (None, '', {}):
            return []
        if not isinstance(value, list):
            raise serializers.ValidationError('A list of values is expected.')
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        data_type = attrs.get('data_type', getattr(self.instance, 'data_type', None))
        enum_values = attrs.get('enum_values', getattr(self.instance, 'enum_values', None))
        if data_type == AttributeDataType.ENUM and not enum_values:
            raise serializers.ValidationError(
                {'enum_values': ['An enum attribute definition requires at least one value.']})
        return attrs
