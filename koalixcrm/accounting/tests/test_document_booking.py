# -*- coding: utf-8 -*-
"""Booking invoices, credit notes, payments and refunds."""
from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse

from koalixcrm.accounting import document_booking
from koalixcrm.accounting.models import (
    AccountingPeriod,
    AccountingSettings,
    Booking,
    ProductCategoryAssignment,
    TaxAccountAssignment,
)
from koalixcrm.accounting.tests.bookkeeping import Books, act, client_for, entries, messages_of
from koalixcrm.contracts.booked import is_booked
from koalixcrm.contracts.models.commercial_document import CommercialDocument
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.core.exceptions import BookingNotPossible
from koalixcrm.core.models.access import Role
from koalixcrm.core.models.currency import Currency
from koalixcrm.core.models.currency_transform import CurrencyTransform
from koalixcrm.core.models.tax import Tax
from koalixcrm.products.models.product import Product
from koalixcrm.shared.tests.tenant_objects import role_user

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]

D = Decimal


@pytest.fixture
def books():
    return Books()


@pytest.fixture
def client(admin_user, books):
    return client_for(admin_user, books)


def _sums(books):
    """What went to the open interest account, less what came from it."""
    number = books.open_interest.account_number
    return sum((amount if to == number else -amount if source == number else D(0)
                for source, to, amount in entries()), D(0))


def test_an_invoice_is_shared_between_profit_and_tax_accounts(books, admin_user):
    low, high = books.tax('2.60', 2200), books.tax('8.10', 2210)
    services, goods = books.category(3000), books.category(3200)
    invoice = books.invoice(
        [(books.product(services, high), '3', '33.35'), (books.product(goods, low), '1', '19.99'),
         (books.product(goods, high), '2', '0.07')], discount=D('7.5'))

    document_booking.book_invoice(invoice, admin_user)

    nets = {3000: D('100.05'), 3200: D('19.99') + D('0.14')}
    taxes = {2200: D('0.52'), 2210: D('8.10') + D('0.01')}
    price, tax = invoice.last_calculated_price, invoice.last_calculated_tax
    assert price % D('0.05') == 0 and tax % D('0.05') == 0
    assert len(entries()) == 5
    booked = {}
    for source, to, amount in entries():
        assert to == books.open_interest.account_number
        booked[source] = booked.get(source, 0) + amount
    assert booked[3000] + booked[3200] == price
    assert booked[2200] + booked[2210] == tax
    assert abs(booked[3200] - price * nets[3200] / sum(nets.values())) <= D('0.01')
    assert abs(booked[2200] - tax * taxes[2200] / sum(taxes.values())) <= D('0.01')
    booking = Booking._base_manager.first()
    assert (booking.booking_reference_id, booking.entry_kind) == (invoice.pk, 'document')
    assert booking.accounting_period == books.period
    assert booking.booking_date == invoice.date_of_creation
    assert booking.staff == booking.last_modified_by == admin_user
    assert is_booked(invoice)


def _by_tax(reverse=False):
    """Per booking of a document: the profit or tax account, the tax rate and the amount."""
    return sorted(((b.to_account if reverse else b.from_account).account_number, b.tax.tax_rate, b.amount)
                  for b in Booking._base_manager.filter(entry_kind='document'))


@pytest.mark.parametrize('kind', ['invoice', 'credit_note'])
def test_each_tax_rate_has_its_own_bookings_on_the_same_accounts(books, admin_user, kind):
    # Two rates, one profit account and one tax account.
    category, low = books.category(3000), books.tax('2.60', 2200)
    high = books.tax('8.10', None)
    account = TaxAccountAssignment._base_manager.get(tax=low).passiva_account
    books.tenant.create(TaxAccountAssignment, tax=high, passiva_account=account)
    document = getattr(books, kind)([
        (books.product(category, high), '1', '150'), (books.product(category, low), '1', '100'),
        (books.product(category, high), '1', '50')])

    getattr(document_booking, f'book_{kind}')(document, admin_user)

    assert _by_tax(reverse=kind == 'credit_note') == [
        (2200, D('2.60'), D('2.60')), (2200, D('8.10'), D('16.20')),
        (3000, D('2.60'), D('100.00')), (3000, D('8.10'), D('200.00'))]


def _unremembered(document):
    """As documents calculated before the position kept its tax rate."""
    CommercialDocumentPosition._base_manager.filter(commercial_document=document.pk).update(
        calculated_tax_class=None)


@pytest.mark.parametrize('remembered', [True, False])
def test_a_document_keeps_its_tax_rate_when_the_product_gets_a_new_one(books, admin_user, remembered):
    old, new = books.tax('7.60', 2200), books.tax('8.10', 2210)
    product = books.product(books.category(3000), old)
    invoice = books.invoice([(product, '1', '200')])
    Product._base_manager.filter(pk=product.pk).update(tax_class=new)
    if not remembered:
        _unremembered(invoice)

    document_booking.book_invoice(invoice, admin_user)

    assert _by_tax() == [(2200, D('7.60'), D('15.20')), (3000, D('7.60'), D('200.00'))]


def test_tax_that_no_rate_of_the_workspace_gives_is_refused(books, admin_user):
    old, new = books.tax('7.60', 2200), books.tax('8.10', 2210)
    product = books.product(books.category(3000), old)
    invoice = books.invoice([(product, '1', '200')])
    Product._base_manager.filter(pk=product.pk).update(tax_class=new)
    _unremembered(invoice)
    Tax._base_manager.filter(pk=old.pk).update(tax_rate=D('3.80'))
    # A rate of another workspace does not help.
    Books('Other').tax('7.60', 2200)

    with pytest.raises(BookingNotPossible, match='or more than one does: 1'):
        document_booking.book_invoice(invoice, admin_user)
    assert not Booking._base_manager.exists()

    again = books.tax('7.60', 2201)
    document_booking.book_invoice(invoice, admin_user)
    assert {booking.tax for booking in Booking._base_manager.all()} == {again}


def test_of_two_equal_rates_the_one_of_the_product_is_taken(books, admin_user):
    taxes = [books.tax('7.60', number) for number in (2200, 2210)]
    product = books.product(books.category(3000), taxes[1])
    invoice = books.invoice([(product, '1', '200')])
    _unremembered(invoice)
    Product._base_manager.filter(pk=product.pk).update(tax_class=books.tax('8.10', 2220))
    with pytest.raises(BookingNotPossible, match='more than one'):
        document_booking.book_invoice(invoice, admin_user)

    Product._base_manager.filter(pk=product.pk).update(tax_class=taxes[1])
    document_booking.book_invoice(invoice, admin_user)

    assert {booking.tax for booking in Booking._base_manager.all()} == {taxes[1]}


def test_the_remembered_rate_goes_before_an_equal_one_of_the_product(books, admin_user):
    remembered, other = books.tax('7.60', 2200), books.tax('7.60', 2210)
    product = books.product(books.category(3000), remembered)
    invoice = books.invoice([(product, '1', '200')])
    Product._base_manager.filter(pk=product.pk).update(tax_class=other)

    document_booking.book_invoice(invoice, admin_user)

    assert {booking.tax for booking in Booking._base_manager.all()} == {remembered}


def test_a_copied_position_keeps_the_remembered_rate(books):
    invoice = books.invoice([(books.product(books.category(3000), books.tax('7.60', 2200)), '1', '200')])
    source = CommercialDocumentPosition._base_manager.get(commercial_document=invoice.pk)
    copy = CommercialDocumentPosition()

    copy.create_position(source, books.credit_note())

    copy.refresh_from_db()
    assert copy.calculated_tax_class == source.calculated_tax_class is not None


def test_a_payment_and_a_refund_have_no_tax_rate(books, admin_user):
    invoice, note = books.invoice(), books.credit_note()
    document_booking.register_payment(invoice, D('5'), books.bank, admin_user)
    document_booking.book_credit_note(note, admin_user)
    document_booking.register_refund(note, D('5'), books.bank, admin_user)

    assert set(Booking._base_manager.exclude(entry_kind='document').values_list('tax', flat=True)) == {None}


def test_the_bookings_always_add_up_to_the_totals_of_the_document(books, admin_user):
    chance = random.Random(4)
    taxes = [books.tax('2.60', 2200), books.tax('8.10', 2210), books.tax('3.80', 2220)]
    categories = [books.category(number) for number in (3000, 3100, 3200)]
    products = [books.product(category, tax) for category in categories for tax in taxes]
    for _round in range(15):
        Booking._base_manager.all()._raw_delete(Booking._base_manager.db)
        positions = [(chance.choice(products), str(D(chance.randint(1, 4000)) / 1000),
                      str(D(chance.randint(-500, 9000)) / 100)) for _ in range(chance.randint(1, 6))]
        invoice = books.invoice(positions, discount=chance.choice([None, D('3'), D('33.33')]))
        if invoice.last_calculated_price < D('0.01'):
            continue

        document_booking.book_invoice(invoice, admin_user)

        assert _sums(books) == invoice.last_calculated_price + invoice.last_calculated_tax
        assert all(amount >= D('0.01') for *_, amount in entries())


def test_the_stored_totals_of_1_14_are_booked_although_they_were_cut_off(books, admin_user):
    # 99.99 net and 8.10 tax; 1.14 cut both down to the step of 0.05.
    product = books.product(books.category(3200), books.tax('8.10', 2210))
    invoice = books.invoice([(product, '3', '33.33')])
    Invoice._base_manager.filter(pk=invoice.pk).update(
        last_calculated_price=D('99.95'), last_calculated_tax=D('8.05'))

    document_booking.book_invoice(invoice, admin_user)

    number = books.open_interest.account_number
    assert entries() == [(2210, number, D('8.05')), (3200, number, D('99.95'))]


def test_a_product_price_below_a_cent_is_booked_as_calculated(books, admin_user):
    # 1000 pieces at 0.25 x 0.5 cost 125.00; the position stores the unit price with two decimals.
    product = books.product(books.category(3200), books.tax('0.00', None))
    CurrencyTransform.objects.create(
        from_currency=Currency.objects.create(description='other', short_name='EUR', rounding='0.01'),
        to_currency=books.currency, product_type=product, factor=D('0.5'))
    invoice = books.invoice([(product, '1000', '0.12')])
    CommercialDocumentPosition._base_manager.filter(commercial_document=invoice.pk).update(
        overwrite_product_price=False, last_calculated_price=D('125.00'))
    Invoice._base_manager.filter(pk=invoice.pk).update(last_calculated_price=D('125.00'))

    document_booking.book_invoice(invoice, admin_user)

    assert _sums(books) == D('125.00')


@pytest.mark.parametrize('change', [{'quantity': D('10001')}, {'position_price_per_unit': D('1.01')},
                                    {'discount': D('0.01')}])
def test_a_changed_position_with_a_product_price_is_refused(books, admin_user, change):
    # A large quantity must not hide the change.
    invoice = books.invoice([(books.simple_product(), '10000', '1.00')])
    CommercialDocumentPosition._base_manager.filter(commercial_document=invoice.pk).update(
        overwrite_product_price=False, **change)

    with pytest.raises(BookingNotPossible):
        document_booking.book_invoice(invoice, admin_user)


def test_a_position_added_after_the_calculation_is_refused(books, admin_user):
    product = books.simple_product()
    invoice = books.invoice([(product, '10000', '1.00')])
    CommercialDocumentPosition._base_manager.filter(commercial_document=invoice.pk).update(
        overwrite_product_price=False)
    books.tenant.create(
        CommercialDocumentPosition, commercial_document_id=invoice.pk, position_number=2, quantity=D(1),
        product_type_id=product.pk, overwrite_product_price=True, position_price_per_unit=D('0.05'), discount=None)

    with pytest.raises(BookingNotPossible):
        document_booking.book_invoice(invoice, admin_user)


def test_tax_that_no_position_explains_is_refused(books, admin_user):
    product = books.product(books.category(3200), books.tax('8.10', 2210))
    invoice = books.invoice([(product, '1', '0.05'), (product, '1', '0.05')])
    CommercialDocumentPosition._base_manager.filter(commercial_document=invoice.pk).update(last_calculated_tax=0)
    Invoice._base_manager.filter(pk=invoice.pk).update(last_calculated_tax=D('0.05'))

    with pytest.raises(BookingNotPossible):
        document_booking.book_invoice(invoice, admin_user)
    assert not Booking._base_manager.exists()


def test_shares_add_up_and_the_largest_takes_the_difference(books):
    accounts = [books.account(number, 'E') for number in (3003, 3001, 3002)]
    tax = books.tax('0.00', None)
    third = {(account, tax): D('33.333') for account in accounts}
    shares = document_booking._split(D('100.00'), third)
    assert [shares[a, tax] for a in accounts] == [D('33.33'), D('33.34'), D('33.33')]
    chance = random.Random(7)
    for _round in range(500):
        amounts = {(a, tax): D(chance.randint(-9999, 99999)) / 1000 for a in accounts}
        total = sum(amounts.values()).quantize(D('0.01')) + D(chance.randint(-5, 5)) / 100
        shares = document_booking._split(total, amounts)
        assert sum(shares.values()) == total
        assert sorted(abs(shares[key] - amounts[key]) for key in amounts)[-2] <= D('0.005')


@pytest.mark.parametrize('deduction, total, low', [
    ('-310.38', '0.05', D('8.05')), ('-311.00', '0.00', D('8.10')), ('-311.54', '0.00', D('8.10'))])
def test_taxes_that_nearly_cancel_out_keep_their_amount_per_rate(books, admin_user, deduction, total, low):
    # 8.10 at the high rate against about as much at the low one.
    category, none = books.category(3000), books.tax('0.00', None)
    invoice = books.invoice([
        (books.product(category, books.tax('8.10', 2210)), '1', '100'),
        (books.product(category, books.tax('2.60', 2200)), '1', deduction), (books.product(category, none), '1', '500')])
    assert invoice.last_calculated_tax == D(total)

    document_booking.book_invoice(invoice, admin_user)

    taxes = {source if to == 1100 else to: amount if to == 1100 else -amount
             for source, to, amount in entries() if 3000 not in (source, to)}
    assert sum(taxes.values()) == invoice.last_calculated_tax
    assert abs(taxes[2210] - D('8.10')) <= D('0.03') and abs(taxes[2200] + low) <= D('0.05')


def test_a_negative_share_is_booked_the_other_way_round(books, admin_user):
    goods, returns = books.category(3000), books.category(3200)
    tax = books.tax('0.00', None)
    invoice = books.invoice([(books.product(goods, tax), '1', '100'), (books.product(returns, tax), '1', '-20')])

    document_booking.book_invoice(invoice, admin_user)

    assert entries() == [(1100, 3200, D('20.00')), (3000, 1100, D('100.00'))]


def test_a_credit_note_is_booked_in_reverse(books, admin_user):
    product = books.product(books.category(3000), books.tax('8.10', 2200))
    invoice = books.invoice([(product, '1', '100')])
    document_booking.book_invoice(invoice, admin_user)
    day = date.today() - timedelta(days=3)
    note = books.credit_note([(product, '1', '100')], corrects_invoice=invoice, issue_date=day)

    document_booking.book_credit_note(note, admin_user)

    assert entries() == [(1100, 2200, D('8.10')), (1100, 3000, D('100.00')),
                         (2200, 1100, D('8.10')), (3000, 1100, D('100.00'))]
    note.refresh_from_db()
    assert note.status == 'B' and is_booked(note)
    booking = Booking._base_manager.filter(credit_note_reference=note).first()
    assert (booking.booking_date.date(), booking.booking_reference_id) == (day, None)


def test_a_credit_note_without_corrected_invoice_is_booked(books, admin_user):
    note = books.credit_note()

    document_booking.book_credit_note(note, admin_user)

    assert entries() == [(1100, 3000, D('100.00'))]


@pytest.mark.parametrize('kind', ['invoice', 'credit_note'])
def test_a_document_is_booked_once_even_after_the_open_interest_account_changed(books, admin_user, kind):
    document = getattr(books, kind)()
    book = getattr(document_booking, f'book_{kind}')
    book(document, admin_user)
    books.open_interest.is_open_interest_account = False
    books.open_interest.save()
    books.bank.is_open_interest_account = True
    books.bank.save()

    with pytest.raises(BookingNotPossible, match='already registered'):
        book(document, admin_user)

    assert len(entries()) == 1


def test_a_booking_of_1_14_locks_its_invoice(books, admin_user):
    invoice = books.invoice()
    books.tenant.create(
        Booking, from_account=books.bank, to_account=books.open_interest, amount=1, booking_date='2024-01-01T00:00Z',
        accounting_period=books.period, staff=admin_user, last_modified_by=admin_user,
        booking_reference=invoice, entry_kind='document')

    with pytest.raises(BookingNotPossible, match='already registered'):
        document_booking.book_invoice(invoice, admin_user)


def _without_product(books):
    invoice = books.invoice([(books.simple_product(), '1', '10'), (None, '1', '5'), (None, '1', '5')])
    return invoice, 'without product: 2, 3'


def _without_category(books):
    invoice = books.invoice([(books.simple_product(), '1', '10'), (books.product(tax=books.tax('0', None)), '1', '5')])
    return invoice, 'no accounting product category: 2'


def _category_of_another_workspace(books):
    invoice = books.invoice()
    other = Books('Other', settings=False)
    ProductCategoryAssignment._base_manager.all().update(workspace=other.workspace)
    return invoice, 'no accounting product category: 1'


def _no_settings(books):
    invoice = books.invoice()
    AccountingSettings._base_manager.all()._raw_delete(AccountingSettings._base_manager.db)
    return invoice, 'no booking currency'


def _other_currency(books):
    invoice = books.invoice()
    other = Currency.objects.create(description='other', short_name='EUR')
    Invoice._base_manager.filter(pk=invoice.pk).update(currency=other)
    return invoice, 'not the booking currency'


def _no_period(books):
    AccountingPeriod._base_manager.all().delete()
    return books.invoice(), 'No accounting period'


def _two_periods(books):
    books.make_period(0, 5, title='too')
    return books.invoice(), 'More than one accounting period'


def _no_open_interest(books):
    invoice = books.invoice()
    books.open_interest.is_open_interest_account = False
    books.open_interest.save()
    return invoice, 'open interest'


def _no_tax_account(books):
    product = books.product(books.category(3200), books.tax('8.10', None))
    return books.invoice([(product, '1', '10')]), 'no passiva account'


def _changed_position(books):
    invoice = books.invoice()
    CommercialDocumentPosition._base_manager.filter(commercial_document=invoice.pk).update(quantity=2)
    return invoice, 'do not give the totals'


def _changed_discount(books):
    invoice = books.invoice()
    Invoice._base_manager.filter(pk=invoice.pk).update(discount=1)
    return invoice, 'do not give the totals'


def _changed_tax(books):
    invoice = books.invoice()
    CommercialDocumentPosition._base_manager.filter(commercial_document=invoice.pk).update(last_calculated_tax=1)
    return invoice, 'do not give the totals'


def _no_price(books):
    return books.invoice([(books.simple_product(), '1', '0')]), 'no price'


def _shares_add_up_to_zero(books):
    tax = books.tax('0', None)
    invoice = books.invoice([(books.product(books.category(3200), tax), '1', '5'),
                             (books.product(books.category(3300), tax), '1', '-5')])
    Invoice._base_manager.filter(pk=invoice.pk).update(last_calculated_price=1)
    return invoice, 'do not give the totals'


@pytest.mark.parametrize('case', [
    _without_product, _without_category, _category_of_another_workspace, _no_settings, _other_currency, _no_period,
    _two_periods, _no_open_interest, _no_tax_account, _changed_position, _changed_discount, _changed_tax, _no_price,
    _shares_add_up_to_zero,
])
def test_a_refused_invoice_is_named_with_the_reason_and_nothing_is_booked(client, books, case):
    invoice, reason = case(books)

    response = act(client, invoice, 'register_invoice_in_accounting')

    assert f'Invoice {invoice.pk}' in messages_of(response)
    assert reason in messages_of(response)
    assert not Booking._base_manager.exists()


def test_a_total_without_any_amount_cannot_be_shared(books):
    with pytest.raises(BookingNotPossible, match='do not give the totals'):
        document_booking._split(D('1'), {})


def test_a_credit_note_of_an_invoice_that_is_not_booked_is_refused(client, books):
    note = books.credit_note(corrects_invoice=books.invoice())

    response = act(client, note, 'register_credit_note_in_accounting')

    assert 'is not booked' in messages_of(response)
    assert not Booking._base_manager.exists()


def test_the_other_documents_are_booked_when_one_is_refused(client, books):
    good = books.invoice()
    bad = books.invoice([(None, '1', '5')])
    url = reverse('admin:contract_object_management_invoice_changelist')

    response = client.post(url, {'action': 'register_invoice_in_accounting',
                                 '_selected_action': [good.pk, bad.pk]}, follow=True)

    assert f'Invoice {bad.pk}' in messages_of(response)
    assert is_booked(good) and not is_booked(bad)


def test_a_booking_is_written_completely_or_not_at_all(books, admin_user, monkeypatch):
    tax = books.tax('0', None)
    invoice = books.invoice([(books.product(books.category(3000), tax), '1', '10'),
                             (books.product(books.category(3200), tax), '1', '5')])
    create, calls = Booking.objects.create, []

    def fail_second(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise RuntimeError('database gone')
        return create(**kwargs)

    monkeypatch.setattr(Booking.objects, 'create', fail_second)

    with pytest.raises(RuntimeError):
        document_booking.book_invoice(invoice, admin_user)

    assert not Booking._base_manager.exists()


def _pay(client, document, account, amount='10', action='register_payment_in_accounting'):
    return act(client, document, action, post='yes', register='register', payment_amount=amount,
               payment_account=account.pk)


def test_a_payment_is_booked_today_and_does_not_book_the_invoice(client, books):
    invoice = books.invoice()
    assert act(client, invoice, 'register_payment_in_accounting').status_code == 200

    response = _pay(client, invoice, books.bank)

    assert entries() == [(1100, 1020, D('10.00'))], messages_of(response)
    booking = Booking._base_manager.get()
    assert (booking.entry_kind, booking.booking_reference_id) == ('payment', invoice.pk)
    assert booking.booking_date.date() == date.today()
    assert not is_booked(invoice)


def test_a_refund_of_a_booked_credit_note(client, books, admin_user):
    note = books.credit_note()
    refused = _pay(client, note, books.bank, action='register_refund_in_accounting')
    assert 'is not booked' in messages_of(refused)
    assert not Booking._base_manager.exists()
    document_booking.book_credit_note(note, admin_user)

    response = _pay(client, note, books.bank, action='register_refund_in_accounting')

    booking = Booking._base_manager.get(entry_kind='refund')
    assert (booking.from_account, booking.to_account, booking.amount) == (books.bank, books.open_interest, D('10.00'))
    assert booking.credit_note_reference_id == note.pk, messages_of(response)


@pytest.mark.parametrize(('case', 'word'), [
    (_no_open_interest, 'open interest'), (_no_period, 'No accounting period'),
    (_two_periods, 'More than one'), (_other_currency, 'not the booking currency'),
    (_no_settings, 'no booking currency'),
])
def test_a_payment_that_cannot_be_booked_is_reported(client, books, case, word):
    invoice, _reason = case(books)

    response = _pay(client, invoice, books.bank)

    assert word in messages_of(response)
    assert not Booking._base_manager.exists()


@pytest.mark.parametrize(('amount', 'account'), [
    ('10', 'open_interest'), ('0', 'bank'), ('-5', 'bank'), ('1.005', 'bank'), ('ten', 'bank'),
])
def test_a_wrong_payment_is_shown_on_the_form(client, books, amount, account):
    invoice = books.invoice()

    response = _pay(client, invoice, getattr(books, account), amount)

    assert 'errorlist' in response.content.decode()
    assert not Booking._base_manager.exists()


def test_the_module_refuses_a_wrong_amount_and_account(books, admin_user):
    invoice = books.invoice()
    for amount, account in ((D('0'), books.bank), (D('1'), books.open_interest), (D('1'), Books('Other').bank)):
        with pytest.raises(BookingNotPossible):
            document_booking.register_payment(invoice, amount, account, admin_user)
    assert not Booking._base_manager.exists()


def test_a_payment_takes_one_invoice_at_a_time(client, books):
    url = reverse('admin:contract_object_management_invoice_changelist')
    selection = [books.invoice().pk, books.invoice().pk]

    response = client.post(url, {'action': 'register_payment_in_accounting', '_selected_action': selection},
                           follow=True)

    assert 'at a time' in messages_of(response)


@pytest.mark.parametrize(('begin', 'end'), [(0, 30), (-30, 0), (0, 0)])
def test_the_first_and_last_day_belong_to_the_accounting_period(begin, end):
    books = Books(period=False)
    period = books.make_period(begin, end)

    assert AccountingPeriod.covering(books.workspace.pk, date.today()) == period


@pytest.mark.parametrize(('role', 'offered'), [(Role.ACCOUNTING, True), (Role.SALES, False), (Role.ADMIN, True)])
def test_the_booking_actions_are_offered_to_the_accounting_role(books, role, offered):
    client = client_for(role_user(books.workspace, role), books)
    for name, actions in (('invoice', ('register_invoice_in_accounting', 'register_payment_in_accounting')),
                          ('creditnote', ('register_credit_note_in_accounting', 'register_refund_in_accounting'))):
        page = client.get(reverse(f'admin:contract_object_management_{name}_changelist'))
        assert page.status_code == 200, page
        choices = [value for value, _label in page.context['action_form'].fields['action'].choices]
        assert [action in choices for action in actions] == [offered, offered]


def test_contracts_has_no_booking_methods():
    assert not any(hasattr(CommercialDocument, name) for name in dir(Invoice) if 'accounting' in name)
