# -*- coding: utf-8 -*-
"""Admin for the six typed EAV value tables (ADR-0004). Each gets its own
list admin (bulk maintenance / search) plus a `TabularInline` usable from
`ProductAdmin`/`ProductVariantAdmin` so attribute-value maintenance is
workable directly on the product edit page, per ADR-0002's "Django admin
is a first-class UI" stance."""
from __future__ import annotations

from django.contrib import admin
from django.forms.models import BaseInlineFormSet

from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.products.models.product_attribute_bool import ProductAttributeBool
from koalixcrm.products.models.product_attribute_decimal import ProductAttributeDecimal
from koalixcrm.products.models.product_attribute_enum import ProductAttributeEnum
from koalixcrm.products.models.product_attribute_int import ProductAttributeInt
from koalixcrm.products.models.product_attribute_reference import (
    ProductAttributeReference,
)
from koalixcrm.products.models.product_attribute_string import ProductAttributeString
from koalixcrm.products.services.attribute_value_rules import second_value_message


class AttributeValueFormSet(BaseInlineFormSet):
    """Compares the product values of one form with each other; each one is
    compared with the other stored values by its model."""

    def _construct_form(self, i, **kwargs):
        form = super()._construct_form(i, **kwargs)
        form.instance.same_form_rows = [row.pk for row in self.get_queryset()]
        return form

    def clean(self):
        super().clean()
        first = {}
        for form in self.forms:
            row = form.instance
            if form.errors or (self.can_delete and self._should_delete_form(form)):
                continue
            if (row.pk is None and not form.has_changed()) or row.variant_id is not None:
                continue
            if row.attribute_definition.is_multivalued:
                continue
            other = first.setdefault(row.attribute_definition_id, form)
            # Stored values that are not changed stay.
            if other is not form and (form.has_changed() or other.has_changed()):
                form.add_error('attribute_definition', second_value_message())


class ProductAttributeStringInlineAdmin(admin.TabularInline):
    formset = AttributeValueFormSet
    model = ProductAttributeString
    extra = 0
    fields = ('variant', 'attribute_definition', 'value')


class ProductAttributeIntInlineAdmin(admin.TabularInline):
    formset = AttributeValueFormSet
    model = ProductAttributeInt
    extra = 0
    fields = ('variant', 'attribute_definition', 'value')


class ProductAttributeDecimalInlineAdmin(admin.TabularInline):
    formset = AttributeValueFormSet
    model = ProductAttributeDecimal
    extra = 0
    fields = ('variant', 'attribute_definition', 'value', 'unit')


class ProductAttributeBoolInlineAdmin(admin.TabularInline):
    formset = AttributeValueFormSet
    model = ProductAttributeBool
    extra = 0
    fields = ('variant', 'attribute_definition', 'value')


class ProductAttributeEnumInlineAdmin(admin.TabularInline):
    formset = AttributeValueFormSet
    model = ProductAttributeEnum
    extra = 0
    fields = ('variant', 'attribute_definition', 'value')


class ProductAttributeReferenceInlineAdmin(admin.TabularInline):
    formset = AttributeValueFormSet
    model = ProductAttributeReference
    extra = 0
    fields = ('variant', 'attribute_definition', 'content_type', 'object_id')


@admin.register(ProductAttributeString)
class ProductAttributeStringAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('product', 'variant', 'attribute_definition', 'value')
    list_filter = ('workspace', 'attribute_definition')
    search_fields = ('product__title', 'attribute_definition__key')


@admin.register(ProductAttributeInt)
class ProductAttributeIntAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('product', 'variant', 'attribute_definition', 'value')
    list_filter = ('workspace', 'attribute_definition')
    search_fields = ('product__title', 'attribute_definition__key')


@admin.register(ProductAttributeDecimal)
class ProductAttributeDecimalAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('product', 'variant', 'attribute_definition', 'value', 'unit')
    list_filter = ('workspace', 'attribute_definition')
    search_fields = ('product__title', 'attribute_definition__key')


@admin.register(ProductAttributeBool)
class ProductAttributeBoolAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('product', 'variant', 'attribute_definition', 'value')
    list_filter = ('workspace', 'attribute_definition')
    search_fields = ('product__title', 'attribute_definition__key')


@admin.register(ProductAttributeEnum)
class ProductAttributeEnumAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('product', 'variant', 'attribute_definition', 'value')
    list_filter = ('workspace', 'attribute_definition')
    search_fields = ('product__title', 'attribute_definition__key')


@admin.register(ProductAttributeReference)
class ProductAttributeReferenceAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('product', 'variant', 'attribute_definition', 'content_type', 'object_id')
    list_filter = ('workspace', 'attribute_definition', 'content_type')
    search_fields = ('product__title', 'attribute_definition__key')
