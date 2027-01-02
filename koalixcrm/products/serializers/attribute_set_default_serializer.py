# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.attribute_set_default import AttributeSetDefault
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class AttributeSetDefaultJSONSerializer(StrictModelSerializer):
    class Meta:
        model = AttributeSetDefault
        fields = ('id', 'attribute_set', 'attribute_definition', 'default_value')
