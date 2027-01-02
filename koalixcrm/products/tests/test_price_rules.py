# -*- coding: utf-8 -*-
"""Which price applies to a variant, and which prices are refused."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from koalixcrm.core.tests.factories.currency_factory import StandardCurrencyFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.products.models.price_list import PriceList
from koalixcrm.products.models.product_price import ProductPrice
from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.services.price_resolution import NoPriceFound, resolve_price
from koalixcrm.shared.tests.admin_forms import form_errors, inline_prefix, page_data
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, api_client, make_workspace

pytestmark = [pytest.mark.back_end_tests, pytest.mark.django_db]

TODAY = date(2024, 5, 1)


class Shop:
    def __init__(self):
        self.tenant = Tenant(make_workspace('Prices'), 'p')
        self.workspace = self.tenant.workspace
        product = self.tenant['Product']
        self.variant, self.other = (
            ProductVariant._base_manager.create(workspace=self.workspace, product=product, sku=sku)
            for sku in ('A', 'B'))
        self.unit, self.currency = StandardUnitFactory(), StandardCurrencyFactory()
        self.party = self.tenant['Party']

    def price(self, amount, variant=None, **values):
        return self.tenant.create(ProductPrice, variant=variant or self.variant, price=Decimal(amount),
                                  unit=self.unit, currency=self.currency, **values)

    def segment(self, name, member=True):
        from koalixcrm.contacts.models.party_group import PartyGroup
        from koalixcrm.contacts.models.party_group_membership import PartyGroupMembership

        group = self.tenant.create(PartyGroup, name=name)
        if member:
            self.tenant.create(PartyGroupMembership, party=self.party, party_group=group)
        return group

    def price_list(self, name, group=None, channel=None):
        return self.tenant.create(PriceList, name=name, party_group=group, channel=channel)

    def resolve(self, on=TODAY, party=True):
        return resolve_price(self.variant, on, self.unit, self.party if party else None, self.currency)


@pytest.fixture
def shop():
    return Shop()


def test_only_prices_of_the_variant_count(shop):
    shop.price('1', variant=shop.other)
    with pytest.raises(NoPriceFound):
        shop.resolve()
    shop.price('9')

    assert shop.resolve() == Decimal('9')


def test_a_price_is_valid_on_its_first_and_last_day(shop):
    shop.price('9', valid_from=date(2024, 5, 1), valid_until=date(2024, 5, 2))

    assert shop.resolve(date(2024, 5, 1)) == shop.resolve(date(2024, 5, 2)) == Decimal('9')
    for day in (date(2024, 4, 30), date(2024, 5, 3)):
        with pytest.raises(NoPriceFound):
            shop.resolve(day)


def test_the_list_of_a_segment_of_the_customer_goes_before_the_standard_price(shop):
    shop.price('5')
    shop.price('8', price_list=shop.price_list('gold', shop.segment('gold')))

    assert shop.resolve() == Decimal('8')
    assert shop.resolve(party=False) == Decimal('5')


def test_all_applicable_lists_form_one_level(shop):
    shop.price('5')
    shop.price('8', price_list=shop.price_list('gold', shop.segment('gold')))
    shop.price('7', price_list=shop.price_list('club', shop.segment('club')))

    assert shop.resolve() == Decimal('7')


@pytest.mark.parametrize('kind', ['channel', 'no segment', 'not a member'])
def test_other_lists_do_not_apply_by_themselves(shop, kind):
    shop.price('5')
    price_list = {
        'channel': lambda: shop.price_list('web', shop.segment('gold'), channel='webshop'),
        'no segment': lambda: shop.price_list('open'),
        'not a member': lambda: shop.price_list('vip', shop.segment('vip', member=False)),
    }[kind]()
    shop.price('1', price_list=price_list)

    assert shop.resolve() == Decimal('5')


def test_the_party_group_of_a_list_price_has_to_be_met(shop):
    shop.price('5')
    gold = shop.price_list('gold', shop.segment('gold'))
    shop.price('1', price_list=gold, party_group=shop.segment('other', member=False))

    assert shop.resolve() == Decimal('5')


# --- refused prices -----------------------------------------------------------------------------------------------

@pytest.fixture
def api(admin_user):
    return api_client(admin_user)


def _url(shop, pk=None):
    path = f'/koalixcrm_products/api/v1/{shop.workspace.pk}/product-prices/'
    return path if pk is None else f'{path}{pk}/'


def _payload(shop, **values):
    return {'variant': shop.variant.pk, 'price': '10', 'unit': shop.unit.pk, 'currency': shop.currency.pk,
            'valid_from': '2024-01-01', 'valid_until': '2024-12-31', **values}


@pytest.mark.parametrize(('values', 'field'), [
    ({'price': '-0.01', 'valid_from': '2025-01-01', 'valid_until': None}, 'price'),
    ({'valid_from': '2025-02-01', 'valid_until': '2025-01-31'}, 'valid_until'),
    ({'valid_from': '2024-12-31', 'valid_until': None}, 'valid_from'),
    ({'valid_from': None, 'valid_until': '2024-01-01'}, 'valid_from'),
], ids=['negative', 'end-before-start', 'last-day', 'first-day'])
def test_rest_refuses(shop, api, values, field):
    assert api.post(_url(shop), _payload(shop), format='json').status_code == 201

    response = api.post(_url(shop), _payload(shop, **values), format='json')

    assert response.status_code == 400 and list(response.data) == [field], response.content
    assert ProductPrice._base_manager.count() == 1


def test_rest_accepts_zero_and_prices_that_differ_in_kind_or_time(shop, api):
    accepted = (
        {'price': '0'},
        {'valid_from': '2025-01-01', 'valid_until': None},
        {'variant': shop.other.pk},
        {'price_list': shop.price_list('web').pk},
        {'party_group': shop.segment('gold').pk},
    )
    for values in accepted:
        response = api.post(_url(shop), _payload(shop, **values), format='json')
        assert response.status_code == 201, (values, response.content)


def test_rest_checks_a_change_and_leaves_an_unchanged_price(shop, api):
    # Two overlapping prices, as an upgrade can bring them.
    old = shop.price('5')
    shop.price('6')

    assert api.patch(_url(shop, old.pk), {'price': '5.00'}, format='json').status_code == 200
    response = api.patch(_url(shop, old.pk), {'price': '4'}, format='json')

    assert response.status_code == 400 and list(response.data) == ['valid_from'], response.content


def test_rest_checks_a_move_to_another_variant(shop, api):
    shop.price('5')
    moved = shop.price('6', variant=shop.other)

    response = api.patch(_url(shop, moved.pk), {'variant': shop.variant.pk}, format='json')

    assert response.status_code == 400 and list(response.data) == ['valid_from'], response.content


@pytest.fixture
def admin(shop, admin_user):
    client = admin_client(admin_user)
    session = client.session
    session['active_workspace_id'] = shop.workspace.pk
    session.save()
    return client


def _fields(shop, **values):
    return {'price': '10', 'unit': shop.unit.pk, 'currency': shop.currency.pk, **values}


@pytest.mark.parametrize(('values', 'text'), [
    ({'price': '-1'}, 'cannot be negative'),
    ({'valid_from': '2025-02-01', 'valid_until': '2025-01-31'}, 'before its start'),
    ({}, 'already valid'),
], ids=['negative', 'end-before-start', 'overlap'])
def test_admin_refuses(shop, admin, values, text):
    shop.price('5', valid_from=None, valid_until=None)
    data = _fields(shop, variant=shop.variant.pk, workspace=shop.workspace.pk, **values)

    response = admin.post(reverse('admin:products_productprice_add'), data)

    assert response.status_code == 200 and text in form_errors(response), form_errors(response)
    assert ProductPrice._base_manager.count() == 1


def _rows(admin, url, *rows):
    prefix, initial = inline_prefix(admin, url, ProductPrice)
    data = page_data(admin, url)
    data[f'{prefix}-TOTAL_FORMS'] = initial + len(rows)
    for number, row in enumerate(rows, start=initial):
        data.update({f'{prefix}-{number}-{name}': value for name, value in row.items()})
    return prefix, data


def _variant_page(shop):
    return reverse('admin:products_productvariant_change', args=[shop.variant.pk])


def _list_page(price_list):
    return reverse('admin:products_pricelist_change', args=[price_list.pk])


def test_admin_compares_the_prices_of_one_form(shop, admin):
    _prefix, data = _rows(admin, _variant_page(shop), _fields(shop), _fields(shop, price='11'))

    response = admin.post(_variant_page(shop), data)

    assert response.status_code == 200 and 'already valid' in form_errors(response), form_errors(response)
    assert not ProductPrice._base_manager.exists()


def test_admin_compares_the_prices_of_a_price_list_form(shop, admin):
    page = _list_page(shop.price_list('web'))
    row = _fields(shop, variant=shop.variant.pk)
    _prefix, data = _rows(admin, page, row, dict(row, price='11'))

    response = admin.post(page, data)

    assert response.status_code == 200 and 'already valid' in form_errors(response), form_errors(response)
    assert not ProductPrice._base_manager.exists()


def test_admin_accepts_a_price_in_the_range_freed_in_the_same_form(shop, admin):
    old = shop.price('5')
    prefix, data = _rows(
        admin, _variant_page(shop), _fields(shop, price='6', valid_from='2025-01-01'))
    data[f'{prefix}-0-valid_until'] = '2024-12-31'

    response = admin.post(_variant_page(shop), data)

    assert response.status_code == 302, form_errors(response)
    old.refresh_from_db()
    assert old.valid_until == date(2024, 12, 31)
    assert ProductPrice._base_manager.count() == 2


def test_a_new_price_list_takes_prices_beside_the_standard_price(shop, admin):
    shop.price('5')
    page = reverse('admin:products_pricelist_add')
    data = page_data(admin, page)
    prefix = next(inline.formset.prefix for inline in admin.get(page).context['inline_admin_formsets'])
    data.update({'name': 'fresh', f'{prefix}-TOTAL_FORMS': 1})
    data.update({f'{prefix}-0-{name}': value for name, value in _fields(shop, variant=shop.variant.pk).items()})

    response = admin.post(page, data)

    assert response.status_code == 302, form_errors(response)
    assert ProductPrice._base_manager.filter(price_list__name='fresh').count() == 1


def test_a_price_list_form_locks_its_variants_in_one_order(shop, admin):
    page = _list_page(shop.price_list('web'))
    _prefix, data = _rows(
        admin, page, _fields(shop, variant=shop.other.pk), _fields(shop, variant=shop.variant.pk))

    with CaptureQueriesContext(connection) as queries:
        response = admin.post(page, data)

    assert response.status_code == 302, form_errors(response)
    locks = [query['sql'] for query in queries if query['sql'].startswith('UPDATE "products_productvariant"')]
    assert locks[0].endswith(f'= {shop.variant.pk}') and locks[1].endswith(f'= {shop.other.pk}'), locks
