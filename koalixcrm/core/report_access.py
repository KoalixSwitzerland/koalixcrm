# -*- coding: utf-8 -*-
"""What a user needs to get a report: its PDF job in the admin and its data via REST."""
from __future__ import annotations

from django.db.models import Model

#: What a report shows besides its source, by source model.
_SHOWN_BESIDES = {
    'reporting.project': ('reporting.view_resourceprice',),
    'reporting.reportingperiod': ('reporting.view_resourceprice',),
}


def report_permissions(model: type[Model]) -> tuple[str, ...]:
    opts = model._meta
    return (f'{opts.app_label}.view_{opts.model_name}', *_SHOWN_BESIDES.get(opts.label_lower, ()))
