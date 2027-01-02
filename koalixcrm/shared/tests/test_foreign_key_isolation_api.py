# -*- coding: utf-8 -*-
"""No REST route of one workspace reaches, takes over or links to rows of another.

The routes and their relation fields are read from the URL configuration and
the serializers, so a view set added later is covered without being listed here.

The caller is a member of workspace A only and holds every model permission, so
a refusal can only come from the separation of workspaces.
"""
from __future__ import annotations

from typing import Any

import pytest
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.reporting.tests.factories.agreement_status_factory import AgreedAgreementStatusFactory
from koalixcrm.reporting.tests.factories.agreement_type_factory import StandardAgreementTypeFactory
from koalixcrm.reporting.tests.factories.estimation_status_factory import StartedEstimationStatusFactory
from koalixcrm.reporting.tests.factories.reporting_period_status_factory import ReportingReportingPeriodStatusFactory
from koalixcrm.reporting.tests.factories.task_status_factory import StartedTaskStatusFactory
from koalixcrm.shared.tests.tenant_objects import (
    Route,
    Tenant,
    api_client,
    exists,
    has_builder,
    make_member,
    make_workspace,
    route_for,
    stored,
    tenant_routes,
    workspace_routes,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('all_role_rights')]


@pytest.fixture
def world(db):
    """Workspace A with its member, workspace B with rows of its own."""

    class World:
        workspace_a = make_workspace('Workspace A')
        workspace_b = make_workspace('Workspace B')
        own = Tenant(workspace_a, 'own')
        #: A second set of rows in A, to point at from the rows of ``own``.
        other_own = Tenant(workspace_a, 'own2')
        foreign = Tenant(workspace_b, 'foreign')
        caller = make_member(workspace_a)
        client = api_client(caller)

    return World


def _body(response: Response) -> str:
    return response.content.decode(errors='replace')[:400]


def _errors(response: Response) -> dict:
    if response.status_code != 400:
        return {}
    return response.json()


# ---------------------------------------------------------------------------
# reading, changing and deleting a foreign row
# ---------------------------------------------------------------------------

def _has_workspace_field(model: Any) -> bool:
    return any(field.name == 'workspace' for field in model._meta.fields)


def _resources() -> list:
    """The list and, where there is one, the detail route of every tenant resource."""
    found: dict[str, dict[bool, Route]] = {}
    for detail in (False, True):
        for route in tenant_routes(detail):
            found.setdefault(str(route), {})[detail] = route
    return [pytest.param(routes, id=name) for name, routes in found.items()]


@pytest.mark.parametrize('routes', _resources())
def test_foreign_rows_are_out_of_reach(world, routes: dict[bool, Route]):
    listing, detail = routes.get(False), routes.get(True)
    any_route = listing or detail
    name = any_route.model.__name__
    foreign = world.foreign[name]
    failures = []

    if listing is not None:
        response = world.client.get(listing.url(world.workspace_a)) if 'get' in listing.methods else None
        if response is None or response.status_code != 200 or response.json()['results'] != []:
            failures.append(f'list shows foreign rows or cannot be read: {response and _body(response)}')

    if detail is not None:
        methods = detail.methods & {'get', 'put', 'patch', 'delete'} & set(detail.view.http_method_names)
        # The movement log refuses every change with 405, whosever row it is.
        if detail.resource == 'stock-movements':
            methods &= {'get'}
        url = detail.url(world.workspace_a, foreign.pk)
        answers = {m: getattr(world.client, m)(url, {}, format='json').status_code for m in sorted(methods)}
        if not answers or set(answers.values()) != {404}:
            failures.append(f'foreign row answers {answers}')
        if not exists(foreign):
            failures.append('foreign row is gone')

        if 'patch' in methods and _has_workspace_field(detail.model):
            own = world.own[name]
            response = world.client.patch(
                detail.url(world.workspace_a, own.pk), {'workspace': world.workspace_b.pk}, format='json')
            if stored(own).workspace_id != world.workspace_a.pk:
                failures.append(f'own row moved, answer {response.status_code}')

    assert not failures, failures


# ---------------------------------------------------------------------------
# foreign ids in relation fields
# ---------------------------------------------------------------------------

def _write_route(route: Route) -> bool:
    """The route through which an existing row, or else a new one, is written."""
    if route.detail:
        return 'patch' in route.methods and route.resource != 'stock-movements'
    # Resources without PATCH are written by POST only.
    return route.resource in ('stock-movements', 'commercial-document-media')


#: Fields that may only be set together with a change of another one.
COMPANIONS = {
    # A medium belongs to exactly one of product and variant.
    ('product-media', 'variant'): {'product': None},
}


def _relation_fields(route: Route) -> list[tuple[str, str]]:
    """``(field, target model)`` of every writable relation to workspace data."""
    view = route.view()
    view.action = 'partial_update' if route.detail else 'create'
    view.request, view.kwargs, view.format_kwarg = None, {}, None
    found = []
    for name, field in view.get_serializer_class()().fields.items():
        if field.read_only or name == 'workspace':
            continue
        if isinstance(field, serializers.ManyRelatedField):
            field = field.child_relation
        if not isinstance(field, serializers.RelatedField) or field.queryset is None:
            continue
        target = field.queryset.model
        if _has_workspace_field(target):
            found.append((name, target.__name__))
    return found


RELATIONS = [
    pytest.param(route, name, target, id=f'{route}-{name}')
    for route in workspace_routes()
    if _write_route(route) and route.resource != 'stock-movements'
    for name, target in _relation_fields(route)
]


def test_the_walk_found_the_relations():
    """A guard for the walk itself: an empty table would test nothing."""
    assert len(RELATIONS) > 80


#: Own targets that a rule of the resource refuses for the row used here.
REFUSED_BY_A_RULE = {
    ('commercial-document-positions', 'variant'),
    ('product-variants', 'product'),
    ('product-supplies', 'supplier'),
    ('bills-of-materials', 'product'),
    ('bom-items', 'default_component_variant'),
    ('service-profiles', 'product'),
    ('rental-assignments', 'reservation'),
}


@pytest.mark.parametrize('route, field, target', RELATIONS)
def test_foreign_pk_is_rejected_on_its_field(world, route: Route, field: str, target: str):
    own_target = world.other_own[target]
    foreign_target = world.foreign[target]
    if route.detail:
        obj = world.own[route.model.__name__]
        url, write = route.url(world.workspace_a, obj.pk), world.client.patch
        payload = COMPANIONS.get((route.resource, field), {})
    else:
        obj = None
        url, write, payload = route.url(world.workspace_a), world.client.post, {}

    control = write(url, {**payload, field: own_target.pk}, format='json')
    refusal = str(_errors(control).get(field, ''))
    assert not refusal or (route.resource, field) in REFUSED_BY_A_RULE, \
        f'broken test, own target refused: {_body(control)}'
    assert 'does not exist' not in refusal, _body(control)

    rows = route.model._base_manager.count()
    response = write(url, {**payload, field: foreign_target.pk}, format='json')

    assert response.status_code == 400, f'{response.status_code}: {_body(response)}'
    assert field in response.json()
    assert route.model._base_manager.count() == rows
    if obj is not None:
        attname = route.model._meta.get_field(field).attname
        assert getattr(stored(obj), attname) != foreign_target.pk


# ---------------------------------------------------------------------------
# relations written as nested objects ({"id": ...})
# ---------------------------------------------------------------------------

def _ref(obj: Any) -> dict[str, Any]:
    return {'id': obj.pk}


def _task_payload(t: dict) -> dict:
    return {'title': 'new', 'description': 'd', 'last_status_change': '2020-01-01',
            'project': _ref(t['Project']), 'status': _ref(StartedTaskStatusFactory())}


def _period_payload(t: dict) -> dict:
    return {'title': 'new', 'begin': '2050-01-01', 'end': '2050-02-01',
            'project': _ref(t['Project']), 'status': _ref(ReportingReportingPeriodStatusFactory())}


def _work_payload(t: dict) -> dict:
    return {'human_resource': _ref(t['HumanResource']), 'reporting_period': _ref(t['ReportingPeriod']),
            'task': _ref(t['Task']), 'date': '2019-05-01', 'worked_hours': '1.00',
            'short_description': 's', 'description': 'd'}


def _estimation_payload(t: dict) -> dict:
    return {'task': _ref(t['Task']), 'resource': _ref(t['Resource']), 'amount': '1.00',
            'date_from': '2019-05-01', 'date_until': '2019-06-01',
            'status': _ref(StartedEstimationStatusFactory()), 'reporting_period': t['ReportingPeriod'].pk}


def _agreement_payload(t: dict) -> dict:
    unit = StandardUnitFactory()
    return {'task': _ref(t['Task']), 'resource': _ref(t['Resource']), 'costs': _ref(t['ResourcePrice']),
            'unit': {'id': unit.pk, 'description': unit.description, 'short_name': unit.short_name},
            'type': _ref(StandardAgreementTypeFactory()), 'status': _ref(AgreedAgreementStatusFactory()),
            'amount': '1.00', 'date_from': '2019-05-01', 'date_until': '2019-06-01'}


def _human_resource_payload(t: dict) -> dict:
    resource = t['HumanResource']
    return {'user': _ref(t['UserExtension']), 'resource_manager': _ref(t['ResourceManager']),
            'resource_type': _ref(resource.resource_type)}


NESTED = [
    ('Task', _task_payload, 'project', 'Project'),
    ('ReportingPeriod', _period_payload, 'project', 'Project'),
    ('Work', _work_payload, 'human_resource', 'HumanResource'),
    ('Work', _work_payload, 'reporting_period', 'ReportingPeriod'),
    ('Work', _work_payload, 'task', 'Task'),
    ('Estimation', _estimation_payload, 'task', 'Task'),
    ('Estimation', _estimation_payload, 'resource', 'Resource'),
    ('Agreement', _agreement_payload, 'task', 'Task'),
    ('Agreement', _agreement_payload, 'resource', 'Resource'),
    ('Agreement', _agreement_payload, 'costs', 'ResourcePrice'),
    ('HumanResource', _human_resource_payload, 'user', 'UserExtension'),
    ('HumanResource', _human_resource_payload, 'resource_manager', 'ResourceManager'),
]


class _Overlay(dict):
    """The rows of one tenant, with single ones taken from another."""

    def __init__(self, base: Tenant, replaced: dict[str, Any]) -> None:
        super().__init__(replaced)
        self.base = base

    def __missing__(self, key: str) -> Any:
        return self.base[key]


@pytest.mark.parametrize(
    'model, payload, field, target', NESTED, ids=[f'{case[0]}-{case[2]}' for case in NESTED])
def test_foreign_nested_reference_is_rejected(world, model, payload, field, target):
    route = route_for(model, detail=False)
    url = route.url(world.workspace_a)

    control = world.client.post(url, payload(world.own), format='json')
    assert control.status_code == 201, f'broken test: {control.status_code} {_body(control)}'

    foreign_payload = payload(world.own)
    foreign_payload[field] = payload(_Overlay(world.own, {target: world.foreign[target]}))[field]
    rows = route.model._base_manager.count()
    response = world.client.post(url, foreign_payload, format='json')

    assert response.status_code == 400, f'{response.status_code}: {_body(response)}'
    assert field in response.json()
    assert route.model._base_manager.count() == rows


# ---------------------------------------------------------------------------
# generic (content type + id) references
# ---------------------------------------------------------------------------

#: ``(model of the row, field of the type, field of the id, model referred to)``
GENERIC = [
    ('StockReservation', 'document_type', 'document_id', 'CommercialDocument'),
    ('RentalAssignment', 'document_type', 'document_id', 'CommercialDocument'),
    ('ProductionOrder', 'document_type', 'document_id', 'CommercialDocument'),
    ('GenericProjectLink', 'content_type', 'object_id', 'Task'),
    ('GenericTaskLink', 'content_type', 'object_id', 'Project'),
]


@pytest.mark.parametrize('model, type_field, id_field, target', GENERIC, ids=[case[0] for case in GENERIC])
def test_generic_reference_to_a_foreign_row_is_rejected(world, model, type_field, id_field, target):
    assert has_builder(target)
    obj = world.own[model]
    url = route_for(model).url(world.workspace_a, obj.pk)

    def payload(row: Any) -> dict:
        return {type_field: ContentType.objects.get_for_model(row).pk, id_field: row.pk}

    control = world.client.patch(url, payload(world.other_own[target]), format='json')
    assert control.status_code == 200, f'broken test: {control.status_code} {_body(control)}'

    foreign_row = world.foreign[target]
    response = world.client.patch(url, payload(foreign_row), format='json')

    assert response.status_code == 400, f'{response.status_code}: {_body(response)}'
    assert getattr(stored(obj), id_field) != foreign_row.pk


# ---------------------------------------------------------------------------
# the creator of a goods receipt
# ---------------------------------------------------------------------------

def _receipt_payload(world) -> dict:
    return {'supplier_party': world.own['Party'].pk, 'received_at': timezone.now().isoformat()}


def test_goods_receipt_created_by_is_caller(world):
    route = route_for('GoodsReceipt', detail=False)

    response = world.client.post(route.url(world.workspace_a), _receipt_payload(world), format='json')

    assert response.status_code == 201, _body(response)
    assert route.model._base_manager.get(pk=response.json()['id']).created_by_id == world.caller.pk


def test_goods_receipt_created_by_cannot_be_claimed(world):
    route = route_for('GoodsReceipt', detail=False)
    rows = route.model._base_manager.count()
    payload = {**_receipt_payload(world), 'created_by': world.foreign.user().pk}

    response = world.client.post(route.url(world.workspace_a), payload, format='json')

    assert response.status_code == 400, _body(response)
    assert 'created_by' in response.json()
    assert route.model._base_manager.count() == rows


def test_goods_receipt_created_by_cannot_be_changed(world):
    receipt = world.own['GoodsReceipt']
    url = route_for('GoodsReceipt').url(world.workspace_a, receipt.pk)

    world.client.patch(url, {'created_by': world.foreign.user().pk}, format='json')

    assert stored(receipt).created_by_id is None
