# -*- coding: utf-8 -*-
"""The REST lists offer no way to ask about related rows."""
from __future__ import annotations

import pytest

from koalixcrm.core.models.access import Role
from koalixcrm.shared.tests.tenant_objects import Tenant, api_client, make_workspace, role_user

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize('parameter', [
    'project_manager__password__startswith=zzz',
    'tasks__agreement__costs__price__gte=999999',
    'search=zzz',
    'ordering=project_manager__password',
])
def test_rest_ignores_lookups_over_relations(parameter):
    tenant = Tenant(make_workspace('A'), 'a')
    tenant['Project']
    client = api_client(role_user(tenant.workspace, Role.EMPLOYEE))
    url = f'/koalixcrm_reporting/api/v1/{tenant.workspace.pk}/projects/'

    plain = client.get(url)
    asked = client.get(f'{url}?{parameter}')

    assert asked.status_code == 200, asked.content
    assert asked.json()['results'] == plain.json()['results']
