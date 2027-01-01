from __future__ import annotations

from typing import Any

from rest_framework import serializers

from koalixcrm.djangoUserExtension.models.user_extension import UserExtension
from koalixcrm.djangoUserExtension.serializers.user_extension_rest import (
    OptionUserExtensionJSONSerializer,
)
from koalixcrm.reporting.models.resource_manager import ResourceManager


class OptionResourceManagerJSONSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    user = OptionUserExtensionJSONSerializer(read_only=True)

    class Meta:
        model = ResourceManager
        fields = ('id',
                  'user',)


class ResourceManagerJSONSerializer(serializers.ModelSerializer):
    user = OptionUserExtensionJSONSerializer()

    class Meta:
        model = ResourceManager
        fields = ('id',
                  'user',)

    def create(self, validated_data: dict[str, Any]) -> ResourceManager:
        resource_manager = ResourceManager()
        if 'workspace' in validated_data:
            resource_manager.workspace = validated_data.pop('workspace')
        return self.update(resource_manager, validated_data)

    def update(self, resource_manager: ResourceManager, validated_data: dict[str, Any]) -> ResourceManager:
        user = validated_data.get('user')
        if user and user.get('id'):
            resource_manager.user = UserExtension.objects.get(id=user['id'])
        if resource_manager.user_id is None:
            raise serializers.ValidationError({'user': ['The id of a user extension is required.']})
        resource_manager.save()
        return resource_manager
