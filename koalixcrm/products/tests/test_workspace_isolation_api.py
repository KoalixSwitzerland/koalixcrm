# -*- coding: utf-8 -*-
"""Workspace separation of attribute definitions, attribute groups and the
values built on them (ADR-0004: shared GLOBAL rows plus rows per workspace).

The generic checks that apply to every route live in
``shared/tests/test_foreign_key_isolation_api.py``; this module covers what is
particular to the product attributes.
"""
from __future__ import annotations

from typing import Any

import pytest
from django.contrib.contenttypes.models import ContentType

from koalixcrm.products.models.attribute_definition import AttributeDefinition
from koalixcrm.products.models.attribute_group import AttributeGroup
from koalixcrm.products.models.attribute_set import AttributeSetGroup
from koalixcrm.products.models.attribute_set_default import AttributeSetDefault
from koalixcrm.products.models.choices import AttributeDataType, AttributeScope
from koalixcrm.products.models.product_attribute_bool import ProductAttributeBool
from koalixcrm.products.models.product_attribute_decimal import ProductAttributeDecimal
from koalixcrm.products.models.product_attribute_enum import ProductAttributeEnum
from koalixcrm.products.models.product_attribute_int import ProductAttributeInt
from koalixcrm.products.models.product_attribute_reference import ProductAttributeReference
from koalixcrm.products.models.product_attribute_string import ProductAttributeString
from koalixcrm.products.services.canonical_attributes import get_canonical_value, import_canonical_value
from koalixcrm.products.tests.factories.attribute_definition_factory import StandardAttributeDefinitionFactory
from koalixcrm.products.tests.factories.attribute_group_factory import StandardAttributeGroupFactory
from koalixcrm.products.tests.factories.product_attribute_value_factories import StandardProductAttributeIntFactory
from koalixcrm.shared.tests.tenant_objects import (
    Tenant,
    api_client,
    exists,
    make_member,
    make_workspace,
    route_for,
    stored,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('all_role_rights')]


@pytest.fixture
def world(db):
    class World:
        workspace_a = make_workspace('Workspace A')
        workspace_b = make_workspace('Workspace B')
        own = Tenant(workspace_a, 'own')
        foreign = Tenant(workspace_b, 'foreign')
        client = api_client(make_member(workspace_a))

    return World


def _global_definition(key: str = 'global_key', **kwargs: Any) -> AttributeDefinition:
    kwargs.setdefault('data_type', AttributeDataType.STRING)
    kwargs.setdefault('enum_values', [])
    kwargs.setdefault('group', None)
    return StandardAttributeDefinitionFactory(
        workspace=None, scope=AttributeScope.GLOBAL, key=key, label=key, **kwargs)


def _global_group() -> AttributeGroup:
    return StandardAttributeGroupFactory(
        workspace=None, scope=AttributeScope.GLOBAL, key='global-group', name='Global group')


def _list_keys(world, model: str) -> set[str]:
    response = world.client.get(route_for(model, detail=False).url(world.workspace_a))
    assert response.status_code == 200
    return {row['key'] for row in response.json()['results']}


# ---------------------------------------------------------------------------
# definitions and groups
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('method', ['get', 'patch', 'delete'])
def test_foreign_attribute_definition_is_404(world, method):
    value = world.foreign['ProductAttributeString']
    definition = value.attribute_definition
    url = route_for('AttributeDefinition').url(world.workspace_a, definition.pk)

    response = getattr(world.client, method)(url, {'label': 'taken over'}, format='json')

    assert response.status_code == 404
    assert stored(definition).label == definition.label
    assert exists(value)


@pytest.mark.parametrize('model', ['AttributeDefinition', 'AttributeGroup'])
def test_list_holds_own_and_global_only(world, model):
    own = world.own[model]
    world.foreign[model]
    shared = _global_definition() if model == 'AttributeDefinition' else _global_group()

    assert _list_keys(world, model) == {own.key, shared.key}


@pytest.mark.parametrize('model', ['AttributeDefinition', 'AttributeGroup'])
def test_global_row_is_readable(world, model):
    shared = _global_definition() if model == 'AttributeDefinition' else _global_group()

    response = world.client.get(route_for(model).url(world.workspace_a, shared.pk))

    assert response.status_code == 200


_CREATE = {
    'AttributeDefinition': (AttributeDefinition, {'key': 'created', 'label': 'Created', 'data_type': 'string'}),
    'AttributeGroup': (AttributeGroup, {'key': 'created', 'name': 'Created'}),
}


@pytest.mark.parametrize('model', sorted(_CREATE))
@pytest.mark.parametrize(
    'claim', ['nothing', 'foreign-workspace', 'global'])
def test_definition_create_ignores_foreign_workspace_and_global(world, model, claim):
    model_class, payload = _CREATE[model]
    claimed = {
        'nothing': {},
        'foreign-workspace': {'workspace': world.workspace_b.pk, 'scope': 'WORKSPACE'},
        'global': {'workspace': None, 'scope': 'GLOBAL'},
    }[claim]

    response = world.client.post(
        route_for(model, detail=False).url(world.workspace_a), {**payload, **claimed}, format='json')

    assert response.status_code == 201, response.content
    row = model_class.objects.get(pk=response.json()['id'])
    assert (row.workspace_id, row.scope) == (world.workspace_a.pk, AttributeScope.WORKSPACE)


@pytest.mark.parametrize('model', ['AttributeDefinition', 'AttributeGroup'])
def test_definition_patch_cannot_make_an_own_row_global(world, model):
    own = world.own[model]

    world.client.patch(
        route_for(model).url(world.workspace_a, own.pk), {'workspace': None, 'scope': 'GLOBAL'}, format='json')

    assert (stored(own).workspace_id, stored(own).scope) == (world.workspace_a.pk, AttributeScope.WORKSPACE)


def test_definition_may_use_a_global_group(world):
    definition = world.own['AttributeDefinition']
    group = _global_group()

    response = world.client.patch(
        route_for('AttributeDefinition').url(world.workspace_a, definition.pk), {'group': group.pk}, format='json')

    assert response.status_code == 200, response.content
    assert stored(definition).group_id == group.pk


def test_definition_create_rejects_a_foreign_group(world):
    response = world.client.post(
        route_for('AttributeDefinition', detail=False).url(world.workspace_a),
        {'key': 'created', 'label': 'Created', 'data_type': 'string', 'group': world.foreign['AttributeGroup'].pk},
        format='json')

    assert response.status_code == 400, response.content
    assert 'group' in response.json()
    assert not AttributeDefinition.objects.filter(key='created').exists()


# ---------------------------------------------------------------------------
# links between attribute sets and groups
# ---------------------------------------------------------------------------

def test_attribute_set_group_list_is_scoped(world):
    own = world.own['AttributeSetGroup']
    world.foreign['AttributeSetGroup']

    response = world.client.get(route_for('AttributeSetGroup', detail=False).url(world.workspace_a))

    assert [row['id'] for row in response.json()['results']] == [own.pk]


@pytest.mark.parametrize('foreign_field', ['attribute_set', 'attribute_group'])
def test_attribute_set_group_create_rejects_foreign_side(world, foreign_field):
    payload = {'attribute_set': world.own['AttributeSet'].pk, 'attribute_group': world.own['AttributeGroup'].pk}
    target = 'AttributeSet' if foreign_field == 'attribute_set' else 'AttributeGroup'
    payload[foreign_field] = world.foreign[target].pk

    response = world.client.post(
        route_for('AttributeSetGroup', detail=False).url(world.workspace_a), payload, format='json')

    assert response.status_code == 400, response.content
    assert foreign_field in response.json()
    assert not AttributeSetGroup.objects.exists()


def test_attribute_set_may_link_a_global_group(world):
    response = world.client.post(
        route_for('AttributeSetGroup', detail=False).url(world.workspace_a),
        {'attribute_set': world.own['AttributeSet'].pk, 'attribute_group': _global_group().pk}, format='json')

    assert response.status_code == 201, response.content


# ---------------------------------------------------------------------------
# values and set defaults
# ---------------------------------------------------------------------------

#: route model -> (data type of the definition, value)
_VALUES = {
    'ProductAttributeString': (ProductAttributeString, AttributeDataType.STRING, 'text'),
    'ProductAttributeInt': (ProductAttributeInt, AttributeDataType.INT, 5),
    'ProductAttributeDecimal': (ProductAttributeDecimal, AttributeDataType.DECIMAL, '1.5'),
    'ProductAttributeBool': (ProductAttributeBool, AttributeDataType.BOOL, True),
    'ProductAttributeEnum': (ProductAttributeEnum, AttributeDataType.ENUM, 'matt'),
    # A string definition on purpose: a reference definition would fail for a
    # second reason, which `test_reference_value_*` covers.
    'ProductAttributeReference': (ProductAttributeReference, AttributeDataType.STRING, None),
    'AttributeSetDefault': (AttributeSetDefault, AttributeDataType.STRING, 'text'),
}


def _value_payload(world, model: str, definition: AttributeDefinition) -> dict[str, Any]:
    value = _VALUES[model][2]
    product = world.own['Product']
    if model == 'AttributeSetDefault':
        return {'attribute_set': world.own['AttributeSet'].pk, 'attribute_definition': definition.pk,
                'default_value': value}
    payload = {'product': product.pk, 'attribute_definition': definition.pk}
    if model == 'ProductAttributeReference':
        return {**payload, 'content_type': ContentType.objects.get_for_model(product).pk, 'object_id': product.pk}
    return {**payload, 'value': value}


def _definition_kwargs(model: str) -> dict[str, Any]:
    data_type = _VALUES[model][1]
    return {'data_type': data_type, 'enum_values': ['matt'] if data_type == AttributeDataType.ENUM else []}


@pytest.mark.parametrize('model', sorted(_VALUES))
def test_attribute_value_rejects_foreign_definition(world, model):
    definition = StandardAttributeDefinitionFactory(
        workspace=world.workspace_b, key='foreign_value', group=None, **_definition_kwargs(model))

    response = world.client.post(
        route_for(model, detail=False).url(world.workspace_a),
        _value_payload(world, model, definition), format='json')

    assert response.status_code == 400, f'{response.status_code}: {response.content[:300]}'
    assert 'attribute_definition' in response.json()
    assert not _VALUES[model][0]._base_manager.filter(attribute_definition=definition).exists()


@pytest.mark.parametrize('scope', ['own', 'global'])
@pytest.mark.parametrize('model', sorted(set(_VALUES) - {'ProductAttributeReference'}))
def test_attribute_value_accepts_own_and_global_definition(world, model, scope):
    if scope == 'global':
        definition = _global_definition(**_definition_kwargs(model))
    else:
        definition = StandardAttributeDefinitionFactory(
            workspace=world.workspace_a, key='own_value', group=None, **_definition_kwargs(model))

    response = world.client.post(
        route_for(model, detail=False).url(world.workspace_a),
        _value_payload(world, model, definition), format='json')

    assert response.status_code == 201, f'{response.status_code}: {response.content[:300]}'


# ---------------------------------------------------------------------------
# reference values (content type + object id)
# ---------------------------------------------------------------------------

def _reference_payload(world, data_type: str, target: Any, object_id: int) -> dict[str, Any]:
    definition = StandardAttributeDefinitionFactory(
        workspace=world.workspace_a, key=f'ref_{data_type}', group=None, data_type=data_type, enum_values=[])
    return {'product': world.own['Product'].pk, 'attribute_definition': definition.pk,
            'content_type': ContentType.objects.get_for_model(target).pk, 'object_id': object_id}


@pytest.mark.parametrize('data_type', [AttributeDataType.REFERENCE, AttributeDataType.STRING])
@pytest.mark.parametrize('target', ['foreign', 'missing', 'user'])
def test_reference_value_rejects_foreign_object(world, data_type, target):
    """Foreign and missing answer alike, so that existence cannot be probed."""
    if target == 'foreign':
        row = world.foreign['Product']
        object_id = row.pk
    elif target == 'missing':
        row, object_id = world.own['Product'], 999_999
    else:
        row = world.own.user()
        object_id = row.pk
    payload = _reference_payload(world, data_type, row, object_id)

    response = world.client.post(
        route_for('ProductAttributeReference', detail=False).url(world.workspace_a), payload, format='json')

    assert response.status_code == 400, f'{response.status_code}: {response.content[:300]}'
    assert not ProductAttributeReference._base_manager.exists()


@pytest.mark.parametrize('data_type', [AttributeDataType.REFERENCE, AttributeDataType.STRING])
def test_reference_value_accepts_an_own_object(world, data_type):
    product = world.own['Product']
    payload = _reference_payload(world, data_type, product, product.pk)
    url = route_for('ProductAttributeReference', detail=False).url(world.workspace_a)

    response = world.client.post(url, payload, format='json')

    assert response.status_code == 201, f'{response.status_code}: {response.content[:300]}'
    # Later attribute writes for the product keep working.
    definition = world.own['AttributeDefinition']
    later = world.client.post(
        route_for('ProductAttributeString', detail=False).url(world.workspace_a),
        {'product': product.pk, 'attribute_definition': definition.pk, 'value': 'later'}, format='json')
    assert later.status_code == 201, f'{later.status_code}: {later.content[:300]}'


# ---------------------------------------------------------------------------
# canonical attributes: the own definition first, then the GLOBAL one
# ---------------------------------------------------------------------------

_KEY = 'koalix.shelf_life_days'


def _canonical(workspace, key: str) -> AttributeDefinition:
    scope = AttributeScope.GLOBAL if workspace is None else AttributeScope.WORKSPACE
    return StandardAttributeDefinitionFactory(
        workspace=workspace, scope=scope, key=key, canonical_key=_KEY,
        data_type=AttributeDataType.INT, enum_values=[], group=None)


def _store_value(world, definition: AttributeDefinition, value: int) -> None:
    StandardProductAttributeIntFactory(
        workspace=world.workspace_a, product=world.own['Product'], attribute_definition=definition, value=value)


def test_canonical_value_uses_global_definition(world):
    _store_value(world, _canonical(None, 'global_shelf_life'), 30)

    assert get_canonical_value(_KEY, world.own['Product']) == 30


def test_canonical_value_prefers_own_definition(world):
    _store_value(world, _canonical(None, 'global_shelf_life'), 30)
    _store_value(world, _canonical(world.workspace_a, 'own_shelf_life'), 7)

    assert get_canonical_value(_KEY, world.own['Product']) == 7


def test_canonical_value_ignores_foreign_definition(world):
    _canonical(world.workspace_b, 'foreign_shelf_life')

    assert get_canonical_value(_KEY, world.own['Product']) is None


@pytest.mark.parametrize('with_own', [False, True], ids=['global-only', 'own-and-global'])
def test_canonical_import_writes_to_the_effective_definition(world, with_own):
    definition = _canonical(None, 'global_shelf_life')
    if with_own:
        definition = _canonical(world.workspace_a, 'own_shelf_life')
    product = world.own['Product']

    import_canonical_value(world.own['ProductAttributeMapping'], product, 12)

    rows = ProductAttributeInt._base_manager.filter(product=product)
    assert [(row.attribute_definition_id, row.value) for row in rows] == [(definition.pk, 12)]
