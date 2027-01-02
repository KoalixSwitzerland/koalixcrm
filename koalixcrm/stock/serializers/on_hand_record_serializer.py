# -*- coding: utf-8 -*-
"""`OnHandRecord` is a read-only projection of the movement
log; writes happen only via `services/movement_posting.py`."""
from __future__ import annotations

from koalixcrm.shared.rejected_writes import StrictModelSerializer
from koalixcrm.stock.models.on_hand_record import OnHandRecord


class OnHandRecordJSONSerializer(StrictModelSerializer):
    class Meta:
        model = OnHandRecord
        fields = ('id',
                  'variant',
                  'location',
                  'batch',
                  'serial_unit',
                  'handling_unit',
                  'owner_type',
                  'owner_party',
                  'qty_on_hand',
                  'uom')
        read_only_fields = fields
