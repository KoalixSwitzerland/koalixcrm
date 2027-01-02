# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.product_classification import ProductClassification
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductClassificationJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ProductClassification
        fields = ('id', 'product', 'classification_node', 'date_of_creation')
        read_only_fields = ('date_of_creation',)
