# -*- coding: utf-8 -*-
from __future__ import annotations

from django.contrib import admin
from django.utils.translation import gettext as _

from koalixcrm.core.admin.workspace_scoped_admin import SharedMasterDataAdmin


class OptionProjectStatus(SharedMasterDataAdmin, admin.ModelAdmin):
    list_display = ('id',
                    'title',
                    'description',
                    'is_done')

    fieldsets = (
        (_('Project Status'), {
            'fields': ('title',
                       'description',
                       'is_done')
        }),
    )
    save_as = True
