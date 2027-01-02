# -*- coding: utf-8 -*-
"""What a movement does to the stock: direction, base unit, cost, document
reference, serial units and reversals."""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from koalixcrm.contacts.tests.factories.contact_factory import StandardContactFactory
from koalixcrm.core.tests.factories.currency_factory import StandardCurrencyFactory
from koalixcrm.core.tests.factories.unit_factory import SmallUnitFactory
from koalixcrm.products.models.choices import TrackingMode
from koalixcrm.products.models.unit_of_measure_conversion import UnitOfMeasureConversion
from koalixcrm.products.tests.factories.product_variant_factory import StandardProductVariantFactory
from koalixcrm.shared.tests.admin_forms import form_errors
from koalixcrm.shared.tests.tenant_objects import (
    admin_client,
    api_client,
    make_member,
    make_workspace,
    route_for,
)
from koalixcrm.stock.models.choices import BusinessStep, EventType, OwnerType
from koalixcrm.stock.models.on_hand_record import OnHandRecord
from koalixcrm.stock.models.stock_balance import StockBalance
from koalixcrm.stock.models.stock_movement import StockMovement
from koalixcrm.stock.services.movement_posting import post_inventory_count, post_movement, rebuild_from_log
from koalixcrm.stock.tests.factories.location_factory import StandardLocationFactory
from koalixcrm.stock.tests.factories.serial_unit_factory import StandardSerialUnitFactory

pytestmark = [pytest.mark.django_db, pytest.mark.back_end_tests, pytest.mark.usefixtures('all_role_rights')]


class Ledger:
    """One variant counted in kilograms and two locations."""

    def __init__(self, **variant):
        self.variant = StandardProductVariantFactory(**variant)
        self.workspace = self.variant.workspace
        self.product = self.variant.product
        self.here = StandardLocationFactory(workspace=self.workspace)
        self.there = StandardLocationFactory(workspace=self.workspace)

    def post(self, step, source=None, destination=None, qty='1', **fields):
        fields.setdefault('variant', self.variant)
        return post_movement(
            workspace=self.workspace, event_type=EventType.OBJECT_EVENT, business_step=step,
            occurred_at=timezone.now(), source_location=source, destination_location=destination,
            qty=None if qty is None else Decimal(qty), **fields)

    def receive(self, qty='10', **fields):
        return self.post(BusinessStep.RECEIVING, destination=self.here, qty=qty, **fields)

    def reverse(self, movement, **fields):
        return post_movement(workspace=self.workspace, occurred_at=timezone.now(), compensates=movement, **fields)

    def stock(self):
        """Every stock row and balance that holds something."""
        on_hand = sorted(
            (row.location_id, row.batch_id or 0, row.serial_unit_id or 0, row.owner_type,
             row.owner_party_id or 0, row.qty_on_hand)
            for row in OnHandRecord._base_manager.filter(variant=self.variant) if row.qty_on_hand)
        balances = sorted(
            (row.location_id, row.qty_on_hand, row.qty_quarantine)
            for row in StockBalance._base_manager.filter(variant=self.variant)
            if row.qty_on_hand or row.qty_quarantine)
        return on_hand, balances

    def on_hand(self, location):
        return sum(row.qty_on_hand for row in OnHandRecord._base_manager.filter(
            variant=self.variant, location=location))

    def consistent(self):
        return rebuild_from_log(workspace=self.workspace)['consistent']

    def convert(self, unit, factor, reverse_direction=False):
        from_unit, to_unit = (self.product.base_uom, unit) if reverse_direction else (unit, self.product.base_uom)
        return UnitOfMeasureConversion.objects.create(
            workspace=self.workspace, product=self.product, from_unit=from_unit, to_unit=to_unit,
            factor=Decimal(factor))


@pytest.fixture
def ledger(db):
    return Ledger()


def _refused_on(field, call):
    with pytest.raises(ValidationError) as refusal:
        call()
    assert field in refusal.value.message_dict, refusal.value.message_dict


def _url(ledger):
    return route_for('StockMovement', detail=False).url(ledger.workspace)


def _payload(ledger, **values):
    payload = {
        'event_type': EventType.OBJECT_EVENT, 'business_step': BusinessStep.RECEIVING,
        'occurred_at': timezone.now().isoformat(), 'variant': ledger.variant.pk,
        'destination_location': ledger.here.pk, 'qty': '1'}
    payload.update(values)
    return {name: value for name, value in payload.items() if value is not None}


def _client(ledger):
    return api_client(make_member(ledger.workspace))


# --- quantity and direction ---------------------------------------------------------------------------------------

@pytest.mark.parametrize('qty', ['0', '-1'])
def test_quantity_is_greater_than_zero(ledger, qty):
    ledger.receive()
    _refused_on('qty', lambda: ledger.post(BusinessStep.ADJUSTMENT, destination=ledger.here, qty=qty))
    assert ledger.on_hand(ledger.here) == 10


def test_quantity_movement_needs_a_location(ledger):
    _refused_on('source_location', lambda: ledger.post(BusinessStep.RECEIVING))


def test_the_locations_give_the_direction_of_an_adjustment(ledger):
    ledger.receive()
    ledger.post(BusinessStep.ADJUSTMENT, source=ledger.here, qty='3')
    ledger.post(BusinessStep.ADJUSTMENT, destination=ledger.there, qty='2')

    assert (ledger.on_hand(ledger.here), ledger.on_hand(ledger.there)) == (7, 2)
    assert ledger.consistent()


def test_a_disposal_of_absent_stock_leaves_no_row(ledger):
    _refused_on('qty', lambda: ledger.post(BusinessStep.SHIPPING, source=ledger.here))
    assert not OnHandRecord._base_manager.filter(variant=ledger.variant).exists()


def test_two_postings_add_up_in_one_row(ledger):
    ledger.receive('2')
    ledger.receive('3')

    row = OnHandRecord._base_manager.get(variant=ledger.variant)
    assert row.qty_on_hand == 5
    assert row.uom_id == ledger.product.base_uom_id


def test_one_row_per_key_although_batch_and_owner_are_empty(ledger):
    ledger.receive()
    row = OnHandRecord._base_manager.get(variant=ledger.variant)

    with pytest.raises(IntegrityError), transaction.atomic():
        OnHandRecord._base_manager.bulk_create([OnHandRecord(
            workspace=ledger.workspace, variant=ledger.variant, location=ledger.here, qty_on_hand=1,
            uom=row.uom)])


# --- base unit ----------------------------------------------------------------------------------------------------

def test_the_quantity_is_kept_in_the_base_unit(ledger):
    gram = SmallUnitFactory()
    conversion = ledger.convert(gram, '0.001')

    movement = ledger.receive('1500', uom=gram)
    conversion.factor = Decimal('5')
    conversion.save()

    movement.refresh_from_db()
    assert (movement.qty, movement.uom, movement.qty_base) == (Decimal('1500'), gram, Decimal('1.5'))
    assert ledger.on_hand(ledger.here) == Decimal('1.5')
    assert ledger.consistent()


def test_a_conversion_stored_the_other_way_round_divides_and_rounds_once(ledger):
    box = SmallUnitFactory()
    ledger.convert(box, '3', reverse_direction=True)  # 3 box make 1 kg

    assert ledger.receive('2', uom=box).qty_base == Decimal('0.6667')


def test_a_missing_unit_is_the_base_unit(ledger):
    movement = ledger.receive('2')

    assert movement.uom == ledger.product.base_uom
    assert movement.qty_base == 2


def test_without_a_conversion_nothing_is_booked(ledger):
    _refused_on('uom', lambda: ledger.receive(uom=SmallUnitFactory()))
    assert not StockMovement._base_manager.filter(variant=ledger.variant).exists()


def test_a_quantity_of_zero_in_the_base_unit_is_refused(ledger):
    gram = SmallUnitFactory()
    ledger.convert(gram, '0.001')

    _refused_on('qty', lambda: ledger.receive('0.04', uom=gram))


def test_rest_refuses_a_missing_conversion_on_uom(ledger):
    response = _client(ledger).post(_url(ledger), _payload(ledger, uom=SmallUnitFactory().pk), format='json')

    assert response.status_code == 400, response.content
    assert 'uom' in response.json()


def test_rest_answers_the_base_quantity(ledger):
    gram = SmallUnitFactory()
    ledger.convert(gram, '0.001')

    response = _client(ledger).post(_url(ledger), _payload(ledger, uom=gram.pk, qty='500'), format='json')

    assert response.status_code == 201, response.content
    assert Decimal(response.json()['qty_base']) == Decimal('0.5')


def test_an_inventory_count_is_converted_before_it_is_compared(ledger):
    gram = SmallUnitFactory()
    ledger.convert(gram, '0.001')
    ledger.receive('2')

    _event, adjustment = post_inventory_count(
        workspace=ledger.workspace, variant=ledger.variant, location=ledger.here, counted_qty=Decimal('1500'),
        uom=gram, occurred_at=timezone.now())

    assert (adjustment.qty, adjustment.source_location, adjustment.destination_location) == (
        Decimal('0.5'), ledger.here, None)
    assert ledger.on_hand(ledger.here) == Decimal('1.5')


# --- cost and document --------------------------------------------------------------------------------------------

def test_a_cost_has_amount_and_currency(ledger):
    currency = StandardCurrencyFactory()

    _refused_on('cost_currency', lambda: ledger.receive(unit_cost=Decimal('2')))
    _refused_on('unit_cost', lambda: ledger.receive(cost_currency=currency))
    _refused_on('unit_cost', lambda: ledger.receive(unit_cost=Decimal('-1'), cost_currency=currency))
    movement = ledger.receive(unit_cost=Decimal('2.5'), cost_currency=currency)
    movement.refresh_from_db()
    assert (movement.unit_cost, movement.cost_currency) == (Decimal('2.5'), currency)


def test_rest_keeps_the_document_reference(ledger):
    client = _client(ledger)
    document_type = ContentType.objects.get_for_model(type(ledger.here)).pk

    response = client.post(
        _url(ledger), _payload(ledger, document_type=document_type, document_id=ledger.there.pk), format='json')
    assert response.status_code == 201, response.content
    assert (response.json()['document_type'], response.json()['document_id']) == (document_type, ledger.there.pk)

    for values, field in (({'document_type': document_type}, 'document_id'),
                          ({'document_id': ledger.there.pk}, 'document_type'),
                          ({'document_type': document_type, 'document_id': 987654}, 'document_id')):
        response = client.post(_url(ledger), _payload(ledger, **values), format='json')
        assert response.status_code == 400, f'{values}: {response.content}'
        assert field in response.json()


def test_a_document_of_another_workspace_is_refused(ledger):
    foreign = StandardLocationFactory(workspace=make_workspace('Elsewhere'))

    _refused_on('document_id', lambda: ledger.receive(
        document_type=ContentType.objects.get_for_model(type(foreign)), document_id=foreign.pk))


# --- serial units -------------------------------------------------------------------------------------------------

@pytest.fixture
def serial(db):
    ledger = Ledger(tracking_mode=TrackingMode.SERIAL)
    ledger.unit = StandardSerialUnitFactory(workspace=ledger.workspace, variant=ledger.variant)
    return ledger


def test_a_serial_movement_moves_one_base_unit(serial):
    _refused_on('qty', lambda: serial.receive('2', serial_unit=serial.unit))


def test_a_serial_unit_is_in_one_place(serial):
    serial.receive('1', serial_unit=serial.unit)

    _refused_on('serial_unit', lambda: serial.post(
        BusinessStep.RECEIVING, destination=serial.there, serial_unit=serial.unit))
    _refused_on('serial_unit', lambda: serial.receive('1', serial_unit=serial.unit))
    assert serial.on_hand(serial.here) == 1
    assert serial.on_hand(serial.there) == 0


def test_a_serial_unit_moves_and_can_come_back(serial):
    serial.receive('1', serial_unit=serial.unit)
    serial.post(BusinessStep.SHIPPING, source=serial.here, destination=serial.there, serial_unit=serial.unit)
    serial.post(BusinessStep.SHIPPING, source=serial.there, serial_unit=serial.unit)

    assert not OnHandRecord._base_manager.filter(serial_unit=serial.unit).exists()
    serial.receive('1', serial_unit=serial.unit)
    assert serial.on_hand(serial.here) == 1
    assert serial.consistent()


def test_rest_answers_400_for_a_serial_unit_in_two_places(serial):
    serial.receive('1', serial_unit=serial.unit)
    payload = _payload(serial, serial_unit=serial.unit.pk, destination_location=serial.there.pk)

    response = _client(serial).post(_url(serial), payload, format='json')

    assert response.status_code == 400, response.content
    assert 'serial_unit' in response.json()


# --- reversal -----------------------------------------------------------------------------------------------------

def _assert_reversal_restores(ledger, movement, before):
    reversal = ledger.reverse(movement)

    assert ledger.stock() == before
    assert ledger.consistent()
    assert reversal.business_step == BusinessStep.ADJUSTMENT
    assert (reversal.source_location_id, reversal.destination_location_id) == (
        movement.destination_location_id, movement.source_location_id)
    return reversal


def test_reversing_a_transfer(ledger):
    ledger.receive()
    before = ledger.stock()
    transfer = ledger.post(BusinessStep.SHIPPING, source=ledger.here, destination=ledger.there, qty='4')
    assert ledger.consistent()

    _assert_reversal_restores(ledger, transfer, before)


def test_reversing_a_rental_out_and_a_rental_return(ledger):
    renter = StandardContactFactory(workspace=ledger.workspace)
    ledger.receive()
    owned = ledger.stock()
    out = ledger.post(BusinessStep.RENTAL_OUT, source=ledger.here, destination=ledger.there, qty='2',
                      owner_type=OwnerType.RENTAL, owner_party=renter)
    rented = ledger.stock()
    assert ledger.consistent()
    assert StockBalance._base_manager.get(variant=ledger.variant, location=ledger.here).qty_on_hand == 8

    back = ledger.post(BusinessStep.RENTAL_RETURN, source=ledger.there, destination=ledger.here, qty='2',
                       owner_type=OwnerType.RENTAL, owner_party=renter)
    assert ledger.stock() == owned
    assert ledger.consistent()

    _assert_reversal_restores(ledger, back, rented)
    _assert_reversal_restores(ledger, out, owned)


def test_reversing_an_accepting_restores_the_quarantine(ledger):
    ledger.receive()
    StockBalance._base_manager.filter(variant=ledger.variant).update(qty_quarantine=6)
    before = ledger.stock()
    accepted = ledger.post(BusinessStep.ACCEPTING, source=ledger.here, destination=ledger.here, qty='4')
    balance = StockBalance._base_manager.get(variant=ledger.variant)
    assert (balance.qty_on_hand, balance.qty_quarantine) == (10, 2)

    ledger.reverse(accepted)

    assert ledger.stock() == before
    assert ledger.consistent()
    assert rebuild_from_log(workspace=ledger.workspace)['quarantine_changes'] == {}


def test_a_reversal_takes_over_unit_cost_and_base_quantity(ledger):
    gram = SmallUnitFactory()
    conversion = ledger.convert(gram, '0.001')
    currency = StandardCurrencyFactory()
    movement = ledger.receive('500', uom=gram, unit_cost=Decimal('3'), cost_currency=currency)
    conversion.delete()

    reversal = ledger.reverse(movement)

    assert (reversal.qty, reversal.uom, reversal.qty_base, reversal.unit_cost, reversal.cost_currency) == (
        movement.qty, gram, Decimal('0.5'), Decimal('3'), currency)
    assert ledger.stock() == ([], [])


def test_a_different_value_is_refused_on_its_field(ledger):
    movement = ledger.receive()

    _refused_on('qty', lambda: ledger.reverse(movement, qty=Decimal('1')))
    _refused_on('destination_location', lambda: ledger.reverse(movement, destination_location=ledger.there))
    assert ledger.on_hand(ledger.here) == 10


def test_a_movement_is_reversed_once(ledger):
    movement = ledger.receive()
    ledger.receive()
    ledger.reverse(movement)

    _refused_on('compensates', lambda: ledger.reverse(movement))
    assert ledger.on_hand(ledger.here) == 10


def test_a_reversal_cannot_make_the_stock_negative(ledger):
    movement = ledger.receive()
    ledger.post(BusinessStep.SHIPPING, source=ledger.here, qty='5')

    _refused_on('compensates', lambda: ledger.reverse(movement))
    assert ledger.on_hand(ledger.here) == 5


def test_rest_reverses_a_movement(ledger):
    movement = ledger.receive()
    client = _client(ledger)
    payload = {'compensates': movement.pk, 'occurred_at': timezone.now().isoformat()}

    refused = client.post(_url(ledger), dict(payload, qty='1'), format='json')
    response = client.post(_url(ledger), payload, format='json')
    again = client.post(_url(ledger), payload, format='json')

    assert refused.status_code == 400 and 'qty' in refused.json(), refused.content
    assert response.status_code == 201, response.content
    assert response.json()['compensates'] == movement.pk
    assert again.status_code == 400 and 'compensates' in again.json(), again.content
    assert ledger.stock() == ([], [])


def test_the_same_idempotency_key_books_once(ledger):
    key = uuid.uuid4()

    first = ledger.receive(idempotency_key=key)
    second = ledger.receive(idempotency_key=key)

    assert first.pk == second.pk
    assert ledger.on_hand(ledger.here) == 10


# --- Django admin -------------------------------------------------------------------------------------------------

def _admin(ledger, root):
    client = admin_client(root)
    session = client.session
    session['active_workspace_id'] = ledger.workspace.pk
    session.save()
    return client


def _admin_add(client, **values):
    now = timezone.now()
    data = {'occurred_at_0': now.date().isoformat(), 'occurred_at_1': now.time().strftime('%H:%M:%S'),
            'idempotency_key': str(uuid.uuid4()), **values}
    return client.post(reverse('admin:stock_stockmovement_add'), data)


def test_admin_posts_in_the_base_unit_and_shows_a_missing_conversion(ledger, django_user_model):
    client = _admin(ledger, django_user_model.objects.create_superuser('root'))
    values = {'event_type': EventType.OBJECT_EVENT, 'business_step': BusinessStep.RECEIVING,
              'variant': ledger.variant.pk, 'destination_location': ledger.here.pk, 'qty': '2'}

    refused = _admin_add(client, uom=SmallUnitFactory().pk, **values)
    assert refused.status_code == 200
    assert 'uom' in refused.context['adminform'].form.errors

    document_type = ContentType.objects.get_for_model(type(ledger.there)).pk
    response = _admin_add(client, document_type=document_type, document_id=ledger.there.pk, **values)
    assert response.status_code == 302, form_errors(response)
    assert ledger.on_hand(ledger.here) == 2
    movement = StockMovement._base_manager.get(variant=ledger.variant)
    assert (movement.document_type_id, movement.document_id) == (document_type, ledger.there.pk)


def test_admin_reverses_a_movement_once(ledger, django_user_model):
    client = _admin(ledger, django_user_model.objects.create_superuser('root'))
    movement = ledger.receive()

    response = _admin_add(client, compensates=movement.pk)
    assert response.status_code == 302, form_errors(response)
    assert ledger.stock() == ([], [])

    again = _admin_add(client, compensates=movement.pk)
    assert again.status_code == 200
    assert 'compensates' in again.context['adminform'].form.errors
