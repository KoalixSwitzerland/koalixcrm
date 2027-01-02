# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.unit_of_measure_conversion import (
    UnitOfMeasureConversion,
)
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class UnitOfMeasureConversionJSONSerializer(StrictModelSerializer):
    class Meta:
        model = UnitOfMeasureConversion
        fields = ('id', 'product', 'from_unit', 'to_unit', 'factor')
