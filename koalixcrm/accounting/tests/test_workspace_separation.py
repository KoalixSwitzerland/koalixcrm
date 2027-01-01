"""Each workspace keeps its own books."""
from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from koalixcrm.accounting.models import Account, Booking, TaxAccountAssignment
from koalixcrm.core.models.access import Role
from koalixcrm.core.models.pdf_export_process import PDFExportProcess
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    admin_client,
    api_client,
    make_workspace,
    role_user,
    route_for,
    stored,
)

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def first():
    return Tenant(make_workspace('First'), 'first')


@pytest.fixture
def second():
    return Tenant(make_workspace('Second'), 'second')


def _account(tenant, number, kind='A', **flags):
    values = {
        'is_open_reliabilities_account': False, 'is_open_interest_account': False,
        'is_product_inventory_activa': False, 'is_a_customer_payment_account': False, **flags}
    return tenant.create(Account, account_number=number, title=f'{tenant.tag} {number}', account_type=kind, **values)


def _account_data(number, kind='A', **flags):
    return {
        'account_number': number, 'title': 'new', 'account_type': kind, 'description': '',
        'is_open_reliabilities_account': False, 'is_open_interest_account': False,
        'is_product_inventory_activa': False, 'is_a_customer_payment_account': False, **flags}


def _client(tenant, *roles):
    """An admin client of a member with ``roles``, working in the tenant's workspace."""
    client = admin_client(role_user(tenant.workspace, *roles, username=f'{tenant.tag}-{"-".join(roles)}'))
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()
    return client


def _errors(response):
    form = response.context['adminform'].form
    return ' '.join(str(error) for errors in form.errors.values() for error in errors)


def test_the_admin_keeps_one_open_interest_account_per_workspace(first, second):
    existing = _account(first, 1100, is_open_interest_account=True)
    add = reverse('admin:accounting_account_add')
    data = {key: value for key, value in _account_data(1101, is_open_interest_account=True).items() if value}

    refused = _client(first, Role.ADMIN).post(add, data)
    accepted = _client(second, Role.ADMIN).post(add, data)

    assert 'only be one open intrests account' in _errors(refused)
    assert accepted.status_code == 302
    assert Account._base_manager.filter(is_open_interest_account=True).count() == 2
    assert stored(existing).is_open_interest_account


def test_the_open_interest_account_can_be_saved_again(first):
    account = _account(first, 1100, is_open_interest_account=True)

    response = _client(first, Role.ADMIN).post(
        reverse('admin:accounting_account_change', args=[account.pk]),
        {'account_number': 1100, 'account_type': 'A', 'title': 'renamed', 'is_open_interest_account': 'on'})

    assert response.status_code == 302, _errors(response)
    assert stored(account).title == 'renamed'


@pytest.mark.parametrize('flags', [
    {'is_open_interest_account': True}, {'is_open_reliabilities_account': True, 'kind': 'L'},
])
def test_the_rest_api_refuses_a_second_special_account(first, second, flags):
    flags = dict(flags)
    kind = flags.pop('kind', 'A')
    _account(first, 1100, kind, **flags)
    data = _account_data(1101, kind, **flags)

    refused = api_client(role_user(first.workspace, Role.ADMIN, username='a')).post(
        route_for('Account', detail=False).url(first.workspace), data, format='json')
    accepted = api_client(role_user(second.workspace, Role.ADMIN, username='b')).post(
        route_for('Account', detail=False).url(second.workspace), data, format='json')

    assert refused.status_code == 400, refused.content
    assert b'only be one' in refused.content
    assert accepted.status_code == 201, accepted.content
    assert Account._base_manager.get(pk=accepted.data['id']).workspace == second.workspace


def test_the_rest_api_refuses_an_open_interest_account_that_is_no_asset(first):
    account = _account(first, 3000, 'E')

    response = api_client(role_user(first.workspace, Role.ADMIN)).patch(
        route_for('Account').url(first.workspace, account.pk), {'is_open_interest_account': True}, format='json')

    assert response.status_code == 400, response.content
    assert not stored(account).is_open_interest_account


def test_sums_and_reports_cover_one_workspace(first, second):
    for tenant, amount in ((first, 10), (second, 700)):
        booking = tenant['Booking']
        Booking._base_manager.filter(pk=booking.pk).update(amount=amount)
    period = first['AccountingPeriod']

    response = api_client(role_user(first.workspace, Role.ACCOUNTING)).get(
        route_for('AccountingPeriod').url(first.workspace, period.pk) + 'report-data/')

    assert response.status_code == 200, response.content
    assert {row['id'] for row in response.data['accounts']} == {
        account.pk for account in Account._base_manager.filter(workspace=first.workspace)}
    assert Decimal(str(response.data['overall_assets'])) == 0
    assert stored(first['Account']).sum_of_all_bookings() == Decimal('-10')
    assert period.overall_assets() == 0


def test_a_tax_rate_needs_no_account_assignment():
    StandardTaxFactory().full_clean()


def test_the_accounting_maintains_the_tax_accounts_of_its_workspace_only(first, second):
    tax = first['Tax']
    theirs = second.create(TaxAccountAssignment, tax=second['Tax'], passiva_account=_account(second, 2200, 'L'))
    account = _account(first, 2200, 'L')
    client = _client(first, Role.ACCOUNTING)
    add = reverse('admin:accounting_taxaccountassignment_add')

    created = client.post(add, {'tax': tax.pk, 'passiva_account': account.pk})
    again = client.post(add, {'tax': tax.pk, 'passiva_account': account.pk})
    foreign = client.post(add, {'tax': tax.pk, 'passiva_account': theirs.passiva_account_id})
    foreign_tax = client.post(add, {'tax': theirs.tax_id, 'passiva_account': account.pk})
    page = client.get(reverse('admin:core_tax_change', args=[tax.pk]))

    assert created.status_code == 302, _errors(created)
    assert 'already has its accounts' in _errors(again)
    assert _errors(foreign) and _errors(foreign_tax)
    assert TaxAccountAssignment._base_manager.get(workspace=first.workspace).passiva_account == account
    inline = page.context['inline_admin_formsets'][0]
    assert [form.instance.workspace_id for form in inline.formset.initial_forms] == [first.workspace.pk]
    assert inline.has_change_permission
    assert client.get(reverse('admin:core_tax_change', args=[theirs.tax_id])).status_code != 200


def test_the_tax_page_binds_a_new_assignment_to_the_active_workspace(admin_user, first):
    tax = first['Tax']
    account = _account(first, 2200, 'L')
    client = admin_client(admin_user)
    session = client.session
    session['active_workspace_id'] = first.workspace.pk
    session.save()
    prefix = 'account_assignments'

    response = client.post(reverse('admin:core_tax_change', args=[tax.pk]), {
        'tax_rate': tax.tax_rate, 'name': tax.name,
        f'{prefix}-TOTAL_FORMS': 1, f'{prefix}-INITIAL_FORMS': 0,
        f'{prefix}-0-passiva_account': account.pk})

    assert response.status_code == 302, response.context['errors']
    assert TaxAccountAssignment._base_manager.get().workspace == first.workspace


def test_a_booking_over_rest_belongs_to_the_workspace_and_refers_to_no_document(first):
    booking = first['Booking']
    invoice = first['Invoice']
    client = api_client(role_user(first.workspace, Role.ACCOUNTING))
    url = route_for('Booking', detail=False).url(first.workspace)
    data = {
        'from_account': {'id': booking.from_account_id}, 'to_account': {'id': booking.to_account_id},
        'amount': '5.00', 'description': 'by hand', 'booking_date': '2018-07-01T00:00',
        'accounting_period': {'id': booking.accounting_period_id},
        'booking_reference': invoice.pk, 'entry_kind': 'document'}

    created = client.post(url, data, format='json')
    too_small = client.post(url, {**data, 'amount': '0.00'}, format='json')

    assert created.status_code == 201, created.content
    row = Booking._base_manager.get(pk=created.data['id'])
    assert row.workspace == first.workspace
    assert (row.booking_reference, row.entry_kind) == (None, '')
    assert created.data['credit_note_reference'] is None
    assert too_small.status_code == 400


def test_a_payment_offers_the_asset_accounts_of_the_invoice_workspace(first, second):
    own = _account(first, 1020)
    _account(second, 1020)
    client = _client(first, Role.ACCOUNTING)

    page = client.post(reverse('admin:contract_object_management_invoice_changelist'), {
        'action': 'register_payment_in_accounting', '_selected_action': [first['Invoice'].pk]})

    assert list(page.context['form'].fields['payment_account'].queryset) == [own]


def test_a_period_prints_its_report_in_its_workspace(first):
    period = first['AccountingPeriod']
    period.template_set_balance_sheet = first['BalanceSheetTemplate']
    period.save()

    response = _client(first, Role.ACCOUNTING).post(
        reverse('admin:accounting_accountingperiod_changelist'),
        {'action': 'create_pdf_of_balance_sheet', '_selected_action': [period.pk]}, follow=True)

    assert PDFExportProcess._base_manager.get().workspace == first.workspace, list(get_messages(response.wsgi_request))
