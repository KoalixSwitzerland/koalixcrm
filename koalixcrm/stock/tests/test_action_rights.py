# -*- coding: utf-8 -*-
"""A stock action needs the rights on everything it writes, in REST and admin."""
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


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Stock'), 'a')


def _url(tenant, path):
    return f'/koalixcrm_stock/api/v1/{tenant.workspace.pk}/{path}/'


# Only the refusal is asserted here, not what the action then does.
# Sales changes reservations but books no stock movement.
@pytest.mark.parametrize(('role', 'action', 'allowed'), [
    (Role.SALES, 'confirm', True),
    (Role.SALES, 'fulfill', False),
    (Role.WAREHOUSE, 'fulfill', True),
    (Role.VIEWER, 'confirm', False),
])
def test_reservation_actions(tenant, role, action, allowed):
    reservation = tenant['StockReservation']
    client = api_client(role_user(tenant.workspace, role))

    response = client.post(_url(tenant, f'stock-reservations/{reservation.pk}/{action}'))

    assert (response.status_code != 403) is allowed, response.content


@pytest.mark.parametrize(('role', 'allowed'), [(Role.WAREHOUSE, True), (Role.SALES, False)])
def test_recomputing_an_explosion(tenant, role, allowed):
    client = api_client(role_user(tenant.workspace, role))

    response = client.post(_url(tenant, 'bom-explosions/recompute'),
                           {'bill_of_materials': tenant['BillOfMaterials'].pk}, format='json')

    assert (response.status_code != 403) is allowed, response.content


@pytest.mark.parametrize(('role', 'offered'), [
    (Role.WAREHOUSE, {'action_mark_sent', 'action_confirm', 'action_cancel', 'action_fulfill'}),
    (Role.SALES, {'action_mark_sent', 'action_confirm', 'action_cancel'}),
    (Role.VIEWER, set()),
])
def test_the_admin_offers_what_the_role_may_do(tenant, role, offered):
    tenant['StockReservation']

    response = admin_client(role_user(tenant.workspace, role)).get(
        reverse('admin:stock_stockreservation_changelist'))

    form = response.context['action_form']
    choices = {name for name, _label in form.fields['action'].choices} if form else set()
    assert {name for name in choices if name.startswith('action_')} == offered
