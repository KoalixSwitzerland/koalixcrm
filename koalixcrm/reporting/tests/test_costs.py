# -*- coding: utf-8 -*-
"""Costs, and reports that show them, need the right on the hourly rates."""
from __future__ import annotations

import pytest
from django.urls import reverse

from koalixcrm.core.models.access import Role
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    admin_client,
    api_client,
    make_workspace,
    role_user,
)

pytestmark = pytest.mark.django_db

COSTS = {'planned_total_costs', 'effective_costs_confirmed', 'effective_costs_not_confirmed'}
# Sales reads projects and may not see rates, the accountant may.
ROLES = [(Role.SALES, False), (Role.ACCOUNTING, True)]


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Costs'), 'a')


@pytest.mark.parametrize(('role', 'shown'), ROLES)
@pytest.mark.parametrize('model', ['project', 'task'])
def test_the_lists_leave_the_cost_columns_out(tenant, role, shown, model):
    tenant['Task']

    response = admin_client(role_user(tenant.workspace, role)).get(
        reverse(f'admin:reporting_{model}_changelist'))

    assert response.status_code == 200
    assert COSTS & set(response.context['cl'].list_display) == (COSTS if shown else set())


@pytest.mark.parametrize(('role', 'shown'), ROLES)
def test_the_tasks_on_the_project_page_leave_the_costs_out(tenant, role, shown):
    tenant['Task']

    response = admin_client(role_user(tenant.workspace, role)).get(
        reverse('admin:reporting_project_change', args=[tenant['Project'].pk]))

    assert response.status_code == 200
    assert ('Planned Total Costs' in response.content.decode()) is shown


@pytest.mark.parametrize(('role', 'status'), [(Role.SALES, 403), (Role.VIEWER, 403), (Role.ACCOUNTING, 200)])
@pytest.mark.parametrize(('resource', 'model'), [('projects', 'Project'), ('reporting-periods', 'ReportingPeriod')])
def test_report_data_with_costs_needs_the_rates(tenant, role, status, resource, model, monkeypatch):
    from koalixcrm.reporting.services import chart_storage

    monkeypatch.setattr(chart_storage, 'upload_project_cost_overview_svg', lambda project: '')
    tenant['ReportingPeriod']
    url = f'/koalixcrm_reporting/api/v1/{tenant.workspace.pk}/{resource}/{tenant[model].pk}/report-data/'

    response = api_client(role_user(tenant.workspace, role)).get(url)

    assert response.status_code == status, response.content


@pytest.mark.parametrize(('role', 'offered'), [(Role.SALES, False), (Role.ACCOUNTING, True)])
def test_the_report_action_needs_the_rates(tenant, role, offered):
    tenant['Project']

    response = admin_client(role_user(tenant.workspace, role)).get(reverse('admin:reporting_project_changelist'))

    form = response.context['action_form']
    choices = [name for name, _label in form.fields['action'].choices] if form else []
    assert ('create_report_pdf' in choices) is offered


@pytest.mark.parametrize(('role', 'shown'), [(Role.PROJECT_MANAGER, True), (Role.ADMIN, True)])
def test_agreements_carry_the_rate_for_those_who_see_rates(tenant, role, shown):
    tenant['Agreement']

    response = api_client(role_user(tenant.workspace, role)).get(
        f'/koalixcrm_reporting/api/v1/{tenant.workspace.pk}/agreements/')

    data = response.json()
    assert response.status_code == 200, response.content
    assert all(('costs' in row) is shown for row in data.get('results', data))
