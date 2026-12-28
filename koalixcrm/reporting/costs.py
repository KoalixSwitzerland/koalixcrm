# -*- coding: utf-8 -*-
"""Costs are shown only to whoever may see the hourly rates they come from."""
from __future__ import annotations

from typing import Any, Iterable

from django.http import HttpRequest

COST_FIELDS = ('planned_total_costs', 'effective_costs_confirmed', 'effective_costs_not_confirmed')


def may_see_costs(user: Any) -> bool:
    return user.has_perm('reporting.view_resourceprice')


class HidesCostsAdmin:
    """Leaves the cost fields out of lists and forms for users without that right."""

    cost_fields: tuple[str, ...] = COST_FIELDS

    def _without_costs(self, request: HttpRequest, fields: Iterable) -> list:
        if may_see_costs(request.user):
            return list(fields)
        return [field for field in fields if field not in self.cost_fields]

    def get_list_display(self, request: HttpRequest) -> list:
        return self._without_costs(request, super().get_list_display(request))

    def get_readonly_fields(self, request: HttpRequest, obj: Any = None) -> list:
        return self._without_costs(request, super().get_readonly_fields(request, obj))

    def get_fieldsets(self, request: HttpRequest, obj: Any = None) -> list:
        return [
            (name, {**options, 'fields': self._without_costs(request, options['fields'])})
            for name, options in super().get_fieldsets(request, obj)
        ]
