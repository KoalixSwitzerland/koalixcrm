from __future__ import annotations

from typing import Any

from rest_framework import serializers

from koalixcrm.reporting.models.resource import Resource
from koalixcrm.reporting.models.resource_manager import ResourceManager
from koalixcrm.reporting.models.resource_type import ResourceType
from koalixcrm.reporting.serializers.resource_manager_serializer import (
    OptionResourceManagerJSONSerializer,
)
from koalixcrm.reporting.serializers.resource_type_serializer import (
    OptionResourceTypeJSONSerializer,
)
from koalixcrm.shared.serializer_relations import apply_update, require_ids


class OptionResourceJSONSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    resource_type = OptionResourceTypeJSONSerializer(required=False, read_only=True)
    resource_manager = OptionResourceManagerJSONSerializer(read_only=True)

    class Meta:
        model = Resource
        fields = ('id',
                  'resource_type',
                  'resource_manager')


class ResourceJSONSerializer(serializers.ModelSerializer):
    resource_type = OptionResourceTypeJSONSerializer()
    resource_manager = OptionResourceManagerJSONSerializer()

    class Meta:
        model = Resource
        fields = ('id',
                  'resource_type',
                  'resource_manager')

    def create(self, validated_data: dict[str, Any]) -> Resource:
        resource = Resource()
        if 'workspace' in validated_data:
            resource.workspace = validated_data.pop('workspace')
        require_ids(validated_data, ('resource_type', 'resource_manager'))
        return self.update(resource, validated_data)

    def update(self, resource: Resource, validated_data: dict[str, Any]) -> Resource:
        return apply_update(resource, validated_data, {
            'resource_type': ResourceType, 'resource_manager': ResourceManager})
