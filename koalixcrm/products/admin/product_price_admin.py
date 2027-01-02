# -*- coding: utf-8 -*-
"""
ProductPriceInlineAdmin for koalixcrm products.

ADR-0021 Amendment 2026-06-28: `ProductPrice` keys to `ProductVariant`, not
`Product` — `ProductPriceInlineAdmin` (fk_name='variant') is inlined on
`ProductVariantAdmin`. `ProductPriceInlineForPriceList` (fk_name='price_list')
is a second inline, on `PriceListAdmin`, grouping prices by channel/segment
(ADR-0005/REQ-0012).
"""
from __future__ import annotations

from django.contrib import admin
from django.forms.models import BaseInlineFormSet

from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.products.models.product_price import ProductPrice
from koalixcrm.products.services.price_rules import is_changed, lock_variants, overlap_message, share_a_day


class ProductPriceFormSet(BaseInlineFormSet):
    """Checks the prices of one form against each other; each one is checked
    against the other stored prices by its model."""

    def _construct_form(self, i, **kwargs):
        form = super()._construct_form(i, **kwargs)
        form.instance.same_form_prices = [row.pk for row in self.get_queryset()]
        return form

    def clean(self):
        super().clean()
        rows = []
        for form in self.forms:
            if self.can_delete and self._should_delete_form(form):
                continue
            if form.errors or (form.instance.pk is None and not form.has_changed()):
                continue
            changed = is_changed(form.instance)
            for other, other_changed in rows:
                if (changed or other_changed) and share_a_day(form.instance, other):
                    form.add_error('valid_from', overlap_message(other))
                    break
            else:
                rows.append((form.instance, changed))


class ProductPriceInlineAdmin(admin.TabularInline):
    formset = ProductPriceFormSet
    model = ProductPrice
    fk_name = "variant"
    extra = 1
    classes = ['collapse']
    fieldsets = (
        ('', {
            'fields': ('price',
                       'currency',
                       'unit',
                       'valid_from',
                       'valid_until',
                       'party_group',
                       'price_list')
        }),
    )
    allow_add = True


class PriceListPriceFormSet(ProductPriceFormSet):
    """The prices of one price list, of any number of variants."""

    def full_clean(self):
        if self.is_bound:
            # All at once and in one order; the rows of the form come in any
            # order, and two forms would wait for each other.
            posted = [str(form['variant'].value() or '') for form in self.forms]
            lock_variants(int(value) for value in posted if value.isdecimal())
        super().full_clean()


class ProductPriceInlineForPriceList(admin.TabularInline):
    formset = PriceListPriceFormSet
    model = ProductPrice
    fk_name = "price_list"
    extra = 0
    classes = ['collapse']
    fieldsets = (
        ('', {
            'fields': ('variant',
                       'price',
                       'currency',
                       'unit',
                       'valid_from',
                       'valid_until',
                       'party_group')
        }),
    )
    allow_add = True


@admin.register(ProductPrice)
class ProductPriceAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('variant', 'price', 'currency', 'price_list', 'valid_from', 'valid_until', 'party_group')
    list_filter = ('workspace', 'price_list', 'currency')
    search_fields = ('variant__sku',)
