# -*- coding: utf-8 -*-
from __future__ import annotations

from rest_framework import serializers

from koalixcrm.products.models.attribute_group import AttributeGroup
from koalixcrm.products.serializers.unique_key import UniqueKeyInWorkspaceMixin


class AttributeGroupJSONSerializer(UniqueKeyInWorkspaceMixin, serializers.ModelSerializer):
    class Meta:
        model = AttributeGroup
        fields = ('id', 'workspace', 'scope', 'key', 'name', 'description')
        read_only_fields = ('workspace', 'scope')
