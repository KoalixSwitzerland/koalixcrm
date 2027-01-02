# -*- coding: utf-8 -*-
"""ViewSets for the six typed EAV value tables (ADR-0004)."""
from __future__ import annotations

from django.core.exceptions import ValidationError

from koalixcrm.products.models.product_attribute_bool import ProductAttributeBool
from koalixcrm.products.models.product_attribute_decimal import ProductAttributeDecimal
from koalixcrm.products.models.product_attribute_enum import ProductAttributeEnum
from koalixcrm.products.models.product_attribute_int import ProductAttributeInt
from koalixcrm.products.models.product_attribute_reference import (
    ProductAttributeReference,
)
from koalixcrm.products.models.product_attribute_string import ProductAttributeString
from koalixcrm.products.serializers.product_attribute_value_serializers import (
    ProductAttributeBoolJSONSerializer,
    ProductAttributeDecimalJSONSerializer,
    ProductAttributeEnumJSONSerializer,
    ProductAttributeIntJSONSerializer,
    ProductAttributeReferenceJSONSerializer,
    ProductAttributeStringJSONSerializer,
)
from koalixcrm.products.services.attribute_value_rules import value_errors
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class AttributeValueViewSet(RejectedWritesViewSetMixin, WorkspaceScopedViewSetMixin, BaseModelViewSet):

    def _save_in_workspace(self, serializer):
        """Runs in the transaction of the write."""
        model, stored = serializer.Meta.model, serializer.instance
        row = model() if stored is None else model._base_manager.get(pk=stored.pk)
        for name, value in serializer.validated_data.items():
            setattr(row, name, value)
        errors = value_errors(row)
        if errors:
            raise ValidationError(errors)
        super()._save_in_workspace(serializer)


class ProductAttributeStringViewSet(AttributeValueViewSet):
    serializer_class = ProductAttributeStringJSONSerializer
    queryset = ProductAttributeString.objects.all()


class ProductAttributeIntViewSet(AttributeValueViewSet):
    serializer_class = ProductAttributeIntJSONSerializer
    queryset = ProductAttributeInt.objects.all()


class ProductAttributeDecimalViewSet(AttributeValueViewSet):
    serializer_class = ProductAttributeDecimalJSONSerializer
    queryset = ProductAttributeDecimal.objects.all()


class ProductAttributeBoolViewSet(AttributeValueViewSet):
    serializer_class = ProductAttributeBoolJSONSerializer
    queryset = ProductAttributeBool.objects.all()


class ProductAttributeEnumViewSet(AttributeValueViewSet):
    serializer_class = ProductAttributeEnumJSONSerializer
    queryset = ProductAttributeEnum.objects.all()


class ProductAttributeReferenceViewSet(AttributeValueViewSet):
    serializer_class = ProductAttributeReferenceJSONSerializer
    queryset = ProductAttributeReference.objects.all()
