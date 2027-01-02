# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.price_list import PriceList
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class PriceListJSONSerializer(StrictModelSerializer):
    class Meta:
        model = PriceList
        fields = ('id', 'name', 'channel', 'party_group', 'description')
