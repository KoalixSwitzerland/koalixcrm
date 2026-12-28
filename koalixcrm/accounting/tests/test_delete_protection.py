# -*- coding: utf-8 -*-
"""Bookings survive the deletion of what they refer to.

Accounting has no workspace yet, so this module covers delete protection only.
"""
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
def booking(db):
    return StandardBookingFactory()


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
    booking = StandardBookingFactory(booking_reference=invoice)

    _assert_refused(member, own, 'Invoice', invoice, booking)


def test_delete_template_of_a_period_is_refused(own):
    template = own['DocumentTemplate']
    period = StandardAccountingPeriodFactory(template_profit_loss_statement=template)
    booking = StandardBookingFactory(accounting_period=period)

    with pytest.raises(ProtectedError):
        template.delete()

    assert exists(template) and exists(period) and exists(booking)


@pytest.mark.parametrize('field', ['staff', 'last_modified_by'])
def test_admin_cannot_delete_a_user_with_bookings(admin_client, own, field):
    booking = StandardBookingFactory(**{field: own.user(field)})
    user = getattr(booking, field)

    admin_client.post(f'/admin/auth/user/{user.pk}/delete/', {'post': 'yes'})

    assert User.objects.filter(pk=user.pk).exists()
    assert exists(booking)
