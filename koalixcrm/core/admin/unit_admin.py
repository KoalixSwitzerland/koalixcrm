# -*- coding: utf-8 -*-
"""
UnitAdmin for koalixcrm settings
"""
from __future__ import annotations

from django.contrib import admin

from koalixcrm.core.admin.workspace_scoped_admin import SharedMasterDataAdmin
from koalixcrm.core.models.unit import Unit


@admin.register(Unit)
class UnitAdmin(SharedMasterDataAdmin, admin.ModelAdmin):
    list_display = ('id',
                    'description',
                    'short_name',
                    'is_a_fraction_of',
                    'fraction_factor_to_next_higher_unit')
    fieldsets = (('', {'fields': ('description',
                                  'short_name',
                                  'is_a_fraction_of',
                                  'fraction_factor_to_next_higher_unit')}),)
    allow_add = True
