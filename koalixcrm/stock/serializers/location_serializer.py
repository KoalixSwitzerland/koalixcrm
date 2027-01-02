# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.shared.rejected_writes import StrictModelSerializer
from koalixcrm.stock.models.location import Location


class LocationJSONSerializer(StrictModelSerializer):
    class Meta:
        model = Location
        fields = ('id',
                  'parent',
                  'location_type',
                  'code',
                  'name',
                  'external_ref',
                  'is_active')
