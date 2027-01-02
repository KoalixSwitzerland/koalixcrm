# -*- coding: utf-8 -*-
"""On-hand records and balances come from the movement log: nobody writes
them over REST or in the admin."""
from __future__ import annotations

import pytest
from django.urls import reverse

from koalixcrm.shared.rejected_writes import violations
from koalixcrm.shared.tests.tenant_objects import admin_client, api_client, make_member, route_for, stored
from koalixcrm.stock.models.on_hand_record import OnHandRecord
from koalixcrm.stock.tests.factories.on_hand_record_factory import StandardOnHandRecordFactory
from koalixcrm.stock.tests.factories.stock_balance_factory import StandardStockBalanceFactory

pytestmark = [pytest.mark.django_db, pytest.mark.back_end_tests, pytest.mark.usefixtures('all_role_rights')]

_ROWS = {'OnHandRecord': StandardOnHandRecordFactory, 'StockBalance': StandardStockBalanceFactory}


@pytest.fixture(params=sorted(_ROWS))
def row(request, db):
    return _ROWS[request.param]()


@pytest.mark.parametrize('superuser', [False, True])
def test_rest_answers_405_to_every_write(row, superuser, django_user_model):
    model = type(row).__name__
    user = (django_user_model.objects.create_superuser('root') if superuser
            else make_member(row.workspace))
    client = api_client(user)
    list_url = route_for(model, detail=False).url(row.workspace)
    detail_url = route_for(model).url(row.workspace, row.pk)

    answers = [client.post(list_url, {}, format='json').status_code]
    answers += [getattr(client, method)(detail_url, {'qty_on_hand': '99'}, format='json').status_code
                for method in ('put', 'patch', 'delete')]

    assert answers == [405] * 4
    assert client.get(detail_url).status_code == 200
    assert stored(row).qty_on_hand == row.qty_on_hand or str(stored(row).qty_on_hand) == row.qty_on_hand


def test_the_admin_adds_changes_and_deletes_nothing(row, django_user_model):
    client = admin_client(django_user_model.objects.create_superuser('root'))
    session = client.session
    session['active_workspace_id'] = row.workspace.pk
    session.save()
    name = f'admin:stock_{type(row).__name__.lower()}'

    assert client.get(reverse(f'{name}_add')).status_code == 403
    assert client.post(reverse(f'{name}_change', args=[row.pk]), {'qty_on_hand': '99'}).status_code == 403
    assert client.post(reverse(f'{name}_delete', args=[row.pk]), {'post': 'yes'}).status_code == 403


def test_a_second_row_of_a_stock_key_is_reported(db):
    row = StandardOnHandRecordFactory()
    second = OnHandRecord(
        workspace=row.workspace, variant=row.variant, location=row.location, qty_on_hand=1, uom=row.uom)

    assert violations(second, ['location']) == {'location': ['This value is already in use.']}
