"""PATCH with a part of the fields changes that part only."""
from __future__ import annotations

from decimal import Decimal

import pytest

from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.shared.tests.tenant_objects import api_client, make_workspace, route_for

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def workspace():
    return make_workspace('Patch')


@pytest.mark.parametrize('payload', [{'name': 'new'}, {'tax_rate': '3.5'}, {}])
def test_patch_tax(admin_user, workspace, payload):
    tax = StandardTaxFactory(workspace=workspace)
    before = (str(tax.name), Decimal(tax.tax_rate))

    response = api_client(admin_user).patch(route_for('Tax').url(workspace, tax.pk), payload, format='json')

    assert response.status_code == 200, response.content[:300]
    tax.refresh_from_db()
    assert (tax.name, tax.tax_rate) == (
        payload.get('name', before[0]), Decimal(payload.get('tax_rate', before[1])))


@pytest.mark.parametrize('rate', ['abc', '', '8.123', '12345'])
def test_an_invalid_tax_rate_is_refused(admin_user, workspace, rate):
    tax = StandardTaxFactory(workspace=workspace)

    response = api_client(admin_user).patch(
        route_for('Tax').url(workspace, tax.pk), {'tax_rate': rate}, format='json')

    assert response.status_code == 400, response.content[:300]
    assert 'tax_rate' in response.json()


@pytest.mark.parametrize('field', ['description', 'short_name'])
def test_patch_unit_keeps_the_rest(admin_user, workspace, field):
    parent = StandardUnitFactory(short_name='box')
    unit = StandardUnitFactory(short_name='pc', description='piece', is_a_fraction_of=parent)

    response = api_client(admin_user).patch(
        route_for('Unit').url(workspace, unit.pk), {field: 'new'}, format='json')

    assert response.status_code == 200, response.content[:300]
    unit.refresh_from_db()
    assert getattr(unit, field) == 'new'
    assert unit.is_a_fraction_of_id == parent.pk
