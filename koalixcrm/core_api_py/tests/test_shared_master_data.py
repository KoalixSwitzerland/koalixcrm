# -*- coding: utf-8 -*-
"""Master data shared by all workspaces: everybody with the model right reads
it, only superusers create, change or delete it -- over REST and in the admin.

GLOBAL attribute definitions and groups are shared master data, too.
"""
from __future__ import annotations

from typing import Any, NamedTuple

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from koalixcrm.core.tests.factories.currency_factory import StandardCurrencyFactory
from koalixcrm.core.tests.factories.tax_factory import StandardTaxFactory
from koalixcrm.core.tests.factories.unit_factory import StandardUnitFactory
from koalixcrm.products.models.choices import AttributeDataType, AttributeScope
from koalixcrm.products.tests.factories.attribute_definition_factory import StandardAttributeDefinitionFactory
from koalixcrm.products.tests.factories.attribute_group_factory import StandardAttributeGroupFactory
from koalixcrm.products.tests.factories.classification_factory import (
    StandardClassificationFactory,
    StandardClassificationNodeFactory,
)
from koalixcrm.shared.tests.tenant_objects import api_client, exists, make_member, make_workspace, route_for, stored
from koalixcrm.stock.tests.factories.movement_reason_code_factory import StandardMovementReasonCodeFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('all_role_rights')]


class Shared(NamedTuple):
    factory: Any
    factory_kwargs: dict[str, Any]
    field: str
    create: dict[str, Any] | None


def _global_row(factory: Any, **kwargs: Any) -> Any:
    return factory(workspace=None, scope=AttributeScope.GLOBAL, **kwargs)


_SHARED: dict[str, Shared] = {
    'Currency': Shared(StandardCurrencyFactory, {}, 'description',
                       {'description': 'Created', 'short_name': 'CRT', 'rounding': '0.01'}),
    'Tax': Shared(StandardTaxFactory, {}, 'name', {'name': 'Created', 'tax_rate': '2.5'}),
    'Unit': Shared(StandardUnitFactory, {}, 'description',
                   {'description': 'Created', 'short_name': 'crt', 'is_a_fraction_of': None,
                    'fraction_factor_to_next_higher_unit': None}),
    'Classification': Shared(StandardClassificationFactory, {}, 'name', {'code': 'created', 'name': 'Created'}),
    'ClassificationNode': Shared(StandardClassificationNodeFactory, {}, 'name',
                                 {'code': 'created', 'name': 'Created', 'level': 1}),
    'MovementReasonCode': Shared(StandardMovementReasonCodeFactory, {}, 'label_en',
                                 {'code': 'CREATED', 'label_de': 'Neu', 'label_en': 'Created',
                                  'applies_to_business_steps': []}),
    # Creating through the attribute routes yields an own row, never a GLOBAL
    # one (see products/tests/test_workspace_isolation_api.py).
    'AttributeDefinition': Shared(
        _global_row, {'factory': StandardAttributeDefinitionFactory, 'key': 'shared', 'group': None,
                      'data_type': AttributeDataType.STRING, 'enum_values': []}, 'label', None),
    'AttributeGroup': Shared(
        _global_row, {'factory': StandardAttributeGroupFactory, 'key': 'shared', 'name': 'Shared'}, 'name', None),
}
_CREATABLE = sorted(name for name, shared in _SHARED.items() if shared.create is not None)


def _row(name: str) -> Any:
    shared = _SHARED[name]
    kwargs = dict(shared.factory_kwargs)
    if shared.factory is _global_row:
        return _global_row(kwargs.pop('factory'), **kwargs)
    return shared.factory(**kwargs)


def _create_payload(name: str) -> dict[str, Any]:
    payload = dict(_SHARED[name].create)
    if name == 'ClassificationNode':
        payload['classification'] = StandardClassificationFactory().pk
    return payload


def _change_payload(name: str) -> dict[str, Any]:
    """The field to change. Tax and Unit get all their fields, because their
    serializers do not take a partial PATCH."""
    payload: dict[str, Any] = {_SHARED[name].field: 'changed'}
    if name == 'Tax':
        payload['tax_rate'] = '7.7'
    if name == 'Unit':
        payload.update(short_name='kg', is_a_fraction_of=None, fraction_factor_to_next_higher_unit=None)
    return payload


def _model(name: str) -> Any:
    return route_for(name).model


@pytest.fixture
def workspace(db):
    return make_workspace('Workspace A')


@pytest.fixture
def member(workspace):
    return api_client(make_member(workspace))


@pytest.fixture
def superuser(db):
    return api_client(User.objects.create_superuser('root', 'root@example.com', 'x'))


# ---------------------------------------------------------------------------
# REST
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('name', sorted(_SHARED))
def test_member_may_read(workspace, member, name):
    row = _row(name)

    assert member.get(route_for(name, detail=False).url(workspace)).status_code == 200
    assert member.get(route_for(name).url(workspace, row.pk)).status_code == 200


@pytest.mark.parametrize('name', _CREATABLE)
def test_member_may_not_create(workspace, member, name):
    payload = _create_payload(name)
    before = _model(name)._base_manager.count()

    response = member.post(route_for(name, detail=False).url(workspace), payload, format='json')

    assert response.status_code == 403, f'{response.status_code}: {response.content[:300]}'
    assert _model(name)._base_manager.count() == before


@pytest.mark.parametrize('name', sorted(_SHARED))
def test_member_may_not_change(workspace, member, name):
    row = _row(name)
    field = _SHARED[name].field

    response = member.patch(route_for(name).url(workspace, row.pk), _change_payload(name), format='json')

    assert response.status_code == 403, f'{response.status_code}: {response.content[:300]}'
    assert getattr(stored(row), field) == getattr(row, field)


@pytest.mark.parametrize('name', sorted(_SHARED))
def test_member_may_not_delete(workspace, member, name):
    row = _row(name)

    response = member.delete(route_for(name).url(workspace, row.pk))

    assert response.status_code == 403, f'{response.status_code}: {response.content[:300]}'
    assert exists(row)


@pytest.mark.parametrize('name', sorted(_SHARED))
def test_superuser_may_change_and_delete(workspace, superuser, name):
    row = _row(name)
    field = _SHARED[name].field
    url = route_for(name).url(workspace, row.pk)

    assert superuser.patch(url, _change_payload(name), format='json').status_code == 200
    assert getattr(stored(row), field) == 'changed'
    assert superuser.delete(url).status_code == 204
    assert not exists(row)


@pytest.mark.parametrize('name', _CREATABLE)
def test_superuser_may_create(workspace, superuser, name):
    response = superuser.post(
        route_for(name, detail=False).url(workspace), _create_payload(name), format='json')

    assert response.status_code == 201, f'{response.status_code}: {response.content[:300]}'


# ---------------------------------------------------------------------------
# admin
# ---------------------------------------------------------------------------

def _admin_url(name: str, view: str, *args: Any) -> str:
    options = _model(name)._meta
    return reverse(f'admin:{options.app_label}_{options.model_name}_{view}', args=args)


@pytest.fixture
def staff_client(client, workspace):
    client.force_login(make_member(workspace, username='staff', is_staff=True))
    return client


@pytest.mark.parametrize('name', _CREATABLE)
def test_admin_staff_may_not_add(staff_client, name):
    assert staff_client.get(_admin_url(name, 'add')).status_code == 403


@pytest.mark.parametrize('name', sorted(_SHARED))
def test_admin_staff_may_not_change(staff_client, name):
    row = _row(name)

    response = staff_client.post(_admin_url(name, 'change', row.pk), {_SHARED[name].field: 'changed'})

    # 302: the admin's answer for a row it does not offer to this user.
    assert response.status_code in (302, 403), response.status_code
    assert getattr(stored(row), _SHARED[name].field) == getattr(row, _SHARED[name].field)


@pytest.mark.parametrize('name', sorted(_SHARED))
def test_admin_staff_may_not_delete(staff_client, name):
    row = _row(name)

    response = staff_client.post(_admin_url(name, 'delete', row.pk), {'post': 'yes'})

    assert exists(row), f'deleted, answer {response.status_code}'


@pytest.mark.parametrize('name', sorted(_SHARED))
def test_admin_superuser_may_delete(admin_client, name):
    row = _row(name)

    admin_client.post(_admin_url(name, 'delete', row.pk), {'post': 'yes'})

    assert not exists(row)


def test_global_definition_takes_a_global_group_only(workspace, superuser):
    definition = StandardAttributeDefinitionFactory(
        workspace=None, scope=AttributeScope.GLOBAL, key='rest-shared', group=None)
    own = StandardAttributeGroupFactory(workspace=workspace, key='rest-own')
    shared = StandardAttributeGroupFactory(workspace=None, scope=AttributeScope.GLOBAL, key='rest-global')
    url = f'/koalixcrm_products/api/v1/{workspace.pk}/attribute-definitions/{definition.pk}/'

    refused = superuser.patch(url, {'group': own.pk}, format='json')
    accepted = superuser.patch(url, {'group': shared.pk}, format='json')

    assert (refused.status_code, list(refused.json())) == (400, ['group'])
    assert accepted.status_code == 200
