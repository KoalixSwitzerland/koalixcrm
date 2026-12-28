"""The time tracking form offers, and accepts, rows of the active workspace only."""
from __future__ import annotations

import datetime

import pytest

from koalixcrm.core.managers.workspace_aware import workspace_context
from koalixcrm.reporting.views.work_entry_form import WorkEntry
from koalixcrm.shared.tests.tenant_objects import Tenant, make_workspace


@pytest.mark.django_db
def test_time_tracking_is_confined_to_the_workspace():
    own = Tenant(make_workspace('Workspace A'), 'own')
    other = Tenant(make_workspace('Workspace B'), 'foreign')
    for tenant in (own, other):
        tenant['ReportingPeriod'], tenant['Task']
    task, foreign_task = own['Task'], other['Task']

    with workspace_context(own.workspace):
        form = WorkEntry(
            data={'project': foreign_task.project_id, 'task': foreign_task.pk},
            from_date=datetime.date(2019, 1, 1), to_date=datetime.date(2019, 2, 1))

        assert [p.pk for p in form.fields['project'].queryset] == [task.project_id]
        assert [t.pk for t in form.fields['task'].queryset] == [task.pk]
        assert {'project', 'task'} <= set(form.errors)
