"""The stock actions neither reach into another workspace nor fail on an unknown reference."""
from __future__ import annotations

import pytest

from koalixcrm.shared.tests.tenant_objects import Tenant, api_client, make_workspace, route_for
from koalixcrm.stock.models.goods_receipt import GoodsReceipt
from koalixcrm.stock.models.stock_movement import StockMovement

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def own():
    return Tenant(make_workspace('Own'), 'own')


@pytest.fixture
def foreign():
    return Tenant(make_workspace('Foreign'), 'foreign')


@pytest.fixture
def client(admin_user):
    return api_client(admin_user)


@pytest.mark.parametrize('broken', ['supplier_party', 'variant', 'target_location'])
def test_ingest_refuses_a_foreign_reference(client, own, foreign, broken):
    line = {'variant': own['ProductVariant'].pk, 'expected_qty': '1', 'target_location': own['Location'].pk}
    payload = {'supplier_party': own['Party'].pk, 'lines': [line]}
    values = {'supplier_party': foreign['Party'], 'variant': foreign['ProductVariant'],
              'target_location': foreign['Location']}
    (payload if broken == 'supplier_party' else line)[broken] = values[broken].pk
    url = route_for('GoodsReceipt', detail=False).url(own.workspace) + 'ingest/'

    response = client.post(url, payload, format='json')

    assert response.status_code == 400, response.content[:300]
    assert not GoodsReceipt._base_manager.exists()


def test_complete_refuses_a_foreign_location(client, own, foreign):
    order = own['ProductionOrder']
    type(order)._base_manager.filter(pk=order.pk).update(status='IN_PROGRESS')
    url = route_for('ProductionOrder').url(own.workspace, order.pk) + 'complete/'

    response = client.post(url, {'destination_location': foreign['Location'].pk,
                                 'finished_variant': own['ProductVariant'].pk}, format='json')

    assert response.status_code == 400, response.content[:300]
    assert not StockMovement._base_manager.exists()


def test_recompute_refuses_a_foreign_bill_of_materials(client, own, foreign):
    url = route_for('BillOfMaterialsExplosion', detail=False).url(own.workspace) + 'recompute/'

    response = client.post(url, {'bill_of_materials': foreign['BillOfMaterials'].pk}, format='json')

    assert response.status_code == 400, response.content[:300]
    assert 'bill_of_materials' in response.json()


@pytest.mark.parametrize('value', ['abc', ['1'], {}])
def test_an_id_that_is_no_number_is_refused(client, own, value):
    order = own['ProductionOrder']
    type(order)._base_manager.filter(pk=order.pk).update(status='IN_PROGRESS')
    order_url = route_for('ProductionOrder').url(own.workspace, order.pk)
    recompute = route_for('BillOfMaterialsExplosion', detail=False).url(own.workspace) + 'recompute/'
    finished = {'destination_location': value, 'finished_variant': own['ProductVariant'].pk}

    answers = [client.post(order_url + 'pick-components/', {'source_location': value}, format='json'),
               client.post(order_url + 'complete/', finished, format='json'),
               client.post(recompute, {'bill_of_materials': value}, format='json')]

    assert [answer.status_code for answer in answers] == [400, 400, 400]
