# -*- coding: utf-8 -*-
"""Read-only serializer for `ProductAttributeMirror` — the mirror is
system-maintained via signals (ADR-0004), never written through the API."""
from __future__ import annotations

from koalixcrm.products.models.product_attribute_mirror import ProductAttributeMirror
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductAttributeMirrorJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ProductAttributeMirror
        fields = ('id', 'product', 'variant', 'data', 'last_modification')
        read_only_fields = fields
