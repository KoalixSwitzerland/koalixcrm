# -*- coding: utf-8 -*-
from __future__ import annotations

from rest_framework import serializers

from koalixcrm.products.models.attribute_definition import GLOBAL_GROUP_MESSAGE, AttributeDefinition
from koalixcrm.products.serializers.unique_key import UniqueKeyInWorkspaceMixin


class AttributeDefinitionJSONSerializer(UniqueKeyInWorkspaceMixin, serializers.ModelSerializer):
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
