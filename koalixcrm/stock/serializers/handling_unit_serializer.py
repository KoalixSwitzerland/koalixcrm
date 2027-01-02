# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.shared.rejected_writes import StrictModelSerializer
from koalixcrm.stock.models.handling_unit import HandlingUnit


class HandlingUnitJSONSerializer(StrictModelSerializer):
    class Meta:
        model = HandlingUnit
        fields = ('id',
                  'sscc',
                  'parent_handling_unit',
                  'location',
                  'hu_type',
                  'is_open')
