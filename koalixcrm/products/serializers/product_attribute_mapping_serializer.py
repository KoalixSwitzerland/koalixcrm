# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.product_attribute_mapping import ProductAttributeMapping
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductAttributeMappingJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ProductAttributeMapping
        fields = ('id', 'source_standard', 'source_attribute_id', 'canonical_key', 'transform')
