# -*- coding: utf-8 -*-
"""
ProductVariantInlineAdmin + ProductVariantAdmin for koalixcrm products
"""
from __future__ import annotations

from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.forms.models import BaseInlineFormSet

from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.products.admin.product_media_admin import ProductVariantMediaInlineAdmin
from koalixcrm.products.admin.product_price_admin import ProductPriceInlineAdmin
from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.services.gtin import normalize_gtin
from koalixcrm.products.services.minimum_variant import (
    last_variant_message,
    lock_products,
    products_left_without_variant,
)
from koalixcrm.products.services.price_rules import lock_variants


class KeepOneVariantFormSet(BaseInlineFormSet):
    """Refuses to delete every variant of a product."""

    def clean(self):
        super().clean()
        if self.instance.pk is None:
            return
        # The admin saves in the transaction this validation runs in.
        lock_products([self.instance.pk])
        stored = set(ProductVariant._base_manager.filter(product=self.instance).values_list('pk', flat=True))
        deleted = {form.instance.pk for form in self.forms if self._should_delete_form(form)}
        added = any(
            form.instance.pk is None and form.has_changed() and not self._should_delete_form(form)
            for form in self.forms)
        if stored and stored <= deleted and not added:
            raise ValidationError(last_variant_message())


class VariantRowForm(forms.ModelForm):
    def clean_gtin(self):
        # The formset compares the rows before the model stores 14 digits.
        return normalize_gtin(self.cleaned_data['gtin'])


class ProductVariantInlineAdmin(admin.StackedInline):
    model = ProductVariant
    form = VariantRowForm
    formset = KeepOneVariantFormSet
    extra = 1
    classes = ['collapse']
    fields = (
        'sku',
        'gtin',
        'mpn',
        'weight_kg',
        ('dimensions_length_m', 'dimensions_width_m', 'dimensions_height_m'),
        'axis_values',
        'tracking_mode',
    )
    allow_add = True


@admin.register(ProductVariant)
class ProductVariantAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('sku', 'product', 'gtin', 'mpn', 'weight_kg', 'tracking_mode')
    list_filter = ('workspace', 'tracking_mode')
    search_fields = ('sku', 'gtin', 'mpn')
    inlines = [ProductVariantMediaInlineAdmin, ProductPriceInlineAdmin]

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        if request.method != 'POST' or not str(object_id or '').isdecimal():
            return super().changeform_view(request, object_id, form_url, extra_context)
        # The tracking mode is checked under the lock of the postings, which
        # comes before the first read of the transaction.
        with transaction.atomic():
            lock_variants([int(object_id)])
            return super().changeform_view(request, object_id, form_url, extra_context)

    def get_deleted_objects(self, objs, request):
        deleted, counts, rights_needed, protected = super().get_deleted_objects(objs, request)
        variants = ProductVariant._base_manager.filter(pk__in=[obj.pk for obj in objs])
        if products_left_without_variant(variants):
            protected = [*protected, last_variant_message()]
        return deleted, counts, rights_needed, protected

    def delete_model(self, request, obj):
        with transaction.atomic():
            self._keep_one_variant(ProductVariant._base_manager.filter(pk=obj.pk))
            super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        with transaction.atomic():
            self._keep_one_variant(queryset)
            super().delete_queryset(request, queryset)

    def _keep_one_variant(self, variants):
        """Again under the lock: the confirmation page may be old."""
        lock_products(variants.values_list('product_id', flat=True))
        if products_left_without_variant(variants):
            raise PermissionDenied(last_variant_message())
