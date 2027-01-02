# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django import forms
from django.apps import apps
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.http import HttpRequest

from koalixcrm.contracts.admin.document_access_mixins import ParentRightInline
from koalixcrm.contracts.booked import is_booked
from koalixcrm.contracts.models.commercial_document_position import (
    CommercialDocumentPosition,
)
from koalixcrm.contracts.position_variant import variant_for
from koalixcrm.shared.workspace_guard import own_or_shared


def _position_fields() -> tuple[str, ...]:
    base: list[str] = [
        'position_number',
        'quantity',
        'unit',
    ]
    if apps.is_installed('koalixcrm.products'):
        base += ['product_type', 'variant']
    base += [
        'description',
        'discount',
        'overwrite_product_price',
        'position_price_per_unit',
        'position_tax_rate',
        'sent_on',
    ]
    return tuple(base)


def _booked(document: Any) -> bool:
    return document is not None and is_booked(document)


class PositionVariantForm(forms.ModelForm):
    """The variant rule of a position, at the variant field."""

    def clean(self) -> Any:
        cleaned = super().clean()
        if 'variant' not in cleaned or 'product_type' not in cleaned:
            return cleaned
        if self.instance.pk is not None and not self.has_changed():
            return cleaned
        product = cleaned['product_type']
        if product is not None and self.instance.workspace_id not in (None, product.workspace_id):
            # The workspace check refuses the product.
            return cleaned
        try:
            cleaned['variant'] = variant_for(
                product, cleaned['variant'], self.instance.product_type_id, self.instance.variant_id)
        except ValidationError as error:
            self.add_error('variant', error.message_dict['variant'])
        return cleaned


class CommercialDocumentInlinePosition(ParentRightInline, admin.TabularInline):
    model = CommercialDocumentPosition
    form = PositionVariantForm
    extra = 1
    classes = ['expand']
    fieldsets = (
        ('', {
            'fields': _position_fields(),
        }),
    )
    allow_add = True

    def formfield_for_foreignkey(self, db_field: Any, request: HttpRequest, **kwargs: Any) -> Any:
        active = getattr(request, 'active_workspace', None)
        if db_field.name in ('product_type', 'variant') and active is not None:
            kwargs['queryset'] = db_field.related_model._default_manager.filter(own_or_shared(active))
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    # Booked positions are only shown, also to superusers.
    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return not _booked(obj) and super().has_add_permission(request, obj)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return not _booked(obj) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return not _booked(obj) and super().has_delete_permission(request, obj)
