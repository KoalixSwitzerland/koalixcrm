# -*- coding: utf-8 -*-
"""An admin action needs the rights on what it creates."""
from __future__ import annotations

import pytest
from django.urls import reverse

from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.contracts.models.quotation import Quotation
from koalixcrm.core.models.access import Role
from koalixcrm.reporting.models.project import Project
from koalixcrm.reporting.models.project_status import ProjectStatus
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    admin_client,
    make_workspace,
    role_user,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def tenant():
    tenant = Tenant(make_workspace('Actions'), 'a')
    template_set = tenant['TemplateSet']
    template_set.invoice_template = tenant['InvoiceTemplate']
    template_set.quotation_template = tenant['QuotationTemplate']
    template_set.save()
    party = tenant['Party']
    party.default_billing_cycle = tenant['CustomerBillingCycle']
    party.save()
    ProjectStatus.objects.create(title='Planned', description='', is_done=False)
    tenant['Quotation']
    return tenant


def _post_action(client, action, row):
    url = reverse(f'admin:{row._meta.app_label}_{row._meta.model_name}_changelist')
    return client.post(url, {'action': action, '_selected_action': [row.pk]})


def _rows():
    return [model._base_manager.count() for model in (Invoice, Quotation, Project)]


@pytest.mark.parametrize('action', ['create_invoice', 'create_quotation', 'create_project'])
def test_a_viewer_creates_nothing_through_an_action(tenant, action):
    client = admin_client(role_user(tenant.workspace, Role.VIEWER))
    before = _rows()

    _post_action(client, action, tenant['Quotation'])

    assert _rows() == before


@pytest.mark.parametrize(('role', 'action'), [
    (Role.ADMIN, 'create_invoice'), (Role.ADMIN, 'create_quotation'), (Role.ADMIN, 'create_project'),
    (Role.ACCOUNTING, 'create_invoice'),
])
def test_an_action_runs_for_a_role_with_the_rights(tenant, role, action):
    client = admin_client(role_user(tenant.workspace, role))
    before = _rows()

    _post_action(client, action, tenant['Quotation'])

    assert sum(_rows()) == sum(before) + 1
