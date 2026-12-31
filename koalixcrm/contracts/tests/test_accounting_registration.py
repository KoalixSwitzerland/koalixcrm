"""Booking invoices, credit notes and payments into the accounting."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from koalixcrm.accounting.models import (
    AccountingPeriod,
    Booking,
    ProductCategory,
    ProductCategoryAssignment,
)
from koalixcrm.accounting.tests.factories.account_factory import (
    OpenInterestAccountFactory,
    StandardAccountFactory,
)
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def tenant():
    return Tenant(make_workspace('Bookkeeping'), 'b')


@pytest.fixture
def client(admin_user, tenant):
    client = admin_client(admin_user)
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()
    return client


@pytest.fixture
def period(tenant):
    return _period(tenant, -30, 30)


def _period(tenant, begin, end, title='now'):
    return tenant.create(
        AccountingPeriod, title=title, begin=date.today() + timedelta(days=begin),
        end=date.today() + timedelta(days=end))


@pytest.fixture
def open_interest(tenant):
    return OpenInterestAccountFactory(workspace=tenant.workspace)


@pytest.fixture
def bank(tenant):
    return StandardAccountFactory(account_number=1020, title='Bank', workspace=tenant.workspace)


def _category(tenant, number):
    profit = StandardAccountFactory(
        account_number=number, title=f'Revenue {number}', account_type='E', workspace=tenant.workspace)
    loss = StandardAccountFactory(
        account_number=number + 1000, title=f'Expense {number}', account_type='S', workspace=tenant.workspace)
    return tenant.create(ProductCategory, title=f'category {number}', profit_account=profit, loss_account=loss)


def _product(tenant, category=None, suffix=''):
    other = Tenant(tenant.workspace, f'{tenant.tag}{suffix}') if suffix else tenant
    product = other['Product']
    if category is not None:
        ProductCategoryAssignment.objects.get_or_create(product_type_id=product.pk, defaults={'category': category, 'workspace': tenant.workspace})
    return product


def _invoice(tenant, total, positions, tax='0'):
    """An invoice with a calculated price and positions of (product, price)."""
    invoice = tenant['Invoice']
    Invoice._base_manager.filter(pk=invoice.pk).update(
        last_calculated_price=Decimal(total), last_calculated_tax=Decimal(tax), last_pricing_date=date.today())
    CommercialDocumentPosition._base_manager.filter(commercial_document_id=invoice.pk).delete()
    for number, (product, price) in enumerate(positions, start=1):
        tenant.create(
            CommercialDocumentPosition, commercial_document_id=invoice.pk, position_number=number, quantity=1,
            product_type_id=product.pk if product else None, overwrite_product_price=True,
            position_price_per_unit=Decimal(price), last_calculated_price=Decimal(price),
            last_calculated_tax=Decimal(0))
    return invoice


def _act(client, name, document, action, **data):
    url = reverse(f'admin:contract_object_management_{name}_changelist')
    return client.post(url, {'action': action, '_selected_action': [document.pk], **data}, follow=True)


def _register(client, invoice):
    return _act(client, 'invoice', invoice, 'register_invoice_in_accounting')


def _messages(response):
    return ' '.join(str(message) for message in get_messages(response.wsgi_request))


def _bookings():
    return sorted((b.from_account.account_number, b.to_account.account_number, b.amount)
                  for b in Booking.objects.all())


def test_invoice_is_booked_from_the_profit_account_to_open_interest(client, tenant, period, open_interest):
    product = _product(tenant, _category(tenant, 3000))
    invoice = _invoice(tenant, '90', [(product, '100')])

    response = _register(client, invoice)

    assert response.status_code == 200
    assert _bookings() == [(3000, 1100, Decimal('90.00'))], _messages(response)
    booking = Booking.objects.get()
    assert booking.booking_reference_id == invoice.pk
    assert booking.accounting_period == period
    assert booking.staff == booking.last_modified_by


def test_positions_of_one_profit_account_and_of_two_are_added_up(client, tenant, period, open_interest):
    services, goods = _category(tenant, 3000), _category(tenant, 3200)
    positions = [(_product(tenant, services), '10'), (_product(tenant, services, 'x'), '20'),
                 (_product(tenant, goods, 'y'), '5')]
    invoice = _invoice(tenant, '35', positions)

    response = _register(client, invoice)

    assert _bookings() == [(3000, 1100, Decimal('30.00')), (3200, 1100, Decimal('5.00'))], _messages(response)


@pytest.mark.parametrize(('case', 'word'), [
    ('tax', 'tax'),
    ('no category', 'category'),
    ('no product', 'category'),
    ('discount over two accounts', 'differ'),
    ('no price', 'price'),
    ('no open interest account', 'open interest'),
    ('no accounting period', 'accounting period'),
])
def test_an_invoice_that_cannot_be_booked_is_reported(client, tenant, case, word):
    if case != 'no accounting period':
        _period(tenant, -1, 1)
    if case != 'no open interest account':
        OpenInterestAccountFactory(workspace=tenant.workspace)
    category = None if case == 'no category' else _category(tenant, 3000)
    product = None if case == 'no product' else _product(tenant, category)
    positions = [(product, '10')]
    total = {'discount over two accounts': '13', 'no price': '0'}.get(case, '10')
    if case == 'discount over two accounts':
        positions.append((_product(tenant, _category(tenant, 3200), 'y'), '5'))
    invoice = _invoice(tenant, total, positions, tax='0.81' if case == 'tax' else '0')

    response = _register(client, invoice)

    assert response.status_code == 200
    assert word in _messages(response).lower()
    assert not Booking.objects.exists()


def test_an_invoice_is_not_booked_twice_even_in_a_later_period(client, tenant, period, open_interest):
    invoice = _invoice(tenant, '10', [(_product(tenant, _category(tenant, 3000)), '10')])
    _register(client, invoice)
    AccountingPeriod.objects.filter(pk=period.pk).update(
        begin=date.today() - timedelta(days=60), end=date.today() - timedelta(days=31))
    _period(tenant, 0, 30, title='next')

    response = _register(client, invoice)

    assert 'already registered' in _messages(response)
    assert Booking.objects.count() == 1


def test_payment_is_booked_and_does_not_block_the_invoice(client, tenant, period, open_interest, bank):
    invoice = _invoice(tenant, '10', [(_product(tenant, _category(tenant, 3000)), '10')])
    page = _act(client, 'invoice', invoice, 'register_payment_in_accounting')
    assert page.status_code == 200

    response = _act(client, 'invoice', invoice, 'register_payment_in_accounting', post='yes', register='register',
                    payment_amount='10', payment_account=bank.pk)

    assert response.status_code == 200
    assert _bookings() == [(1100, 1020, Decimal('10.00'))], _messages(response)
    _register(client, invoice)
    assert (3000, 1100, Decimal('10.00')) in _bookings()


@pytest.mark.parametrize(('case', 'word'), [('no open interest account', 'open interest'),
                                            ('no accounting period', 'accounting period')])
def test_a_payment_that_cannot_be_booked_is_reported(client, tenant, bank, case, word):
    if case != 'no accounting period':
        _period(tenant, -1, 1)
    if case != 'no open interest account':
        OpenInterestAccountFactory(workspace=tenant.workspace)
    invoice = _invoice(tenant, '10', [])

    response = _act(client, 'invoice', invoice, 'register_payment_in_accounting', post='yes', register='register',
                    payment_amount='10', payment_account=bank.pk)

    assert response.status_code == 200
    assert word in _messages(response).lower()
    assert not Booking.objects.exists()


def test_a_credit_note_is_refused_with_a_reason(client, tenant, period, open_interest):
    credit_note = tenant['CreditNote']
    type(credit_note)._base_manager.filter(pk=credit_note.pk).update(
        last_calculated_price=Decimal('10'), last_calculated_tax=Decimal(0), last_pricing_date=date.today())

    response = _act(client, 'creditnote', credit_note, 'register_credit_note_in_accounting')

    assert response.status_code == 200
    assert 'by hand' in _messages(response)
    assert not Booking.objects.exists()


@pytest.mark.parametrize(('begin', 'end'), [(0, 30), (-30, 0), (0, 0)])
def test_the_first_and_last_day_belong_to_the_accounting_period(tenant, begin, end):
    period = _period(tenant, begin, end, title='edge')

    assert AccountingPeriod.get_current_valid_accounting_period(period.workspace) == period


def _pay(client, documents, account, amount='10'):
    url = reverse('admin:contract_object_management_invoice_changelist')
    return client.post(url, {
        'action': 'register_payment_in_accounting', '_selected_action': [d.pk for d in documents],
        'post': 'yes', 'register': 'register', 'payment_amount': amount, 'payment_account': account.pk}, follow=True)


def test_payment_takes_one_invoice_at_a_time(client, tenant, period, open_interest, bank):
    first = _invoice(tenant, '10', [])
    second = Tenant(tenant.workspace, 'second')['Invoice']
    url = reverse('admin:contract_object_management_invoice_changelist')
    selection = {'action': 'register_payment_in_accounting', '_selected_action': [first.pk, second.pk]}

    page = client.post(url, selection, follow=True)
    response = _pay(client, [first, second], bank)

    for answer in (page, response):
        assert answer.status_code == 200
        assert 'one invoice' in _messages(answer)
    assert not Booking.objects.exists()


@pytest.mark.parametrize(('amount', 'account'), [
    ('10', 'open interest'), ('0', 'bank'), ('-5', 'bank'), ('1.005', 'bank'), ('ten', 'bank'),
])
def test_a_wrong_payment_is_shown_on_the_form(client, tenant, period, open_interest, bank, amount, account):
    invoice = _invoice(tenant, '10', [])

    response = _pay(client, [invoice], bank if account == 'bank' else open_interest, amount)

    assert response.status_code == 200
    assert 'errorlist' in response.content.decode()
    assert not Booking.objects.exists()


def test_an_invoice_is_booked_completely_or_not_at_all(
        admin_user, tenant, period, open_interest, monkeypatch):
    positions = [(_product(tenant, _category(tenant, 3000)), '10'), (_product(tenant, _category(tenant, 3200), 'y'), '5')]
    invoice = Invoice._base_manager.get(pk=_invoice(tenant, '15', positions).pk)
    book, calls = Invoice._book, []

    def fail_second(self, *args):
        calls.append(args)
        if len(calls) == 2:
            raise RuntimeError('database gone')
        book(self, *args)

    monkeypatch.setattr(Invoice, '_book', fail_second)

    with pytest.raises(RuntimeError):
        invoice.register_invoice_in_accounting(SimpleNamespace(user=admin_user))

    assert not Booking.objects.exists()
