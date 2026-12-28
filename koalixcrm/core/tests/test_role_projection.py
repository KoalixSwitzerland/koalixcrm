# -*- coding: utf-8 -*-
"""The permissions of a group with a role follow from its roles, and from nothing else."""
from __future__ import annotations

import importlib
import logging
from io import StringIO
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.contrib.auth.models import Group, Permission, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.sql import emit_post_migrate_signal
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from koalixcrm.core import role_projection
from koalixcrm.core.models.access import Role, RoleInWorkspace
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.role_policy import permissions_for_role

pytestmark = pytest.mark.django_db


@pytest.fixture
def commit(django_capture_on_commit_callbacks):
    """Run what waits for the commit at the end of the block."""
    return lambda: django_capture_on_commit_callbacks(execute=True)


@pytest.fixture
def workspace(commit):
    with commit():
        return Workspace.objects.create(name='A')


def _held(group: Group) -> set[str]:
    return {
        f'{app_label}.{codename}'
        for app_label, codename in group.permissions.values_list('content_type__app_label', 'codename')
    }


def _rights(*roles: str) -> set[str]:
    return set().union(*(permissions_for_role(role) for role in roles))


def _group(workspace: Workspace, name: str) -> Group:
    return Group.objects.create(name=f'koalixcrm:{workspace.pk}:{name}')


def _role_group(workspace: Workspace, role: str) -> Group:
    return Group.objects.get(name=f'koalixcrm:{workspace.pk}:{role}')


def test_a_new_workspace_gets_a_group_per_role(workspace):
    groups = Group.objects.filter(name__startswith=f'koalixcrm:{workspace.pk}:')

    assert {group.name.rsplit(':', 1)[1] for group in groups} == set(Role.values)
    for group in groups:
        assert _held(group) == _rights(*group.workspace_roles.values_list('role', flat=True))
        assert not group.user_set.exists()


def test_a_role_that_has_a_group_gets_no_second_one(commit):
    with commit():
        workspace = Workspace.objects.create(name='B')
        own = _group(workspace, 'bosses')
        RoleInWorkspace.objects.create(group=own, workspace=workspace, role=Role.ADMIN)

    assert not Group.objects.filter(name=f'koalixcrm:{workspace.pk}:admin').exists()


def test_a_group_with_members_is_not_given_a_role(commit, caplog):
    pk = (Workspace.objects.order_by('pk').last().pk if Workspace.objects.exists() else 0) + 1
    group = Group.objects.create(name=f'koalixcrm:{pk}:viewer')
    user = User.objects.create_user(username='member')
    user.groups.add(group)

    with caplog.at_level(logging.WARNING), commit():
        Workspace.objects.create(pk=pk, name='C')

    assert not group.workspace_roles.exists()
    assert list(user.groups.all()) == [group]
    assert 'has members' in caplog.text


def test_saving_moving_and_deleting_a_role(workspace, commit):
    first, second = _group(workspace, 'first'), _group(workspace, 'second')

    with commit():
        grant = RoleInWorkspace.objects.create(group=first, workspace=workspace, role=Role.SALES)
    assert _held(first) == _rights(Role.SALES)

    with commit():
        grant.group = second
        grant.save()
    assert (_held(first), _held(second)) == (set(), _rights(Role.SALES))

    with commit():
        RoleInWorkspace.objects.create(group=second, workspace=workspace, role=Role.WAREHOUSE)
    assert _held(second) == _rights(Role.SALES, Role.WAREHOUSE)

    with commit():
        grant.delete()
    assert _held(second) == _rights(Role.WAREHOUSE)


def test_bulk_writes(workspace, commit):
    first, second = _group(workspace, 'first'), _group(workspace, 'second')

    with commit():
        RoleInWorkspace.objects.bulk_create([RoleInWorkspace(group=first, workspace=workspace, role=Role.SALES)])
    assert _held(first) == _rights(Role.SALES)

    with commit():
        RoleInWorkspace.objects.filter(group=first).update(role=Role.VIEWER)
    assert _held(first) == _rights(Role.VIEWER)

    with commit():
        RoleInWorkspace.objects.filter(group=first).update(group=second)
    assert (_held(first), _held(second)) == (set(), _rights(Role.VIEWER))

    with commit():
        RoleInWorkspace.objects.filter(group=second).delete()
    assert _held(second) == set()


def test_a_rolled_back_change_writes_nothing(workspace, commit):
    group = _group(workspace, 'first')

    with commit() as callbacks, pytest.raises(RuntimeError), transaction.atomic():
        RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.SALES)
        raise RuntimeError

    assert not callbacks
    assert _held(group) == set()


@pytest.mark.parametrize('name', ['koalixcrm:anything', 'oidc:acme:sales'])
def test_a_saved_group_with_a_prefix_loses_what_no_role_covers(name, commit):
    group = Group.objects.create(name='editors')
    group.permissions.add(Permission.objects.first())

    with commit():
        group.name = name
        group.save()

    assert _held(group) == set()


def test_after_migrate_every_group_is_set(workspace, caplog):
    group = _role_group(workspace, 'viewer')
    through = Group.permissions.through
    through.objects.filter(group=group).delete()
    through.objects.create(group=group, permission=Permission.objects.get(
        codename='add_user', content_type__app_label='auth'))
    plain = Group.objects.create(name='plain')
    plain.permissions.add(Permission.objects.first())

    with caplog.at_level(logging.WARNING):
        emit_post_migrate_signal(verbosity=0, interactive=False, db='default')

    assert _held(group) == _rights(Role.VIEWER)
    assert f'auth.add_user from the group {group.name}' in caplog.text
    assert plain.permissions.count() == 1


def test_command_and_dry_run(workspace):
    group = _role_group(workspace, 'viewer')
    through = Group.permissions.through
    through.objects.filter(group=group, permission__codename='view_contract').delete()
    through.objects.create(group=group, permission=Permission.objects.get(codename='add_contract'))
    before = set(through.objects.values_list('group_id', 'permission_id'))

    output = StringIO()
    call_command('project_group_permissions', '--dry-run', stdout=output)

    assert group.name in output.getvalue()
    assert '+ contract_object_management.view_contract' in output.getvalue()
    assert '- contract_object_management.add_contract' in output.getvalue()
    assert set(through.objects.values_list('group_id', 'permission_id')) == before

    call_command('project_group_permissions', stdout=StringIO())
    assert _held(group) == _rights(Role.VIEWER)

    again = StringIO()
    call_command('project_group_permissions', stdout=again)
    assert '0 group(s) changed' in again.getvalue()


@pytest.mark.parametrize('write', [
    lambda group, permission: group.permissions.add(permission),
    lambda group, permission: group.permissions.remove(group.permissions.first()),
    lambda group, permission: group.permissions.clear(),
    lambda group, permission: group.permissions.set([permission]),
    lambda group, permission: permission.group_set.add(group),
    lambda group, permission: group.permissions.first().group_set.remove(group),
    lambda group, permission: group.permissions.first().group_set.clear(),
], ids=['add', 'remove', 'clear', 'set', 'reverse add', 'reverse remove', 'reverse clear'])
def test_nothing_else_writes_the_permissions(workspace, write):
    group = _role_group(workspace, 'viewer')
    permission = Permission.objects.get(codename='add_contract')

    with pytest.raises(PermissionDenied), transaction.atomic():
        write(group, permission)

    assert _held(group) == _rights(Role.VIEWER)


def test_other_groups_take_permissions_by_hand():
    group = Group.objects.create(name='plain')
    group.permissions.add(Permission.objects.first())

    assert group.permissions.count() == 1


def test_the_group_form_locks_the_field(admin_client, workspace):
    group = _role_group(workspace, 'viewer')
    url = reverse('admin:auth_group_change', args=[group.pk])

    form = admin_client.get(url).context['adminform'].form
    assert form.fields['permissions'].disabled
    assert 'roles' in str(form.fields['permissions'].help_text)

    assert admin_client.post(url, {'name': group.name, 'permissions': []}).status_code == 302
    assert _held(group) == _rights(Role.VIEWER)


def test_the_group_form_takes_a_new_group_with_a_prefix(admin_client, workspace):
    response = admin_client.post(
        reverse('admin:auth_group_add'),
        {'name': f'koalixcrm:{workspace.pk}:new', 'permissions': [Permission.objects.first().pk]})

    assert response.status_code == 302
    assert not Group.objects.get(name=f'koalixcrm:{workspace.pk}:new').permissions.exists()


def test_migration_of_the_removed_roles(workspace):
    first, second = _group(workspace, 'first'), _group(workspace, 'second')
    # The old values are no choices any more, so they are written past the model.
    for group, values in ((first, ['editor', 'commenter', 'viewer']), (second, ['line_manager', 'sales'])):
        for value in values:
            with connection.cursor() as cursor:
                cursor.execute(
                    'INSERT INTO crm_roleinworkspace (group_id, workspace_id, role) VALUES (%s, %s, %s)',
                    [group.pk, workspace.pk, value])
    migration = importlib.import_module('koalixcrm.core.migrations.0014_role_values')

    migration.removed_roles_to_viewer(apps, SimpleNamespace(connection=connection))

    assert sorted(first.workspace_roles.values_list('role', flat=True)) == ['viewer']
    assert sorted(second.workspace_roles.values_list('role', flat=True)) == ['sales', 'viewer']



@pytest.mark.django_db
def test_a_queryset_update_checks_the_group_name():
    workspace, other = Workspace.objects.create(name='name A'), Workspace.objects.create(name='name B')
    group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:sales')
    row = RoleInWorkspace.objects.create(group=group, workspace=workspace, role=Role.SALES)
    rows = RoleInWorkspace.objects.filter(pk=row.pk)

    with pytest.raises(ValidationError):
        rows.update(workspace=other)
    rows.update(role=Role.VIEWER)

    row.refresh_from_db()
    assert (row.workspace_id, row.role) == (workspace.pk, Role.VIEWER)


@pytest.mark.parametrize('name', ['koalixcrm:1:old-sales', 'oidc:acme:sales'])
def test_renaming_a_group_removes_its_hand_given_permissions_at_once(commit, name):
    group = Group.objects.create(name='Sales 1.14')
    group.permissions.add(Permission.objects.get(codename='view_party'), Permission.objects.get(codename='view_user'))
    out = StringIO()
    call_command('project_group_permissions', '--dry-run', stdout=out)
    assert 'Sales 1.14' not in out.getvalue()

    with commit():
        group.name = name
        group.save()

    assert _held(group) == set()
    assert not group.workspace_roles.exists()


def test_the_group_form_warns_about_renaming():
    from koalixcrm.core.admin.group_admin import GroupForm

    help_text = str(GroupForm().fields['name'].help_text)

    assert 'koalixcrm:' in help_text and 'oidc:' in help_text
    assert 'removes' in help_text


def test_the_groups_are_locked_before_their_roles_are_read(commit, workspace, monkeypatch):
    """Otherwise two role changes at once can leave the permissions of the older roles."""
    group = _role_group(workspace, Role.SALES)
    # SQLite has no row locks: let the lock show up in the statement instead.
    monkeypatch.setattr(connection.features, 'has_select_for_update', True)
    monkeypatch.setattr(connection.ops, 'for_update_sql', lambda **kwargs: '/* locked */')

    with CaptureQueriesContext(connection) as queries:
        role_projection.project_groups([group.pk])

    statements = [query['sql'] for query in queries]
    lock = next(i for i, sql in enumerate(statements) if '/* locked */' in sql and 'auth_group' in sql)
    roles = next(i for i, sql in enumerate(statements) if sql.startswith('SELECT "crm_roleinworkspace"."role"'))
    assert lock < roles
