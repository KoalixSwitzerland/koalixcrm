# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.attribute_set import AttributeSet, AttributeSetGroup
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class AttributeSetJSONSerializer(StrictModelSerializer):
    class Meta:
        model = AttributeSet
        fields = (
            'id', 'name', 'description', 'classification_node', 'kind',
            'product_family', 'attribute_groups',
        )


class AttributeSetGroupJSONSerializer(StrictModelSerializer):
    class Meta:
        model = AttributeSetGroup
        fields = ('id', 'attribute_set', 'attribute_group', 'order')
