"""Reporting periods on the project page, project links on the contract page."""
from __future__ import annotations

import pytest
from django.urls import reverse

from koalixcrm.reporting.models.generic_project_link import GenericProjectLink
from koalixcrm.reporting.models.reporting_period import ReportingPeriod
from koalixcrm.reporting.tests.factories.project_link_type_factory import RelatedToProjectLinkTypeFactory
from koalixcrm.shared.tests.admin_forms import add_inline_row, form_errors, page_data
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Inlines'), 'i')


@pytest.fixture
def client(admin_user, tenant):
    client = admin_client(admin_user)
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()
    return client


def _project_page(tenant):
    return reverse('admin:reporting_project_change', args=[tenant['Project'].pk])


def test_project_page_adds_a_reporting_period(client, tenant):
    response = add_inline_row(client, _project_page(tenant), ReportingPeriod,
                              title='March', begin='2026-03-01', end='2026-03-31')

    assert response.status_code == 302, form_errors(response)
    period = ReportingPeriod._base_manager.get(title='March')
    assert (period.project_id, period.workspace_id) == (tenant['Project'].pk, tenant.workspace.pk)


def test_project_page_refuses_overlapping_periods(client, tenant):
    existing = tenant['ReportingPeriod']
    ReportingPeriod._base_manager.filter(pk=existing.pk).update(begin='2026-01-01', end='2026-01-31')

    response = add_inline_row(client, _project_page(tenant), ReportingPeriod,
                              title='overlap', begin='2026-01-15', end='2026-02-15')

    assert response.status_code == 200
    assert 'overlaps' in form_errors(response)


def test_project_page_refuses_two_new_periods_that_overlap(client, tenant):
    url = _project_page(tenant)
    data = page_data(client, url)
    prefix = 'reportingperiod_set'
    data[f'{prefix}-TOTAL_FORMS'] = 2
    for index, (begin, end) in enumerate((('2026-03-01', '2026-03-31'), ('2026-03-15', '2026-04-15'))):
        data.update({f'{prefix}-{index}-title': f'row {index}', f'{prefix}-{index}-begin': begin,
                     f'{prefix}-{index}-end': end})

    response = client.post(url, data)

    assert response.status_code == 200
    assert not ReportingPeriod._base_manager.exists()


def test_contract_page_adds_a_project_link(client, tenant):
    contract = tenant['Contract']
    url = reverse('admin:contract_object_management_contract_change', args=[contract.pk])
    link_type = RelatedToProjectLinkTypeFactory()

    response = add_inline_row(client, url, GenericProjectLink,
                              project=tenant['Project'].pk, project_link_type=link_type.pk)

    assert response.status_code == 302, form_errors(response)
    link = GenericProjectLink._base_manager.get()
    assert (link.object_id, link.content_type.model, link.project_id) == (
        contract.pk, 'contract', tenant['Project'].pk)
    assert (link.workspace_id, link.last_modified_by.username) == (tenant.workspace.pk, 'admin')


def test_contract_page_offers_projects_of_the_workspace_only(client, tenant):
    foreign = Tenant(make_workspace('Other'), 'o')['Project']
    url = reverse('admin:contract_object_management_contract_change', args=[tenant['Contract'].pk])

    response = add_inline_row(client, url, GenericProjectLink, project=foreign.pk,
                              project_link_type=RelatedToProjectLinkTypeFactory().pk)

    assert response.status_code == 200
    assert not GenericProjectLink._base_manager.exists()
