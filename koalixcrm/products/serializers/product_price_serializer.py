# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.product_price import ProductPrice
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductPriceJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ProductPrice
        fields = '__all__'
        read_only_fields = ('workspace',)
