# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.product_media import ProductMedia
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductMediaJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ProductMedia
        fields = ('id', 'product', 'variant', 'media_type', 'object_key')
