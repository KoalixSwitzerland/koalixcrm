# -*- coding: utf-8 -*-
"""REQ-0028 AC-15: only a group whose name fits the workspace can hold a role in it."""
from __future__ import annotations

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import Group, Permission, User
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.urls import reverse

from koalixcrm.core.models.access import Role, RoleInWorkspace
from koalixcrm.core.models.oidc_tenant import OidcTenant
from koalixcrm.core.models.workspace import Workspace

pytestmark = pytest.mark.django_db


@pytest.fixture
def tenant():
    return OidcTenant.objects.create(alias='acme', issuer='https://idp.example.test/realms/acme')


@pytest.fixture
def other_tenant():
    return OidcTenant.objects.create(alias='other', issuer='https://idp.example.test/realms/other')


@pytest.fixture
def workspace(tenant):
    return Workspace.objects.create(name='Bound', oidc_tenant=tenant)


@pytest.fixture
def unbound():
    return Workspace.objects.create(name='Unbound')


def _name(pattern, workspace, unbound):
    return pattern.format(own=workspace.pk, foreign=unbound.pk)


VALID = ['koalixcrm:{own}:admin', 'koalixcrm:{own}:Lager: Bern', 'oidc:acme:sales', 'oidc:acme:/company/sales']
INVALID = [
    'admin',
    'demo:viewer',
    'Koalixcrm:{own}:admin',
    'koalixcrm:admin',
    'koalixcrm:{own}',
    'koalixcrm:{own}: ',
    'koalixcrm:0{own}:admin',
    'koalixcrm:{foreign}:admin',
    'koalixcrm:Bound:admin',
    'oidc:other:sales',
    'oidc:acme',
    'oidc:acme:',
    'oidc:sales',
    'secure:koalixcrm-microservices',
]


@pytest.mark.parametrize('pattern', VALID)
def test_fitting_group_holds_a_role(workspace, unbound, pattern):
    group = Group.objects.create(name=_name(pattern, workspace, unbound))

    RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.VIEWER)

    assert workspace.group_role_assignments.count() == 1


WRITES = {
    'save': lambda grant: grant.save(),
    'full_clean': lambda grant: grant.full_clean(),
    'bulk_create': lambda grant: RoleInWorkspace.objects.bulk_create([grant]),
    'queryset_bulk_create': lambda grant: RoleInWorkspace.objects.all().bulk_create([grant]),
    'async_bulk_create': lambda grant: async_to_sync(RoleInWorkspace.objects.abulk_create)([grant]),
}


@pytest.mark.parametrize('write', WRITES.values(), ids=WRITES)
@pytest.mark.parametrize('pattern', INVALID)
def test_other_groups_are_refused(workspace, unbound, pattern, write):
    group = Group.objects.create(name=_name(pattern, workspace, unbound))
    grant = RoleInWorkspace(group=group, workspace=workspace, role=Role.VIEWER)

    with pytest.raises(ValidationError):
        write(grant)

    assert not RoleInWorkspace.objects.exists()


def test_workspace_without_a_tenant_takes_no_oidc_group(unbound, tenant):
    group = Group.objects.create(name='oidc:acme:sales')

    with pytest.raises(ValidationError, match='not bound to this tenant'):
        RoleInWorkspace.objects.create(group=group, workspace=unbound, role=Role.VIEWER)


def test_role_cannot_be_moved_to_another_workspace(workspace, unbound):
    group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:admin')
    grant = RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.ADMIN)
    grant.workspace = unbound

    with pytest.raises(ValidationError, match='does not belong to the workspace'):
        grant.save()


def test_group_with_a_role_keeps_a_fitting_name(workspace, unbound):
    group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:admin')
    RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.ADMIN)

    for name in ('admin', f'koalixcrm:{unbound.pk}:admin'):
        group.name = name
        with pytest.raises(ValidationError):
            group.save()

    group.name = f'koalixcrm:{workspace.pk}:Leitung'
    group.save()
    group.refresh_from_db()
    assert group.name == f'koalixcrm:{workspace.pk}:Leitung'


def test_group_without_a_role_may_have_any_name():
    group = Group.objects.create(name='catalog-data-editors')
    group.name = 'editors'
    group.save()

    assert Group.objects.filter(name='editors').exists()


def test_alias_has_no_colon(tenant):
    tenant.alias = 'acme:sales'

    with pytest.raises(ValidationError) as error:
        tenant.full_clean()

    assert set(error.value.error_dict) == {'alias'}


def test_tenant_and_alias_stay_while_oidc_groups_hold_roles(workspace, tenant):
    group = Group.objects.create(name='oidc:acme:sales')
    RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.VIEWER)

    workspace.oidc_tenant = None
    with pytest.raises(ValidationError):
        workspace.save()

    tenant.alias = 'renamed'
    with pytest.raises(ValidationError):
        tenant.save()

    assert Workspace.objects.get(pk=workspace.pk).oidc_tenant.alias == 'acme'


def test_tenant_in_use_cannot_be_deleted(workspace, tenant):
    with pytest.raises(ProtectedError):
        tenant.delete()


# ---------------------------------------------------------------------------
# the admin shows the reason next to the field
# ---------------------------------------------------------------------------

def _refused(response, field):
    assert response.status_code == 200
    return ' '.join(response.context['adminform'].form.errors[field])


def test_admin_refuses_a_role_and_names_the_expected_group(admin_client, workspace):
    group = Group.objects.create(name='demo:viewer')

    response = admin_client.post(
        reverse('admin:core_roleinworkspace_add'),
        {'group': group.pk, 'workspace': workspace.pk, 'role': Role.VIEWER},
    )

    assert f'koalixcrm:{workspace.pk}:' in _refused(response, 'group')
    assert not RoleInWorkspace.objects.exists()


def test_admin_refuses_to_rename_a_group_with_a_role(admin_client, workspace):
    group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:admin')
    RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.ADMIN)
    url = reverse('admin:auth_group_change', args=[group.pk])
    permission = Permission.objects.first()

    assert _refused(admin_client.post(url, {'name': 'admin'}), 'name')
    assert admin_client.post(url, {'name': group.name, 'permissions': [permission.pk]}).status_code == 302

    group.refresh_from_db()
    assert group.name == f'koalixcrm:{workspace.pk}:admin'
    assert list(group.permissions.all()) == [permission]


def test_refused_rename_does_not_name_a_foreign_workspace(client, workspace):
    group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:admin')
    RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.ADMIN)
    staff = User.objects.create_user(username='staff', password='pw', is_staff=True)
    staff.user_permissions.set(Permission.objects.filter(content_type__app_label='auth'))
    client.force_login(staff)

    message = _refused(client.post(reverse('admin:auth_group_change', args=[group.pk]), {'name': 'x'}), 'name')

    assert f'koalixcrm:{workspace.pk}:<name>' in message
    assert workspace.name not in message


@pytest.mark.parametrize('new_tenant', ['none', 'other'])
def test_admin_keeps_the_tenant_of_a_workspace_while_its_groups_hold_roles(
    admin_client, workspace, other_tenant, new_tenant
):
    group = Group.objects.create(name='oidc:acme:sales')
    grant = RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.VIEWER)
    url = reverse('admin:core_workspace_change', args=[workspace.pk])
    data = {'name': 'Bound', 'oidc_tenant': '' if new_tenant == 'none' else other_tenant.pk}

    assert _refused(admin_client.post(url, data), 'oidc_tenant')

    grant.delete()
    assert admin_client.post(url, data).status_code == 302


def test_admin_keeps_the_alias_of_a_tenant_while_its_groups_hold_roles(admin_client, workspace, tenant):
    group = Group.objects.create(name='oidc:acme:sales')
    grant = RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.VIEWER)
    url = reverse('admin:core_oidctenant_change', args=[tenant.pk])
    data = {'alias': 'renamed', 'issuer': tenant.issuer}

    assert _refused(admin_client.post(url, data), 'alias')
    assert admin_client.post(url, {**data, 'alias': 'acme', 'display_name': 'Acme'}).status_code == 302

    grant.delete()
    assert admin_client.post(url, data).status_code == 302


def test_admin_adds_workspaces_and_tenants(admin_client, tenant):
    for model, data in (
        ('workspace', {'name': 'New', 'oidc_tenant': tenant.pk}),
        ('oidctenant', {'alias': 'new', 'issuer': 'https://idp.example.test/realms/new'}),
    ):
        assert admin_client.post(reverse(f'admin:core_{model}_add'), data).status_code == 302

    assert Workspace.objects.get(name='New').oidc_tenant == tenant
    assert OidcTenant.objects.filter(alias='new').exists()
