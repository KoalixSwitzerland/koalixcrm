# -*- coding: utf-8 -*-
"""The base unit of a product and the tracking mode of a variant are fixed
once stock depends on them."""
from __future__ import annotations

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from koalixcrm.core.tests.factories.unit_factory import SmallUnitFactory
from koalixcrm.products.models.choices import TrackingMode
from koalixcrm.products.tests.factories.product_variant_factory import StandardProductVariantFactory
from koalixcrm.shared.tests.admin_forms import page_data
from koalixcrm.shared.tests.tenant_objects import admin_client, api_client, make_member, route_for, stored
from koalixcrm.stock.models.choices import BusinessStep, EventType
from koalixcrm.stock.services.movement_posting import post_movement
from koalixcrm.stock.tests.factories.location_factory import StandardLocationFactory
from koalixcrm.stock.tests.factories.on_hand_record_factory import StandardOnHandRecordFactory

pytestmark = [pytest.mark.django_db, pytest.mark.back_end_tests, pytest.mark.usefixtures('all_role_rights')]


@pytest.fixture
def variant(db):
    return StandardProductVariantFactory()


def _move(variant):
    post_movement(
        workspace=variant.workspace, event_type=EventType.OBJECT_EVENT, business_step=BusinessStep.RECEIVING,
        occurred_at=timezone.now(), variant=variant,
        destination_location=StandardLocationFactory(workspace=variant.workspace), qty=Decimal('1'))


def _record(variant):
    StandardOnHandRecordFactory(
        workspace=variant.workspace, variant=variant,
        location=StandardLocationFactory(workspace=variant.workspace), uom=variant.product.base_uom)


def _rest_change(obj, **values):
    client = api_client(make_member(obj.workspace))
    url = route_for(type(obj).__name__).url(obj.workspace, obj.pk)
    return client.patch(url, values, format='json')


def test_the_base_unit_is_fixed_once_a_variant_has_a_movement(variant):
    product, other = variant.product, SmallUnitFactory()
    sibling = StandardProductVariantFactory(workspace=variant.workspace, product=product)
    _move(sibling)

    response = _rest_change(product, base_uom={'id': other.pk})

    assert response.status_code == 400, response.content
    assert 'movement' in str(response.json()['base_uom'])
    product = stored(product)
    product.base_uom = other
    with pytest.raises(ValidationError) as refusal:
        product.full_clean()
    assert 'base_uom' in refusal.value.message_dict


def test_the_base_unit_can_change_without_movements(variant):
    other = SmallUnitFactory()

    response = _rest_change(variant.product, base_uom={'id': other.pk})

    assert response.status_code == 200, response.content
    assert stored(variant.product).base_uom_id == other.pk


@pytest.mark.parametrize('stock', [_move, _record])
def test_the_tracking_mode_is_fixed_while_there_is_stock_or_history(variant, stock):
    stock(variant)

    response = _rest_change(variant, tracking_mode=TrackingMode.BATCH)

    assert response.status_code == 400, response.content
    assert 'tracking_mode' in response.json()
    assert stored(variant).tracking_mode == TrackingMode.NONE


def test_the_tracking_mode_can_change_without_stock(variant):
    response = _rest_change(variant, tracking_mode=TrackingMode.BATCH)

    assert response.status_code == 200, response.content
    assert stored(variant).tracking_mode == TrackingMode.BATCH


@pytest.mark.parametrize('model, field', [('product', 'base_uom'), ('productvariant', 'tracking_mode')])
def test_the_admin_shows_the_lock_at_the_field(variant, django_user_model, model, field):
    _move(variant)
    obj = variant.product if model == 'product' else variant
    value = SmallUnitFactory().pk if field == 'base_uom' else TrackingMode.BATCH
    client = admin_client(django_user_model.objects.create_superuser('root'))
    session = client.session
    session['active_workspace_id'] = variant.workspace.pk
    session.save()
    url = reverse(f'admin:products_{model}_change', args=[obj.pk])
    data = page_data(client, url)
    data[field] = value

    response = client.post(url, data)

    assert response.status_code == 200
    assert field in response.context['adminform'].form.errors
    assert getattr(stored(obj), 'base_uom_id' if field == 'base_uom' else field) != value

def _first_statement(queries):
    """The first statement after the start of the transaction."""
    statements = [query['sql'] for query in queries]
    start = next(index for index, sql in enumerate(statements) if sql.startswith('SAVEPOINT'))
    return statements[start + 1]


def test_the_product_is_locked_before_it_is_read(variant):
    with CaptureQueriesContext(connection) as queries:
        response = _rest_change(variant.product, title='New')

    assert response.status_code == 200, response.content
    assert _first_statement(queries).startswith('UPDATE "products_product"')


def test_the_admin_locks_the_variant_before_it_reads_for_a_movement(variant, django_user_model):
    client = admin_client(django_user_model.objects.create_superuser('root'))
    now = timezone.now()

    with CaptureQueriesContext(connection) as queries:
        client.post(reverse('admin:stock_stockmovement_add'), {
            'occurred_at_0': now.date().isoformat(), 'occurred_at_1': now.time().strftime('%H:%M:%S'),
            'variant': variant.pk})

    assert _first_statement(queries).startswith('UPDATE "products_productvariant"')
