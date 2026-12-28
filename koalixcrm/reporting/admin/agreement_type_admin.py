# -*- coding: utf-8 -*-
from __future__ import annotations

from django.contrib import admin
from django.utils.translation import gettext as _

from koalixcrm.core.admin.workspace_scoped_admin import SharedMasterDataAdmin


class AgreementTypeAdminView(SharedMasterDataAdmin, admin.ModelAdmin):
    list_display = ('id',
                    'title',
                    'description')

    fieldsets = (
        (_('AgreementType'), {
            'fields': ('title',
                       'description')
        }),
    )
    save_as = True
