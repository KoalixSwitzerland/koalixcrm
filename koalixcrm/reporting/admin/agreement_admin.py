# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.contrib import admin
from django.http import HttpRequest
from django.utils.translation import gettext as _

from koalixcrm.reporting.costs import HidesCostsAdmin, may_see_costs
from koalixcrm.reporting.models.agreement import Agreement


class AgreementInlineAdminView(HidesCostsAdmin, admin.TabularInline):
    model = Agreement
    fieldsets = (
        (_('Work'), {
            'fields': ('task',
                       'resource',
                       'amount',
                       'unit',
                       'costs',
                       'date_from',
                       'date_until',
                       'type',
                       'status')
        }),
    )
    extra = 1
    # The agreed rate. Without it no agreement can be added.
    cost_fields = ('costs',)

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return may_see_costs(request.user) and super().has_add_permission(request, obj)
