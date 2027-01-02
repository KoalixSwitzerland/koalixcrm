# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.price import Price
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class PriceJSONSerializer(StrictModelSerializer):
    class Meta:
        model = Price
        fields = '__all__'
        read_only_fields = ('workspace',)
