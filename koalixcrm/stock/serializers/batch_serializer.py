# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.shared.rejected_writes import StrictModelSerializer
from koalixcrm.stock.models.batch import Batch


class BatchJSONSerializer(StrictModelSerializer):
    class Meta:
        model = Batch
        fields = ('id',
                  'variant',
                  'batch_number',
                  'supplier_lot_number',
                  'production_date',
                  'expiry_date',
                  'best_before_date',
                  'received_at',
                  'quarantine',
                  'notes')
