# -*- coding: utf-8 -*-
"""What the books refer to is not deleted."""
from __future__ import annotations

from typing import Any

import pytest
from django.contrib.auth.models import User
from django.db.models import ProtectedError

from koalixcrm.accounting.tests.factories.accounting_period_factory import StandardAccountingPeriodFactory
from koalixcrm.accounting.tests.factories.booking_factory import StandardBookingFactory
from koalixcrm.shared.tests.tenant_objects import Tenant, api_client, exists, make_member, make_workspace, route_for

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('all_role_rights')]


@pytest.fixture
def own(db):
    return Tenant(make_workspace('Workspace A'), 'own')


@pytest.fixture
def member(own):
    return api_client(make_member(own.workspace))


@pytest.fixture
def booking(own):
    return StandardBookingFactory(workspace=own.workspace)


def _assert_refused(member: Any, own: Tenant, model: str, row: Any, booking: Any) -> None:
    response = member.delete(route_for(model).url(own.workspace, row.pk))

    assert response.status_code == 409, f'{response.status_code}: {response.content[:300]}'
    assert 'booking' in response.content.decode().lower(), response.content
    assert exists(row) and exists(booking)


@pytest.mark.parametrize('side', ['from_account', 'to_account'])
def test_delete_account_with_bookings_is_refused(own, member, booking, side):
    _assert_refused(member, own, 'Account', getattr(booking, side), booking)


def test_delete_accounting_period_with_bookings_is_refused(own, member, booking):
    _assert_refused(member, own, 'AccountingPeriod', booking.accounting_period, booking)


def test_delete_booked_invoice_is_refused(own, member):
    invoice = own['Invoice']
    booking = StandardBookingFactory(booking_reference=invoice, workspace=own.workspace)

    _assert_refused(member, own, 'Invoice', invoice, booking)


def test_delete_template_of_a_period_is_refused(own):
    template = own['DocumentTemplate']
    period = StandardAccountingPeriodFactory(template_profit_loss_statement=template, workspace=own.workspace)
    booking = StandardBookingFactory(accounting_period=period, workspace=own.workspace)

    with pytest.raises(ProtectedError):
        template.delete()

    assert exists(template) and exists(period) and exists(booking)


@pytest.mark.parametrize('field', ['staff', 'last_modified_by'])
def test_admin_cannot_delete_a_user_with_bookings(admin_client, own, field):
    booking = StandardBookingFactory(**{field: own.user(field)}, workspace=own.workspace)
    user = getattr(booking, field)

    admin_client.post(f'/admin/auth/user/{user.pk}/delete/', {'post': 'yes'})

    assert User.objects.filter(pk=user.pk).exists()
    assert exists(booking)


@pytest.mark.parametrize(('model', 'row', 'blocking'), [
    ('Account', 'profit_account', 'product categor'),
    ('Account', 'loss_account', 'product categor'),
    ('ProductCategory', None, 'product category assignment'),
])
def test_delete_what_a_category_uses_is_refused(own, member, model, row, blocking):
    assignment = own['ProductCategoryAssignment']
    target = getattr(assignment.category, row) if row else assignment.category

    response = member.delete(route_for(model).url(own.workspace, target.pk))

    assert response.status_code == 409, f'{response.status_code}: {response.content[:300]}'
    assert blocking in response.content.decode().lower(), response.content
    assert exists(target) and exists(assignment)


@pytest.mark.parametrize('row', ['TaxAccountAssignment', 'AccountingSettings', 'Booking'])
def test_a_row_the_books_use_cannot_be_deleted(own, row):
    used_by = own[row]
    used = {
        'TaxAccountAssignment': lambda: used_by.activa_account,
        'AccountingSettings': lambda: used_by.booking_currency,
        'Booking': lambda: used_by.from_account,
    }[row]()

    with pytest.raises(ProtectedError):
        used.delete()

    assert exists(used) and exists(used_by)
