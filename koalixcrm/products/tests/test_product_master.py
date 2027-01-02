# -*- coding: utf-8 -*-
"""Article number, variant identifiers, the variant every product has and the
rules of product kind and attributes, over REST and in the admin."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, transaction
from django.urls import reverse

from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.products.models.attribute_definition import AttributeDefinition
from koalixcrm.products.models.attribute_group import AttributeGroup
from koalixcrm.products.models.choices import AttributeDataType, AttributeScope, KitMode, ProductKind
from koalixcrm.products.models.product import Product
from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.shared.tests.admin_forms import add_inline_row, form_errors, inline_prefix, page_data
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    admin_client,
    api_client,
    make_member,
    make_workspace,
    route_for,
    stored,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('all_role_rights'), pytest.mark.back_end_tests]

#: A valid GTIN with 13 digits and the same one with 14.
GTIN_13 = '4006381333931'
GTIN_14 = '04006381333931'


@pytest.fixture
def world(db):
    class World:
        workspace = make_workspace('Catalog')
        own = Tenant(workspace, 'own')
        member = make_member(workspace, is_staff=True)
        client = api_client(member)
        admin = admin_client(member)
        unit = StandardUnitFactory()
        tax = StandardTaxFactory(workspace=workspace)

    return World


def _url(world: Any, model: str, obj: Any = None) -> str:
    return route_for(model, detail=obj is not None).url(world.workspace, None if obj is None else obj.pk)


def _create(world: Any, **values: Any) -> Any:
    payload = {'title': 'Chair', 'kind': ProductKind.TRADING_GOOD, 'base_uom': {'id': world.unit.pk},
               'tax_class': {'id': world.tax.pk}, **values}
    return world.client.post(_url(world, 'Product'), payload, format='json')


def _product(world: Any, **values: Any) -> Product:
    response = _create(world, **values)
    assert response.status_code == 201, response.content
    return Product._base_manager.get(pk=response.json()['id'])


def _refused(response: Any, field: str) -> None:
    assert response.status_code == 400, f'{response.status_code}: {response.content[:400]}'
    assert field in response.json(), response.json()


def _skus(product: Product) -> list[str]:
    return list(ProductVariant._base_manager.filter(product=product).order_by('pk').values_list('sku', flat=True))


def _field_errors(response: Any, field: str) -> Any:
    assert response.status_code == 200, f'saved although refused: {response.status_code}'
    return response.context['adminform'].form.errors.get(field)


def _admin_add(world: Any, **values: Any) -> Any:
    url = reverse('admin:products_product_add')
    data = page_data(world.admin, url)
    data.update({'title': 'Table', 'kind': ProductKind.TRADING_GOOD, 'base_uom': world.unit.pk,
                 'tax_class': world.tax.pk, **values})
    return world.admin.post(url, data)


def _admin_change(world: Any, model: str, obj: Any, **values: Any) -> Any:
    url = reverse(f'admin:products_{model}_change', args=[obj.pk])
    data = page_data(world.admin, url)
    data.update(values)
    return world.admin.post(url, data)


# ---------------------------------------------------------------------------
# article number
# ---------------------------------------------------------------------------

def test_a_second_product_with_the_number_is_refused(world):
    _product(world, product_type_identifier='A-1')

    _refused(_create(world, product_type_identifier='A-1'), 'product_type_identifier')


def test_a_number_cannot_be_changed_to_a_taken_one(world):
    _product(world, product_type_identifier='A-1')
    second = _product(world, product_type_identifier='A-2')

    response = world.client.patch(_url(world, 'Product', second), {'product_type_identifier': 'A-1'}, format='json')

    _refused(response, 'product_type_identifier')
    assert stored(second).product_type_identifier == 'A-2'


def test_the_admin_shows_a_taken_number_at_the_field(world):
    _product(world, product_type_identifier='A-1')

    response = _admin_add(world, product_type_identifier='A-1')

    assert _field_errors(response, 'product_type_identifier')


def test_products_that_share_a_number_stay_saveable(world):
    first = _product(world, product_type_identifier='A-1')
    second = _product(world, product_type_identifier='A-2')
    Product._base_manager.filter(pk=second.pk).update(product_type_identifier='A-1')

    rest = world.client.patch(_url(world, 'Product', second),
                              {'title': 'Renamed', 'product_type_identifier': 'A-1'}, format='json')
    admin = _admin_change(world, 'product', first, title='Renamed too')

    assert rest.status_code == 200, rest.content
    assert admin.status_code == 302, form_errors(admin)


def test_an_empty_number_counts_as_none(world):
    first = _product(world, product_type_identifier='')
    second = _product(world, product_type_identifier='')

    assert (first.product_type_identifier, second.product_type_identifier) == (None, None)


# ---------------------------------------------------------------------------
# writable product fields
# ---------------------------------------------------------------------------

def test_family_kit_mode_and_manufacturer_are_writable(world):
    family, party = world.own['ProductFamily'], world.own['Party']
    values = {'product_family': family.pk, 'manufacturer_party': party.pk, 'kit_mode': KitMode.PREASSEMBLE}

    created = _create(world, **values)

    assert created.status_code == 201, created.content
    assert {name: created.json()[name] for name in values} == values
    url = _url(world, 'Product') + f"{created.json()['id']}/"
    changed = world.client.patch(
        url, {'product_family': None, 'manufacturer_party': None, 'kit_mode': KitMode.EXPLODE_ON_PICK},
        format='json')
    assert changed.status_code == 200, changed.content
    assert (changed.json()['product_family'], changed.json()['manufacturer_party'],
            changed.json()['kit_mode']) == (None, None, KitMode.EXPLODE_ON_PICK)


def test_a_product_without_unit_and_tax_class_is_refused_on_both(world):
    response = world.client.post(
        _url(world, 'Product'), {'title': 'x', 'kind': ProductKind.TRADING_GOOD}, format='json')

    _refused(response, 'base_uom')
    assert 'tax_class' in response.json()


# ---------------------------------------------------------------------------
# kind is locked
# ---------------------------------------------------------------------------

def _locked_by_movement(world: Any) -> Product:
    movement = world.own['StockMovement']
    for name in ('OnHandRecord', 'Batch', 'SerialUnit', 'ProductionOrder'):
        assert name not in world.own._cache
    return stored(movement.variant.product)


def _locked_by_stock_record(world: Any) -> Product:
    return stored(world.own['OnHandRecord'].variant.product)


def _locked_by_kit_mode(world: Any) -> Product:
    return _product(world, kit_mode=KitMode.PREASSEMBLE)


LOCKS = [_locked_by_movement, _locked_by_stock_record, _locked_by_kit_mode]


@pytest.mark.parametrize('lock', LOCKS)
def test_a_locked_kind_cannot_be_changed_over_rest(world, lock):
    product = lock(world)

    response = world.client.patch(_url(world, 'Product', product), {'kind': ProductKind.SERVICE}, format='json')

    _refused(response, 'kind')
    assert stored(product).kind == product.kind


@pytest.mark.parametrize('lock', LOCKS)
def test_a_locked_kind_cannot_be_changed_in_the_admin(world, lock):
    product = lock(world)

    response = _admin_change(world, 'product', product, kind=ProductKind.SERVICE)

    assert _field_errors(response, 'kind')
    assert stored(product).kind == product.kind


def test_a_free_kind_can_be_changed(world):
    product = _product(world)

    response = world.client.patch(_url(world, 'Product', product), {'kind': ProductKind.SERVICE}, format='json')

    assert response.status_code == 200, response.content


# ---------------------------------------------------------------------------
# SKU and product of a variant
# ---------------------------------------------------------------------------

def _variant(world: Any, product: Product, **values: Any) -> Any:
    return world.client.post(_url(world, 'ProductVariant'), {'product': product.pk, **values}, format='json')


def test_the_database_refuses_a_second_sku_of_a_workspace(world):
    product = _product(world, product_type_identifier='A-1')

    with pytest.raises(IntegrityError), transaction.atomic():
        ProductVariant._base_manager.create(workspace=world.workspace, product=product, sku='A-1')


def test_the_same_sku_in_another_workspace_is_allowed(world):
    _product(world, product_type_identifier='A-1')
    other = Tenant(make_workspace('Other'), 'other')

    ProductVariant._base_manager.create(workspace=other.workspace, product=other['Product'], sku='A-1')


def test_a_variant_without_sku_is_refused(world):
    product = _product(world)

    _refused(_variant(world, product), 'sku')
    _refused(_variant(world, product, sku=''), 'sku')


def test_the_product_of_a_variant_cannot_be_changed(world):
    variant = ProductVariant._base_manager.get(product=_product(world))
    other = _product(world)

    response = world.client.patch(_url(world, 'ProductVariant', variant), {'product': other.pk}, format='json')

    _refused(response, 'product')
    assert stored(variant).product_id != other.pk
    variant.product = other
    with pytest.raises(Exception, match='cannot be changed'):
        variant.full_clean()


# ---------------------------------------------------------------------------
# GTIN
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('sent, kept', [
    ('96385074', '00000096385074'), ('036000291452', '00036000291452'), (GTIN_13, GTIN_14), (GTIN_14, GTIN_14),
    ('', None), (None, None),
])
def test_a_gtin_is_kept_with_14_digits(world, sent, kept):
    response = _variant(world, _product(world), sku='S', gtin=sent)

    assert response.status_code == 201, response.content
    assert ProductVariant._base_manager.get(pk=response.json()['id']).gtin == kept


@pytest.mark.parametrize('gtin', ['1234567', '123456789', '4006381333932', '400638133393A', '040063813339310'])
def test_a_faulty_gtin_is_refused(world, gtin):
    _refused(_variant(world, _product(world), sku='S', gtin=gtin), 'gtin')


def test_two_spellings_of_a_gtin_are_one_value(world):
    product = _product(world)
    assert _variant(world, product, sku='S1', gtin=GTIN_13).status_code == 201

    _refused(_variant(world, product, sku='S2', gtin=GTIN_14), 'gtin')


@pytest.mark.parametrize('gtin', ['4006381333932', GTIN_13])
def test_the_admin_shows_a_refused_gtin_at_the_field(world, gtin):
    first, second = _product(world), _product(world)
    ProductVariant._base_manager.filter(product=first).update(gtin=GTIN_14)
    variant = ProductVariant._base_manager.get(product=second)

    response = _admin_change(world, 'productvariant', variant, gtin=gtin)

    assert _field_errors(response, 'gtin')
    assert stored(variant).gtin is None


def test_the_admin_keeps_a_gtin_with_14_digits(world):
    variant = ProductVariant._base_manager.get(product=_product(world))

    response = _admin_change(world, 'productvariant', variant, gtin=GTIN_13)

    assert response.status_code == 302, form_errors(response)
    assert stored(variant).gtin == GTIN_14


# ---------------------------------------------------------------------------
# every product has a variant
# ---------------------------------------------------------------------------

def test_rest_creates_the_variant_with_the_number_as_sku(world):
    assert _skus(_product(world, product_type_identifier='A-1')) == ['A-1']


def test_a_product_without_number_gets_its_id_as_sku(world):
    product = _product(world)

    assert _skus(product) == [f'PRODUCT-{product.pk}']


def test_a_taken_sku_gets_the_next_number(world):
    other = _product(world, product_type_identifier='Z')
    for sku in ('A-1', 'A-1-2'):
        assert _variant(world, other, sku=sku).status_code == 201

    assert _skus(_product(world, product_type_identifier='A-1')) == ['A-1-3']


def test_a_long_number_is_cut_to_fit_into_the_sku(world):
    number = 'N' * 200
    other = _product(world)
    assert _variant(world, other, sku=number).status_code == 201

    assert _skus(_product(world, product_type_identifier=number)) == ['N' * 198 + '-2']


def test_the_admin_creates_the_variant(world):
    response = _admin_add(world, product_type_identifier='ADM-1')

    assert response.status_code == 302, form_errors(response)
    assert _skus(Product._base_manager.get(product_type_identifier='ADM-1')) == ['ADM-1']


def test_the_admin_adds_no_variant_next_to_an_entered_one(world):
    url = reverse('admin:products_product_add')

    prefix, _rows = inline_prefix(world.admin, url, ProductVariant)
    response = _admin_add(world, product_type_identifier='ADM-1', **{f'{prefix}-0-sku': 'OWN'})

    assert response.status_code == 302, form_errors(response)
    assert _skus(Product._base_manager.get(product_type_identifier='ADM-1')) == ['OWN']


def test_two_admin_rows_with_one_sku_are_refused(world):
    url = reverse('admin:products_product_add')
    prefix, _rows = inline_prefix(world.admin, url, ProductVariant)
    rows = {f'{prefix}-TOTAL_FORMS': 2, f'{prefix}-0-sku': 'TWICE', f'{prefix}-1-sku': 'TWICE',
            f'{prefix}-1-tracking_mode': 'NONE', f'{prefix}-1-axis_values': '{}'}

    response = _admin_add(world, **rows)

    assert response.status_code == 200
    assert not ProductVariant._base_manager.filter(sku='TWICE').exists()


def test_the_only_variant_cannot_be_deleted_over_rest(world):
    variant = ProductVariant._base_manager.get(product=_product(world))

    response = world.client.delete(_url(world, 'ProductVariant', variant))

    _refused(response, 'non_field_errors')
    assert ProductVariant._base_manager.filter(pk=variant.pk).exists()


def test_one_of_two_variants_can_be_deleted(world):
    product = _product(world)
    second = _variant(world, product, sku='S2').json()['id']

    response = world.client.delete(_url(world, 'ProductVariant') + f'{second}/')

    assert response.status_code == 204, response.content


def test_the_admin_refuses_to_delete_the_only_variant(world):
    variant = ProductVariant._base_manager.get(product=_product(world))
    url = reverse('admin:products_productvariant_delete', args=[variant.pk])

    page = world.admin.get(url)
    world.admin.post(url, {'post': 'yes'})

    assert 'only variant' in page.content.decode()
    assert ProductVariant._base_manager.filter(pk=variant.pk).exists()


def test_the_admin_action_keeps_one_variant(world):
    product = _product(world)
    _variant(world, product, sku='S2')
    chosen = list(ProductVariant._base_manager.filter(product=product).values_list('pk', flat=True))

    world.admin.post(reverse('admin:products_productvariant_changelist'),
                     {'action': 'delete_selected', '_selected_action': chosen, 'post': 'yes'})

    assert len(_skus(product)) == 2


def test_the_admin_inline_refuses_to_delete_every_variant(world):
    product = _product(world)
    url = reverse('admin:products_product_change', args=[product.pk])
    prefix, _rows = inline_prefix(world.admin, url, ProductVariant)

    response = _admin_change(world, 'product', product, **{f'{prefix}-0-DELETE': 'on'})

    assert 'only variant' in form_errors(response)
    assert len(_skus(product)) == 1


def test_the_admin_inline_replaces_the_only_variant(world):
    product = _product(world)
    url = reverse('admin:products_product_change', args=[product.pk])
    prefix, _rows = inline_prefix(world.admin, url, ProductVariant)
    data = page_data(world.admin, url)
    data.update({f'{prefix}-0-DELETE': 'on', f'{prefix}-TOTAL_FORMS': 2, f'{prefix}-1-sku': 'NEW',
                 f'{prefix}-1-tracking_mode': 'NONE', f'{prefix}-1-axis_values': '{}',
                 f'{prefix}-1-product': product.pk})

    response = world.admin.post(url, data)

    assert response.status_code == 302, form_errors(response)
    assert _skus(product) == ['NEW']


def test_a_product_is_deleted_with_its_only_variant(world):
    product = _product(world)

    response = world.client.delete(_url(world, 'Product', product))

    assert response.status_code == 204, response.content
    assert not ProductVariant._base_manager.filter(product_id=product.pk).exists()


def test_two_admin_rows_with_one_gtin_in_two_spellings_are_refused(world):
    prefix, _rows = inline_prefix(world.admin, reverse('admin:products_product_add'), ProductVariant)
    rows = {f'{prefix}-TOTAL_FORMS': 2}
    for index, gtin in enumerate((GTIN_13, GTIN_14)):
        rows.update({f'{prefix}-{index}-sku': f'S{index}', f'{prefix}-{index}-gtin': gtin,
                     f'{prefix}-{index}-tracking_mode': 'NONE', f'{prefix}-{index}-axis_values': '{}'})

    response = _admin_add(world, **rows)

    assert response.status_code == 200
    assert 'gtin' in form_errors(response)
    assert not ProductVariant._base_manager.filter(gtin=GTIN_14).exists()


def test_the_admin_adds_a_variant_to_a_product(world):
    product = _product(world)
    url = reverse('admin:products_product_change', args=[product.pk])

    response = add_inline_row(world.admin, url, ProductVariant, sku='S2', tracking_mode='NONE', axis_values='{}')

    assert response.status_code == 302, form_errors(response)
    assert len(_skus(product)) == 2


# ---------------------------------------------------------------------------
# list filter
# ---------------------------------------------------------------------------

def test_products_are_filtered_by_the_sku_of_a_variant(world):
    wanted = _product(world, product_type_identifier='A-1')
    _variant(world, wanted, sku='WANTED')
    _product(world, product_type_identifier='A-2')

    found = world.client.get(_url(world, 'Product'), {'sku': 'WANTED'})
    nothing = world.client.get(_url(world, 'Product'), {'sku': 'NOBODY'})

    assert [row['id'] for row in found.json()['results']] == [wanted.pk]
    assert nothing.json()['results'] == []


# ---------------------------------------------------------------------------
# attributes
# ---------------------------------------------------------------------------

def _definition_payload(world: Any, **values: Any) -> dict:
    return {'key': 'colour', 'label': 'Colour', 'data_type': AttributeDataType.STRING,
            'group': world.own['AttributeGroup'].pk, **values}


@pytest.mark.parametrize('empty', [[], None, ''])
def test_a_definition_without_enum_values_is_saved_over_rest(world, empty):
    response = world.client.post(
        _url(world, 'AttributeDefinition'), _definition_payload(world, enum_values=empty), format='json')

    assert response.status_code == 201, response.content
    assert response.json()['enum_values'] == []


def test_an_enum_definition_needs_values_over_rest(world):
    payload = _definition_payload(world, data_type=AttributeDataType.ENUM, enum_values=[])

    _refused(world.client.post(_url(world, 'AttributeDefinition'), payload, format='json'), 'enum_values')


def test_the_admin_saves_a_definition_with_an_emptied_value_list(world):
    definition = world.own['AttributeDefinition']

    response = _admin_change(world, 'attributedefinition', definition, enum_values='')

    assert response.status_code == 302, form_errors(response)
    assert AttributeDefinition._base_manager.get(pk=definition.pk).enum_values == []


def _shared_group() -> AttributeGroup:
    group = AttributeGroup._base_manager.create(scope=AttributeScope.GLOBAL, key='shared', name='Shared')
    AttributeDefinition._base_manager.create(
        scope=AttributeScope.GLOBAL, key='shared_key', label='Shared', data_type=AttributeDataType.STRING,
        group=group, enum_values=[])
    return group


def test_a_group_with_shared_definitions_stays_shared(world):
    group = _shared_group()
    world.member.is_superuser = True
    world.member.save()
    url = reverse('admin:products_attributegroup_change', args=[group.pk])
    data = page_data(world.admin, url)
    data.update({'scope': AttributeScope.WORKSPACE, 'workspace': world.workspace.pk})

    response = world.admin.post(url, data)

    assert _field_errors(response, 'scope')
    assert AttributeGroup._base_manager.get(pk=group.pk).scope == AttributeScope.GLOBAL


@pytest.mark.parametrize('target', ['own', 'shared'])
def test_a_reference_value_is_written_over_rest(world, target):
    product = _product(world)
    definition = world.client.post(
        _url(world, 'AttributeDefinition'),
        _definition_payload(world, key='ref', data_type=AttributeDataType.REFERENCE), format='json').json()['id']
    first = world.own['Party'] if target == 'own' else world.unit
    second = world.own['Product'] if target == 'own' else StandardUnitFactory(short_name='box')
    payload = {'product': product.pk, 'attribute_definition': definition,
               'content_type': ContentType.objects.get_for_model(first).pk, 'object_id': first.pk}

    created = world.client.post(_url(world, 'ProductAttributeReference'), payload, format='json')

    assert created.status_code == 201, created.content
    url = _url(world, 'ProductAttributeReference') + f"{created.json()['id']}/"
    changed = world.client.patch(
        url, {'content_type': ContentType.objects.get_for_model(second).pk, 'object_id': second.pk}, format='json')
    assert changed.status_code == 200, changed.content
    assert world.client.get(url).json()['object_id'] == second.pk
    mirror = world.client.get(_url(world, 'ProductAttributeMirror'), {'product': product.pk}).json()['results']
    expected = {'content_type': second._meta.label_lower, 'id': second.pk}
    assert [row['data']['ref']['value'] for row in mirror] == [expected]


# ---------------------------------------------------------------------------
# unit conversion
# ---------------------------------------------------------------------------

def test_one_unit_of_the_source_is_factor_units_of_the_target(world):
    from koalixcrm.products.services.uom_conversion import get_conversion_factor

    product, box = _product(world), StandardUnitFactory(short_name='box')
    payload = {'product': product.pk, 'from_unit': box.pk, 'to_unit': world.unit.pk, 'factor': '12'}

    assert world.client.post(_url(world, 'UnitOfMeasureConversion'), payload, format='json').status_code == 201

    assert get_conversion_factor(product, box, world.unit) == Decimal('12')
    _refused(world.client.post(_url(world, 'UnitOfMeasureConversion'), payload, format='json'), 'to_unit')
    _refused(world.client.post(
        _url(world, 'UnitOfMeasureConversion'),
        {**payload, 'from_unit': world.unit.pk, 'to_unit': box.pk, 'factor': '0'}, format='json'), 'factor')
