# -*- coding: utf-8 -*-
"""Booked documents, their bookings and the booking currency no longer change,
whichever way the change comes, also for a superuser."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.db import transaction
from django.urls import reverse

from koalixcrm.accounting import document_booking
from koalixcrm.accounting.models import AccountingSettings, Booking
from koalixcrm.accounting.tests.bookkeeping import Books, client_for, messages_of
from koalixcrm.contracts.models.calculations import Calculations
from koalixcrm.contracts.models.commercial_document import CommercialDocument
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition, Position
from koalixcrm.core.exceptions import RecordLocked
from koalixcrm.core.models.currency import Currency
from koalixcrm.core.models.tax import Tax
from koalixcrm.shared.tests.tenant_objects import api_client

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]


@pytest.fixture
def books():
    return Books()


@pytest.fixture
def client(admin_user, books):
    return client_for(admin_user, books)


@pytest.fixture
def api(admin_user):
    return api_client(admin_user)


@pytest.fixture(params=['invoice', 'credit_note'])
def document(request, books, admin_user):
    document = getattr(books, request.param)()
    getattr(document_booking, f'book_{request.param}')(document, admin_user)
    return type(document)._base_manager.get(pk=document.pk)


def _position(document):
    return CommercialDocumentPosition._base_manager.get(commercial_document=document.pk)


def _rest(books, app, path):
    return f'/koalixcrm_{app}/api/v1/{books.workspace.pk}/{path}/'


def _slug(document):
    return 'invoices' if type(document).__name__ == 'Invoice' else 'credit-notes'


def _admin(document, page='change'):
    name = type(document).__name__.lower()
    return reverse(f'admin:contract_object_management_{name}_{page}', args=[document.pk])


def _move_here(books, document):
    position = _position(books.invoice())
    position.commercial_document = document
    position.save()


def _move_away(books, document):
    position = _position(document)
    position.commercial_document = books.invoice()
    position.save()


def _create(books, document):
    books.tenant.create(CommercialDocumentPosition, commercial_document_id=document.pk, position_number=9,
                        quantity=1, overwrite_product_price=True, position_price_per_unit=1)


def _change(books, document):
    position = _position(document)
    position.description = 'other'
    position.save()


def _change_base(books, document):
    position = Position.objects.get(pk=_position(document).pk)
    position.quantity = 5
    position.save()


@pytest.mark.parametrize('change', [
    _create, _change, _change_base, _move_here, _move_away,
    lambda books, document: _position(document).delete(),
    lambda books, document: CommercialDocumentPosition.objects.filter(commercial_document=document.pk).delete(),
    lambda books, document: Position.objects.filter(pk=_position(document).pk).delete(),
])
def test_positions_of_a_booked_document_stay(books, document, change):
    before = list(CommercialDocumentPosition._base_manager.filter(commercial_document=document.pk).values())

    with pytest.raises(RecordLocked), transaction.atomic():
        change(books, document)

    assert list(CommercialDocumentPosition._base_manager.filter(commercial_document=document.pk).values()) == before


LOCKED = {'discount': Decimal('5'), 'last_calculated_price': Decimal('1'), 'last_calculated_tax': Decimal('1')}


@pytest.mark.parametrize('name', [*LOCKED, 'currency'])
def test_the_amounts_of_a_booked_document_stay(document, name):
    value = LOCKED.get(name) or Currency.objects.create(description='x', short_name='EUR')
    setattr(document, name, value)

    with pytest.raises(RecordLocked):
        document.save()
    with pytest.raises(RecordLocked):
        base = CommercialDocument._base_manager.get(pk=document.pk)
        setattr(base, name, value)
        base.save()


@pytest.mark.parametrize(('name', 'value'), [('issue_date', date(2000, 1, 1)), ('corrects_invoice', 'invoice')])
def test_date_and_corrected_invoice_of_a_booked_credit_note_stay(books, admin_user, name, value):
    note = books.credit_note()
    document_booking.book_credit_note(note, admin_user)
    note.refresh_from_db()
    setattr(note, name, books.invoice() if value == 'invoice' else value)

    with pytest.raises(RecordLocked):
        note.save()


def test_the_other_fields_of_a_booked_document_can_be_changed(document):
    document.status = 'D'
    document.description = 'sent'
    document.save()


def test_a_booked_document_is_not_priced_again(document):
    with pytest.raises(RecordLocked, match='not recalculated'):
        Calculations.calculate_document_price(document, date.today())


def test_rest_answers_409_and_changes_nothing(books, document, api):
    positions = _rest(books, 'contracts', 'commercial-document-positions')
    position = _position(document)
    url = _rest(books, 'contracts', f'{_slug(document)}/{document.pk}')
    new = {'commercial_document': document.pk, 'position_number': 9, 'quantity': '1', 'overwrite_product_price': True,
           'position_price_per_unit': '1'}

    assert api.post(positions, new, format='json').status_code == 409
    assert api.patch(f'{positions}{position.pk}/', {'quantity': '2'}, format='json').status_code == 409
    assert api.delete(f'{positions}{position.pk}/').status_code == 409
    for change in ({'discount': '9'}, {'currency': Currency.objects.create(description='x', short_name='E').pk}):
        assert api.patch(url, change, format='json').status_code == 409, change
    if _slug(document) == 'credit-notes':
        assert api.patch(url, {'issue_date': '2000-01-01'}, format='json').status_code == 409
        assert api.patch(url, {'corrects_invoice': books.invoice().pk}, format='json').status_code == 409
    assert api.patch(url, {'description': 'sent'}, format='json').status_code == 200
    assert api.delete(url).status_code == 409
    assert _position(document).quantity == 1


def test_the_admin_shows_a_booked_document_read_only(books, document, client):
    page = client.get(_admin(document))

    form = page.context['adminform'].form
    assert not {'discount', 'currency'} & set(form.fields)
    if type(document).__name__ == 'CreditNote':
        assert not {'issue_date', 'corrects_invoice'} & set(form.fields)
    assert 'status' in form.fields
    positions = page.context['inline_admin_formsets'][0]
    assert positions.opts.model is CommercialDocumentPosition
    assert not (positions.has_add_permission or positions.has_change_permission or positions.has_delete_permission)
    assert 'name="_saveasnew"' not in page.content.decode()


def _form_data(page):
    """What the browser would post for an unchanged change page."""
    forms = [page.context['adminform'].form]
    for inline in page.context['inline_admin_formsets']:
        forms.append(inline.formset.management_form)
        forms.extend(inline.formset.initial_forms)
    data = {}
    for form in forms:
        for field in form:
            value = field.value()
            if value is None or value is False:
                continue
            data[field.html_name] = 'on' if value is True else value
    return data


def test_saving_a_booked_document_in_the_admin_keeps_its_amounts(document, client):
    data = _form_data(client.get(_admin(document)))
    data.update(description='sent', discount='50')

    response = client.post(_admin(document), data, follow=True)
    assert response.redirect_chain, response.context['errors']

    assert 'not recalculated' in messages_of(response)
    stored = type(document)._base_manager.get(pk=document.pk)
    assert (stored.description, stored.discount, stored.last_calculated_price) == ('sent', None, Decimal('100.00'))


def test_an_unbooked_document_stays_editable(books, client):
    invoice = books.invoice()

    page = client.get(_admin(invoice))

    assert {'discount', 'currency'} <= set(page.context['adminform'].form.fields)
    assert page.context['inline_admin_formsets'][0].has_add_permission


@pytest.mark.parametrize('change', [
    lambda booking: booking.save(),
    lambda booking: booking.delete(),
    lambda booking: Booking.objects.filter(pk=booking.pk).delete(),
])
def test_bookings_of_documents_stay(document, change):
    booking = Booking._base_manager.first()
    booking.amount = 1

    with pytest.raises(RecordLocked), transaction.atomic():
        change(booking)

    assert Booking._base_manager.get(pk=booking.pk).amount == Decimal('100.00')


def test_bookings_of_documents_stay_over_rest_and_admin(books, document, client, api):
    booking = Booking._base_manager.get()
    url = _rest(books, 'accounting', f'bookings/{booking.pk}')
    assert api.patch(url, {'amount': '1'}, format='json').status_code == 409
    assert api.delete(url).status_code == 409

    change = reverse('admin:accounting_booking_change', args=[booking.pk])
    page = client.get(change)
    assert page.status_code == 200 and not page.context['has_change_permission']
    assert not page.context['has_delete_permission']
    assert client.post(change, {'amount': '1'}).status_code == 403
    assert client.post(reverse('admin:accounting_booking_delete', args=[booking.pk]), {'post': 'yes'}
                       ).status_code == 403
    listing = client.post(reverse('admin:accounting_booking_changelist'),
                          {'action': 'delete_selected', '_selected_action': [booking.pk], 'post': 'yes'})
    assert listing.status_code in (200, 403)
    assert Booking._base_manager.get(pk=booking.pk).amount == Decimal('100.00')


def _manual(books, admin_user):
    return books.tenant.create(
        Booking, from_account=books.bank, to_account=books.open_interest, amount=1,
        booking_date='2026-01-01T00:00Z', accounting_period=books.period, staff=admin_user,
        last_modified_by=admin_user)


def test_a_booking_without_a_document_stays_editable(books, admin_user, api):
    booking = _manual(books, admin_user)
    url = _rest(books, 'accounting', f'bookings/{booking.pk}')

    assert api.patch(url, {'amount': '2'}, format='json').status_code == 200
    assert api.patch(url, {'amount': '0'}, format='json').status_code == 400
    assert api.delete(url).status_code == 204


@pytest.mark.parametrize('page', ['add', 'change'])
def test_nobody_types_a_document_reference(books, admin_user, client, api, page):
    invoice = books.invoice()
    booking = _manual(books, admin_user) if page == 'change' else None
    url = reverse(f'admin:accounting_booking_{page}', args=[booking.pk] if booking else [])
    form = client.get(url).context['adminform'].form
    assert not {'booking_reference', 'credit_note_reference', 'entry_kind'} & set(form.fields)
    data = {'from_account': books.bank.pk, 'to_account': books.open_interest.pk, 'amount': '3',
            'booking_date_0': '2026-01-01', 'booking_date_1': '00:00', 'staff': admin_user.pk,
            'accounting_period': books.period.pk, 'booking_reference': invoice.pk, 'entry_kind': 'document'}

    assert client.post(url, data).status_code == 302

    assert not Booking._base_manager.exclude(booking_reference=None, entry_kind='').exists()
    rest = _rest(books, 'accounting', f'bookings/{Booking._base_manager.first().pk}')
    api.patch(rest, {'booking_reference': invoice.pk, 'entry_kind': 'document'}, format='json')
    assert not Booking._base_manager.exclude(booking_reference=None, entry_kind='').exists()


def test_a_copy_of_a_booking_has_no_reference(books, document, client, admin_user):
    booking = Booking._base_manager.get()
    data = {'from_account': booking.from_account_id, 'to_account': booking.to_account_id, 'amount': '3',
            'booking_date_0': '2026-01-01', 'booking_date_1': '00:00', 'staff': admin_user.pk,
            'accounting_period': books.period.pk, '_saveasnew': '1'}

    response = client.post(reverse('admin:accounting_booking_change', args=[booking.pk]), data)

    assert response.status_code == 302
    copy = Booking._base_manager.latest('pk')
    assert copy.pk != booking.pk
    assert (copy.booking_reference_id, copy.credit_note_reference_id, copy.entry_kind) == (None, None, '')


def test_the_bookings_of_a_period_are_only_shown(books, document, client):
    url = reverse('admin:accounting_accountingperiod_change', args=[books.period.pk])

    page = client.get(url)

    inline = page.context['inline_admin_formsets'][0]
    assert not (inline.has_add_permission or inline.has_change_permission or inline.has_delete_permission)
    assert len(inline.formset.forms) == 1
    data = _form_data(page)
    data['title'] = 'renamed'
    assert client.post(url, data).status_code == 302
    data['_saveasnew'] = '1'
    assert client.post(url, data).status_code == 302
    assert Booking._base_manager.count() == 1


def _other_currency():
    return Currency.objects.create(description='other', short_name='EUR')


def test_the_booking_currency_can_be_changed_until_something_is_booked(books):
    books.settings.booking_currency = _other_currency()
    books.settings.save()
    books.settings.delete()


@pytest.mark.parametrize('kind', ['document', 'payment', 'refund'])
def test_the_booking_currency_is_fixed_by_the_first_booking(books, admin_user, client, kind):
    if kind == 'document':
        document_booking.book_invoice(books.invoice(), admin_user)
    elif kind == 'payment':
        document_booking.register_payment(books.invoice(), Decimal(1), books.bank, admin_user)
    else:
        note = books.credit_note()
        document_booking.book_credit_note(note, admin_user)
        document_booking.register_refund(note, Decimal(1), books.bank, admin_user)
    other = _other_currency()
    row = AccountingSettings._base_manager.get(pk=books.settings.pk)
    row.booking_currency = other

    with pytest.raises(RecordLocked):
        row.save()
    with pytest.raises(RecordLocked):
        row.delete()
    with pytest.raises(RecordLocked), transaction.atomic():
        AccountingSettings.objects.filter(pk=row.pk).delete()

    change = reverse('admin:accounting_accountingsettings_change', args=[row.pk])
    page = client.get(change)
    assert 'booking_currency' not in page.context['adminform'].form.fields
    assert not page.context['has_delete_permission']
    client.post(change, {'booking_currency': other.pk})
    client.post(reverse('admin:accounting_accountingsettings_changelist'),
                {'action': 'delete_selected', '_selected_action': [row.pk], 'post': 'yes'})
    assert AccountingSettings._base_manager.get(pk=row.pk).booking_currency == books.currency


def test_manual_bookings_do_not_fix_the_currency_and_the_first_setting_is_possible(admin_user):
    books = Books(settings=False)
    _manual(books, admin_user)

    row = books.tenant.create(AccountingSettings, booking_currency=books.currency)
    row.booking_currency = _other_currency()
    row.save()


@pytest.fixture
def tax(books):
    return books.tax('8.10', 2200)


def _book_with(books, tax, user):
    invoice = books.invoice([(books.product(books.category(3100), tax), '1', '100')])
    document_booking.book_invoice(invoice, user)


@pytest.mark.parametrize('change', [{'tax_rate': '8.20'}, {'name': 'other'}])
def test_a_tax_rate_changes_until_it_is_booked(books, admin_user, api, tax, change):
    books.invoice([(books.product(books.category(3100), tax), '1', '100')])
    url = _rest(books, 'core', f'taxes/{tax.pk}')
    assert api.patch(url, {'tax_rate': '8.00', 'name': 'first'}, format='json').status_code == 200
    _book_with(books, tax, admin_user)

    refused = api.patch(url, change, format='json')
    same = api.patch(url, {'tax_rate': '8.0', 'name': 'first'}, format='json')
    deleted = api.delete(url)

    assert (refused.status_code, same.status_code, deleted.status_code) == (409, 200, 409), refused.content
    stored = Tax._base_manager.get(pk=tax.pk)
    assert (stored.tax_rate, stored.name) == (Decimal('8.00'), 'first')
    for name, value in change.items():
        setattr(stored, name, value)
    with pytest.raises(RecordLocked):
        stored.save()


def test_the_admin_shows_a_booked_tax_rate_for_reading(books, admin_user, client, tax):
    page = reverse('admin:core_tax_change', args=[tax.pk])
    assert set(client.get(page).context['adminform'].form.fields) >= {'tax_rate', 'name'}
    _book_with(books, tax, admin_user)

    assert not {'tax_rate', 'name'} & set(client.get(page).context['adminform'].form.fields)
    client.post(reverse('admin:core_tax_delete', args=[tax.pk]), {'post': 'yes'})
    assert Tax._base_manager.filter(pk=tax.pk).exists()


def test_another_tax_rate_of_the_workspace_stays_open(books, admin_user, tax):
    other = books.tax('2.60', 2210)
    _book_with(books, tax, admin_user)

    other.tax_rate = Decimal('2.70')
    other.save()

    assert Tax._base_manager.get(pk=other.pk).tax_rate == Decimal('2.70')
