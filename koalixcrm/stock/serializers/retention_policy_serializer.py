# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.shared.rejected_writes import StrictModelSerializer
from koalixcrm.stock.models.retention_policy import RetentionPolicy


class RetentionPolicyJSONSerializer(StrictModelSerializer):
    class Meta:
        model = RetentionPolicy
        fields = ('id', 'serial_unit_retention_floor_days')
