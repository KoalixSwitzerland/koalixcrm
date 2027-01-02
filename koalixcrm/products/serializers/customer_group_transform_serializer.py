# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.customer_group_transform import CustomerGroupTransform
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class CustomerGroupTransformJSONSerializer(StrictModelSerializer):
    class Meta:
        model = CustomerGroupTransform
        fields = '__all__'
        read_only_fields = ('workspace',)
