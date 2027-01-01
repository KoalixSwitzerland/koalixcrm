# -*- coding: utf-8 -*-
"""What the accounting API refuses with 400 instead of storing it or failing."""
from __future__ import annotations

import pytest

from koalixcrm.accounting.models import Booking, ProductCategory
from koalixcrm.accounting.tests.bookkeeping import Books
from koalixcrm.core.models.access import Role
from koalixcrm.shared.tests.tenant_objects import api_client, role_user

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def books():
    return Books()


@pytest.fixture
def post(books):
    client = api_client(role_user(books.workspace, Role.ACCOUNTING))
    root = f'/koalixcrm_accounting/api/v1/{books.workspace.pk}/'
    return lambda route, body: client.post(f'{root}{route}/', body, format='json')


def test_the_accounts_of_a_product_category_have_the_right_type(books, post):
    earnings, spendings = books.account(3000, 'E'), books.account(4000, 'S')
    body = {'title': 'goods', 'profit_account': {'id': earnings.pk}, 'loss_account': {'id': spendings.pk}}

    for name in ('profit_account', 'loss_account'):
        response = post('product-categories', {**body, name: {'id': books.bank.pk}})
        assert (response.status_code, list(response.data)) == (400, [name])
    assert not ProductCategory._base_manager.exists()
    assert post('product-categories', body).status_code == 201


def test_a_booking_needs_its_accounts_and_period_but_no_description(books, post):
    earnings = books.account(3000, 'E')
    body = {'from_account': {'id': earnings.pk}, 'to_account': {'id': books.bank.pk}, 'amount': '5.00',
            'booking_date': '2026-12-31T10:00', 'accounting_period': {'id': books.period.pk}}

    for name in ('from_account', 'to_account', 'accounting_period'):
        assert post('bookings', {**body, name: {}}).status_code == 400
    assert not Booking._base_manager.exists()
    assert post('bookings', body).status_code == 201
