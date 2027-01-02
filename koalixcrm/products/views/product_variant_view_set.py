# -*- coding: utf-8 -*-
"""
ProductVariantViewSet for koalixcrm products
"""
from __future__ import annotations

from django.db import transaction
from rest_framework import serializers
from rest_framework.settings import api_settings

from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.serializers.product_variant_serializer import (
    ProductVariantJSONSerializer,
)
from koalixcrm.products.services.minimum_variant import (
    has_variant,
    last_variant_message,
    lock_products,
)
from koalixcrm.products.services.price_rules import lock_variants
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class ProductVariantViewSet(RejectedWritesViewSetMixin, WorkspaceScopedViewSetMixin, BaseModelViewSet):
    serializer_class = ProductVariantJSONSerializer
    queryset = ProductVariant.objects.all()

    def update(self, request, *args, **kwargs):
        # The tracking mode is fixed by stock: checked and written under the
        # lock of the postings.
        with transaction.atomic():
            if str(kwargs.get('pk', '')).isdecimal():
                lock_variants([int(kwargs['pk'])])
            return super().update(request, *args, **kwargs)

    def perform_destroy(self, instance):
        with transaction.atomic():
            lock_products([instance.product_id])
            # A variant that is in use is refused here, before the count.
            super().perform_destroy(instance)
            if not has_variant(instance.product_id):
                raise serializers.ValidationError(
                    {api_settings.NON_FIELD_ERRORS_KEY: [last_variant_message()]})
