# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.shared.rejected_writes import StrictModelSerializer
from koalixcrm.stock.models.serial_unit import SerialUnit


class SerialUnitJSONSerializer(StrictModelSerializer):
    class Meta:
        model = SerialUnit
        fields = ('id',
                  'variant',
                  'serial_number',
                  'global_uid',
                  'production_date',
                  'warranty_expiry',
                  'condition_state',
                  'batch',
                  'decommissioned_at',
                  'notes')
