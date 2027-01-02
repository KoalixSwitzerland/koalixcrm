# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.product_passport import ProductPassport
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductPassportJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ProductPassport
        fields = ('id', 'product', 'passport_data')
