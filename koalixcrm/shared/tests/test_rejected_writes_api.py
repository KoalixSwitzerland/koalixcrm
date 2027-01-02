# -*- coding: utf-8 -*-
"""A faulty write to a REST route of products or stock is answered with HTTP
400 and names the field.

The routes, their actions and their fields are read from the URL configuration
and the serializers, so a view set added later is covered without being listed.
"""
from __future__ import annotations

from typing import Any

import pytest
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db.models import UniqueConstraint
from rest_framework import serializers

from koalixcrm.products.tests.factories.classification_factory import (
    StandardClassificationFactory,
    StandardClassificationNodeFactory,
)
from koalixcrm.shared import rejected_writes
from koalixcrm.shared.governance import is_shared
from koalixcrm.shared.tests.tenant_objects import (
    Route,
    Tenant,
    api_client,
    has_builder,
    make_member,
    make_workspace,
    route_for,
    workspace_routes,
)
from koalixcrm.stock.tests.factories.movement_reason_code_factory import StandardMovementReasonCodeFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('all_role_rights'), pytest.mark.back_end_tests]

#: An id that no row has.
NOWHERE = 999_999_999
APPS = ('products', 'stock')


#: Shared master data, which no workspace builds and only superusers write.
SHARED_ROWS = {
    'Classification': StandardClassificationFactory,
    'ClassificationNode': StandardClassificationNodeFactory,
    'MovementReasonCode': StandardMovementReasonCodeFactory,
}


@pytest.fixture
def world(db):
    class World:
        workspace = make_workspace('Rejected writes')
        own = Tenant(workspace, 'own')
        client = api_client(make_member(workspace))
        superuser_client = api_client(User.objects.create_superuser('root', 'root@example.com', 'pw'))
        shared = {}

    return World


def _row(world: Any, model: str) -> Any:
    if model not in SHARED_ROWS:
        return world.own[model]
    if model not in world.shared:
        world.shared[model] = SHARED_ROWS[model]()
    return world.shared[model]


def _client(world: Any, route: Route) -> Any:
    return world.superuser_client if route.model.__name__ in SHARED_ROWS else world.client


def _writes(route: Route) -> bool:
    method = 'patch' if route.detail else 'post'
    return method in route.methods and method in route.view.http_method_names


def _write_routes() -> list[Route]:
    return [
        route for route in workspace_routes()
        if route.app in APPS and _writes(route)
        # The movement log refuses every change with 405.
        and not (route.detail and route.resource == 'stock-movements')
    ]


def _serializer(route: Route) -> serializers.Serializer:
    view = route.view()
    view.action = 'partial_update' if route.detail else 'create'
    view.request, view.kwargs, view.format_kwarg = None, {}, None
    return view.get_serializer_class()()


def _actions() -> list[tuple[Route, Any]]:
    return [
        (route, extra)
        for route in workspace_routes()
        if route.app in APPS
        for extra in route.view.get_extra_actions()
        if 'post' in extra.mapping and extra.detail == route.detail
    ]


def _input_of(route: Route, extra: Any) -> serializers.Serializer:
    return route.view.input_serializers.get(extra.__name__, rejected_writes.NoInput)()


def _send(world: Any, route: Route, payload: dict) -> Any:
    if route.detail:
        obj = _row(world, route.model.__name__)
        return _client(world, route).patch(route.url(world.workspace, obj.pk), payload, format='json')
    return _client(world, route).post(route.url(world.workspace), payload, format='json')


def _call(world: Any, route: Route, extra: Any, payload: dict) -> Any:
    pk = world.own[route.model.__name__].pk if extra.detail else None
    return world.client.post(f'{route.url(world.workspace, pk)}{extra.url_path}/', payload, format='json')


def _refused_on(response: Any, field: str) -> None:
    assert response.status_code == 400, f'{response.status_code}: {response.content[:400]}'
    assert field in response.json(), response.json()


ROUTES = [pytest.param(route, id=f'{route}-{"change" if route.detail else "create"}') for route in _write_routes()]
ACTIONS = [pytest.param(route, extra, id=f'{route}-{extra.url_path}') for route, extra in _actions()]


def test_the_walk_found_routes_and_actions():
    assert all(_has_a_row(p.values[0].model.__name__) for p in ROUTES)
    assert all(is_shared(route_for(name).model) for name in SHARED_ROWS)
    assert len(ROUTES) > 60
    assert len(ACTIONS) > 12


# ---------------------------------------------------------------------------
# unknown and read-only fields
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('route', ROUTES)
def test_an_unknown_field_is_refused(world, route):
    rows = route.model._base_manager.count() if not route.detail else None

    _refused_on(_send(world, route, {'no_such_field': 1}), 'no_such_field')

    assert rows is None or route.model._base_manager.count() == rows


@pytest.mark.parametrize('route, extra', ACTIONS)
def test_an_action_refuses_an_unknown_field(world, route, extra):
    _refused_on(_call(world, route, extra, {'no_such_field': 1}), 'no_such_field')


def test_the_scan_refuses_an_unknown_field(world):
    url = f'/koalixcrm_stock/api/v1/{world.workspace.pk}/scan/resolve/'

    _refused_on(world.client.post(url, {'code': 'x', 'no_such_field': 1}, format='json'), 'no_such_field')
    _refused_on(world.client.post(url, {}, format='json'), 'code')


@pytest.mark.parametrize('route', ROUTES)
def test_a_read_only_field_is_refused_with_another_value(world, route):
    read_only = [name for name, field in _serializer(route).fields.items()
                 if field.read_only and name not in ('workspace', 'scope')]
    for name in read_only:
        _refused_on(_send(world, route, {name: 'another value'}), name)


@pytest.mark.parametrize('route', [p for p in ROUTES if p.values[0].detail])
def test_a_read_only_field_is_accepted_with_its_stored_value(world, route):
    client = _client(world, route)
    url = route.url(world.workspace, _row(world, route.model.__name__).pk)
    shown = client.get(url).json()
    sent = {name: shown[name] for name, field in _serializer(route).fields.items() if field.read_only}

    response = client.patch(url, sent, format='json')

    errors = response.json() if response.status_code == 400 else {}
    assert response.status_code < 500 and not set(errors) & set(sent), errors


# ---------------------------------------------------------------------------
# references into nothing
# ---------------------------------------------------------------------------

def _reference_values(serializer: serializers.Serializer) -> list[tuple[str, Any]]:
    """``(field, value that refers to no row)`` for every writable relation."""
    found = []
    for name, field in serializer.fields.items():
        if field.read_only or name in ('workspace', 'scope'):
            continue
        if isinstance(field, serializers.ManyRelatedField):
            found.append((name, [NOWHERE]))
        elif isinstance(field, serializers.RelatedField):
            found.append((name, NOWHERE))
        elif isinstance(field, serializers.ListSerializer):
            found += [(name, [{child: value}]) for child, value in _reference_values(field.child)]
        elif isinstance(field, serializers.ModelSerializer):
            found.append((name, {'id': NOWHERE}))
    return found


@pytest.mark.parametrize('route', ROUTES)
def test_an_unknown_reference_is_refused(world, route):
    references = _reference_values(_serializer(route))
    # A new row is otherwise complete, so that the reference is what is refused.
    base = {} if route.detail or not references else _copy_of(world, route)[0]
    base.pop('product_type_identifier', None)
    for name, value in references:
        _refused_on(_send(world, route, {**base, name: value}), name)


@pytest.mark.parametrize('route, extra', ACTIONS)
def test_an_action_refuses_an_unknown_reference(world, route, extra):
    for name, value in _reference_values(_input_of(route, extra)):
        _refused_on(_call(world, route, extra, {name: value}), name)


#: ``(model of the row, field of the type, field of the id)``
GENERIC = [
    ('ProductAttributeReference', 'content_type', 'object_id'),
    ('StockReservation', 'document_type', 'document_id'),
    ('RentalAssignment', 'document_type', 'document_id'),
    ('ProductionOrder', 'document_type', 'document_id'),
]


@pytest.mark.parametrize('model, type_field, id_field', GENERIC, ids=[case[0] for case in GENERIC])
def test_an_unknown_generic_reference_is_refused(world, model, type_field, id_field):
    route = route_for(model)
    kind = ContentType.objects.get_for_model(type(world.own['CommercialDocument'])).pk

    _refused_on(_send(world, route, {type_field: kind, id_field: NOWHERE}), id_field)


# ---------------------------------------------------------------------------
# unique values
# ---------------------------------------------------------------------------

def _unique_keys(obj: Any) -> list[list[str]]:
    """The unique keys of the model that the row fills completely."""
    model = type(obj)
    keys = [[field.name] for field in model._meta.fields if field.unique and not field.primary_key]
    keys += [list(c.fields) for c in model._meta.constraints if isinstance(c, UniqueConstraint)]
    return [key for key in keys
            if all(getattr(obj, model._meta.get_field(name).attname) is not None for name in key)]


def _copy_of(world: Any, route: Route) -> tuple[dict, set[str]]:
    """The writable values of the own row, and the fields of its unique keys
    that a client can set."""
    obj = _row(world, route.model.__name__)
    detail = route_for(route.model.__name__)
    shown = _client(world, route).get(detail.url(world.workspace, obj.pk)).json()
    writable = {name for name, field in _serializer(route).fields.items() if not field.read_only}
    keys = {name for key in _unique_keys(obj) for name in key} & writable
    return {name: shown[name] for name in writable if name in shown and shown[name] is not None}, keys


def _has_a_row(model: str) -> bool:
    return model in SHARED_ROWS or has_builder(model)


CREATE_ROUTES = [p for p in ROUTES if not p.values[0].detail and p.values[0].resource != 'stock-movements']


@pytest.mark.parametrize('route', CREATE_ROUTES)
def test_a_second_row_with_the_same_unique_values_is_refused(world, route):
    payload, keys = _copy_of(world, route)
    rows = route.model._base_manager.count()

    response = _client(world, route).post(route.url(world.workspace), payload, format='json')

    assert response.status_code < 500, response.content[:400]
    if keys:
        assert response.status_code == 400, f'{response.status_code}: {response.content[:400]}'
        assert set(response.json()) & keys, response.json()
        assert route.model._base_manager.count() == rows


@pytest.mark.parametrize('model, field', [
    ('ProductVariant', 'sku'), ('Location', 'code'), ('Batch', 'batch_number'), ('SerialUnit', 'serial_number'),
    ('PriceList', 'name'), ('UnitOfMeasureConversion', 'to_unit'),
])
def test_a_duplicate_that_only_the_database_sees_is_refused(world, monkeypatch, model, field):
    """A parallel request wrote the same value between the check and the write."""
    route = route_for(model, detail=False)
    payload, _keys = _copy_of(world, route)
    real = rejected_writes.violations
    calls = []

    def blind_once(row, client_fields):
        calls.append(row)
        return {} if len(calls) == 1 else real(row, client_fields)

    monkeypatch.setattr(rejected_writes, 'violations', blind_once)
    rows = route.model._base_manager.count()

    _refused_on(world.client.post(route.url(world.workspace), payload, format='json'), field)

    assert len(calls) == 2
    assert route.model._base_manager.count() == rows
