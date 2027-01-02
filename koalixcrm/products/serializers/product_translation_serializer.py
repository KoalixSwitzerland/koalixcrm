# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.product_translation import ProductTranslation
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductTranslationJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ProductTranslation
        fields = ('id', 'product', 'language_code', 'name', 'short_description', 'long_description')
