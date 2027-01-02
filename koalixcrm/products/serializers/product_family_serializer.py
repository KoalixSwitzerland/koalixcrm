# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.product_family import ProductFamily
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductFamilyJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ProductFamily
        fields = ('id', 'name', 'description')
