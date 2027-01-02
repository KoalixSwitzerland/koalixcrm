# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from koalixcrm.core.models.tax import Tax
from koalixcrm.core.models.unit import Unit
from koalixcrm.core.serializers.tax_serializer import OptionTaxJSONSerializer
from koalixcrm.core.serializers.unit_serializer import OptionUnitJSONSerializer
from koalixcrm.products.models.choices import ProductKind, ProductLifecycleStatus
from koalixcrm.products.models.product import Product
from koalixcrm.products.services.field_locks import base_unit_error
from koalixcrm.products.services.product_kind_policy import validate_kind_change
from koalixcrm.products.services.product_lifecycle import validate_lifecycle_transition
from koalixcrm.shared.rejected_writes import StrictModelSerializer
from koalixcrm.shared.serializer_relations import apply_update, require_ids

#: The relations that are sent as ``{"id": ...}``.
_NESTED = {'base_uom': Unit, 'tax_class': Tax}


class ProductJSONSerializer(StrictModelSerializer):
    """`Product` serializer (renamed from `ProductType` — ADR-0003
    Amendment 2026-06-27). The accounting product-category linkage is owned
    by `accounting.ProductCategoryAssignment` since CR-2c and surfaced
    through accounting-side serializers only."""
    product_type_identifier = serializers.CharField(
        allow_null=True, allow_blank=True, required=False, max_length=200)
    kind = serializers.ChoiceField(choices=ProductKind.choices)
    lifecycle_status = serializers.ChoiceField(choices=ProductLifecycleStatus.choices, required=False)
    base_uom = OptionUnitJSONSerializer(required=False)
    tax_class = OptionTaxJSONSerializer(required=False)

    class Meta:
        model = Product
        fields = ('id',
                  'product_type_identifier',
                  'title',
                  'description',
                  'kind',
                  'lifecycle_status',
                  'base_uom',
                  'tax_class',
                  'brand',
                  'manufacturer_party',
                  'country_of_origin',
                  'product_family',
                  'kit_mode')

    def validate_product_type_identifier(self, value: str | None) -> str | None:
        value = value or None
        if self.instance is not None:
            if value == self.instance.product_type_identifier:
                return value
            workspace = self.instance.workspace
        else:
            workspace = getattr(self.context.get('request'), 'active_workspace', None)
        product = self.instance or Product()
        if workspace is not None and product.is_article_number_taken(workspace.pk, value):
            raise serializers.ValidationError('Another product already has this product number.')
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        errors = {}
        old_status = self.instance.lifecycle_status if self.instance is not None else None
        try:
            if 'lifecycle_status' in attrs:
                validate_lifecycle_transition(old_status, attrs['lifecycle_status'])
        except DjangoValidationError as exc:
            errors['lifecycle_status'] = exc.messages
        try:
            if self.instance is not None and 'kind' in attrs:
                validate_kind_change(self.instance, self.instance.kind, attrs['kind'])
        except DjangoValidationError as exc:
            errors['kind'] = exc.messages
        unit_id = (attrs.get('base_uom') or {}).get('id')
        if self.instance is not None and unit_id:
            stored_unit_id, self.instance.base_uom_id = self.instance.base_uom_id, int(unit_id)
            message = base_unit_error(self.instance, stored_unit_id)
            self.instance.base_uom_id = stored_unit_id
            if message:
                errors['base_uom'] = [message]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def create(self, validated_data: dict[str, Any]) -> Product:
        require_ids(validated_data, tuple(_NESTED))
        return apply_update(Product(), validated_data, _NESTED)

    def update(self, instance: Product, validated_data: dict[str, Any]) -> Product:
        return apply_update(instance, validated_data, _NESTED)
