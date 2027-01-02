# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.shared.rejected_writes import StrictModelSerializer
from koalixcrm.stock.models.movement_reason_code import MovementReasonCode


class MovementReasonCodeJSONSerializer(StrictModelSerializer):
    class Meta:
        model = MovementReasonCode
        fields = ('id', 'code', 'label_de', 'label_en', 'applies_to_business_steps')
