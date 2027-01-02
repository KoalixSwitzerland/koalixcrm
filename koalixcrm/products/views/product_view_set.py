# -*- coding: utf-8 -*-
"""
ProductViewSet for koalixcrm products (renamed from ProductTypeViewSet —
ADR-0003 Amendment 2026-06-27; resource path `producttype` -> `product`).
"""
from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction
from django_filters import rest_framework as django_filters

from koalixcrm.products.models.product import Product
from koalixcrm.products.serializers.product_serializer import ProductJSONSerializer
from koalixcrm.products.services.family_rules import family_errors
from koalixcrm.products.services.field_locks import lock_product_and_variants
from koalixcrm.products.services.minimum_variant import ensure_variant
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin
from koalixcrm.shared.write_transaction import write_transaction


class ProductViewSet(RejectedWritesViewSetMixin, WorkspaceScopedViewSetMixin, BaseModelViewSet):
    serializer_class = ProductJSONSerializer
    queryset = Product.objects.all()
    #: The SKU is a field of the variant.
    extra_filters = {'sku': django_filters.CharFilter(field_name='variants__sku', distinct=True)}

    def update(self, request, *args, **kwargs):
        # The base unit is fixed by stock movements: checked and written under
        # the lock of the postings.
        with transaction.atomic():
            if str(kwargs.get('pk', '')).isdecimal():
                lock_product_and_variants(int(kwargs['pk']))
            return super().update(request, *args, **kwargs)

    def _save_in_workspace(self, serializer):
        """Runs in the transaction of the write."""
        stored = serializer.instance
        product = Product() if stored is None else Product._base_manager.get(pk=stored.pk)
        for name in ('kind', 'product_family'):
            if name in serializer.validated_data:
                setattr(product, name, serializer.validated_data[name])
        product.workspace_id = self._resolve_workspace().pk
        errors = family_errors(product)
        if errors:
            raise ValidationError(errors)
        super()._save_in_workspace(serializer)

    def perform_create(self, serializer):
        with write_transaction():
            super().perform_create(serializer)
            ensure_variant(serializer.instance)
