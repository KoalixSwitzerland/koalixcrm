# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.apps import apps
from django.contrib import admin
from django.http import HttpRequest

from koalixcrm.contracts.admin.document_access_mixins import ParentRightInline
from koalixcrm.contracts.booked import is_booked
from koalixcrm.contracts.models.commercial_document_position import (
    CommercialDocumentPosition,
)


def _position_fields() -> tuple[str, ...]:
    base: list[str] = [
        'position_number',
        'quantity',
        'unit',
    ]
    if apps.is_installed('koalixcrm.products'):
        base.append('product_type')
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


class CommercialDocumentInlinePosition(ParentRightInline, admin.TabularInline):
    model = CommercialDocumentPosition
    extra = 1
    classes = ['expand']
    fieldsets = (
        ('', {
            'fields': _position_fields(),
        }),
    )
    allow_add = True

    # Booked positions are only shown, also to superusers.
    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return not _booked(obj) and super().has_add_permission(request, obj)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return not _booked(obj) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return not _booked(obj) and super().has_delete_permission(request, obj)
