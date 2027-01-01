# -*- coding: utf-8 -*-
"""
TaxAdmin for koalixcrm settings
"""
from __future__ import annotations

from typing import Any

from django.contrib import admin
from django.http import HttpRequest

from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.models.tax import Tax


@admin.register(Tax)
class TaxAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('id',
                    'tax_rate',
                    'name')
    fieldsets = (('', {'fields': ('tax_rate',
                                  'name')}),)
    allow_add = True

    @staticmethod
    def is_fixed(tax: Tax) -> bool:
        """Whether the tax rate no longer changes; the accounting knows."""
        return False

    def get_readonly_fields(self, request: HttpRequest, obj: Tax | None = None) -> Any:
        fixed = ('tax_rate', 'name') if obj is not None and self.is_fixed(obj) else ()
        return (*super().get_readonly_fields(request, obj), *fixed)
