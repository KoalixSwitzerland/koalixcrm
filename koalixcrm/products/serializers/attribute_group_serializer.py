# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.attribute_group import AttributeGroup
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class AttributeGroupJSONSerializer(StrictModelSerializer):
    class Meta:
        model = AttributeGroup
        fields = ('id', 'workspace', 'scope', 'key', 'name', 'description')
        read_only_fields = ('workspace', 'scope')
