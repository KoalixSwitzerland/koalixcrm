# -*- coding: utf-8 -*-
"""
ProductAdmin for koalixcrm products (ADR-0003 renamed `ProductType` ->
`Product`; see products migration 0007).
"""
from __future__ import annotations

from django.contrib import admin
from django.db import transaction
from django.utils.translation import gettext as _

from koalixcrm.core.admin.currency_transform_admin import CurrencyTransformInlineAdmin
from koalixcrm.core.admin.unit_transform_admin import UnitTransformInlineAdmin
from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.products.admin.customer_group_transform_admin import (
    CustomerGroupTransformInlineAdmin,
)
from koalixcrm.products.admin.product_attribute_value_admin import (
    ProductAttributeBoolInlineAdmin,
    ProductAttributeDecimalInlineAdmin,
    ProductAttributeEnumInlineAdmin,
    ProductAttributeIntInlineAdmin,
    ProductAttributeReferenceInlineAdmin,
    ProductAttributeStringInlineAdmin,
)
from koalixcrm.products.admin.product_classification_admin import (
    ProductClassificationInlineAdmin,
)
from koalixcrm.products.admin.bill_of_materials_admin import BillOfMaterialsInlineAdmin
from koalixcrm.products.admin.product_media_admin import ProductMediaInlineAdmin
from koalixcrm.products.admin.product_passport_admin import ProductPassportInlineAdmin
from koalixcrm.products.admin.product_supply_admin import ProductSupplyInlineAdmin
from koalixcrm.products.admin.product_translation_admin import (
    ProductTranslationInlineAdmin,
)
from koalixcrm.products.admin.product_variant_admin import ProductVariantInlineAdmin
from koalixcrm.products.admin.service_profile_admin import ServiceProfileInlineAdmin
from koalixcrm.products.admin.unit_of_measure_conversion_admin import (
    UnitOfMeasureConversionInlineAdmin,
)
from koalixcrm.products.models.product import Product
from koalixcrm.products.services.field_locks import lock_product_and_variants
from koalixcrm.products.services.minimum_variant import ensure_variant


@admin.register(Product)
class ProductAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = (
        'product_type_identifier',
        'title',
        'kind',
        'lifecycle_status',
        'base_uom',
        'tax_class',
        'brand',
        'product_family')
    list_display_links = ('product_type_identifier',)
    list_filter = ('workspace', 'kind', 'lifecycle_status')
    search_fields = ('product_type_identifier', 'title', 'brand')
    fieldsets = (
        (_('Basics'), {
            'fields': (
                'product_type_identifier',
                'title',
                'description',
                'kind',
                'lifecycle_status',
                'base_uom',
                'tax_class',
                'product_family')
        }),
        (_('Manufacturer'), {
            'fields': (
                'brand',
                'manufacturer_party',
                'country_of_origin')
        }),
    )
    inlines = [ProductVariantInlineAdmin,
               ProductTranslationInlineAdmin,
               ProductMediaInlineAdmin,
               UnitTransformInlineAdmin,
               CurrencyTransformInlineAdmin,
               CustomerGroupTransformInlineAdmin,
               ProductClassificationInlineAdmin,
               ProductAttributeStringInlineAdmin,
               ProductAttributeIntInlineAdmin,
               ProductAttributeDecimalInlineAdmin,
               ProductAttributeBoolInlineAdmin,
               ProductAttributeEnumInlineAdmin,
               ProductAttributeReferenceInlineAdmin,
               UnitOfMeasureConversionInlineAdmin,
               ProductSupplyInlineAdmin,
               BillOfMaterialsInlineAdmin,
               ServiceProfileInlineAdmin,
               ProductPassportInlineAdmin]

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        if request.method != 'POST' or not str(object_id or '').isdecimal():
            return super().changeform_view(request, object_id, form_url, extra_context)
        # Base unit and tracking modes are checked under the lock of the
        # postings, which comes before the first read of the transaction.
        with transaction.atomic():
            lock_product_and_variants(int(object_id))
            return super().changeform_view(request, object_id, form_url, extra_context)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        # A product saved without a variant row gets one.
        ensure_variant(form.instance)
