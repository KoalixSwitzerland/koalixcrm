# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.services.field_locks import tracking_mode_error
from koalixcrm.products.services.gtin import normalize_gtin
from koalixcrm.products.services.product_kind_policy import check_tracking_mode
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ProductVariantJSONSerializer(StrictModelSerializer):
    # Declared without the length of the column: the GTIN rule names what is wrong.
    gtin = serializers.CharField(allow_null=True, allow_blank=True, required=False)

    class Meta:
        model = ProductVariant
        fields = ('id',
                  'product',
                  'sku',
                  'gtin',
                  'mpn',
                  'weight_kg',
                  'dimensions_length_m',
                  'dimensions_width_m',
                  'dimensions_height_m',
                  'axis_values',
                  'tracking_mode')

    def validate_gtin(self, value: str | None) -> str | None:
        try:
            return normalize_gtin(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        product = attrs.get('product') or self.instance.product
        if self.instance is not None and product.pk != self.instance.product_id:
            raise serializers.ValidationError({'product': ['The product of a variant cannot be changed.']})
        tracking_mode = attrs.get('tracking_mode') or getattr(self.instance, 'tracking_mode', None)
        if tracking_mode is not None:
            try:
                check_tracking_mode(product.kind, tracking_mode)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({'tracking_mode': exc.messages}) from exc
        if self.instance is not None and tracking_mode is not None:
            message = tracking_mode_error(self.instance, self.instance.tracking_mode, tracking_mode)
            if message:
                raise serializers.ValidationError({'tracking_mode': [message]})
        return attrs
