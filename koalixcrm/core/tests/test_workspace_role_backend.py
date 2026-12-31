# -*- coding: utf-8 -*-
"""The permissions of a role act in its workspace only."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from asgiref.sync import async_to_sync
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser, Group, Permission, User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from koalixcrm.contracts.tests.factories.contract_factory import StandardContractFactory
from koalixcrm.core import auth_backends
from koalixcrm.core.access import is_service_account
from koalixcrm.core.auth_backends import BACKEND
from koalixcrm.core.checks import check_configuration
from koalixcrm.core.managers.workspace_aware import request_context, workspace_context
from koalixcrm.core.models.access import Role, RoleInWorkspace
from koalixcrm.core.models.service_account_grant import ServiceAccountGrant
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.role_projection import project_groups

pytestmark = pytest.mark.django_db

VIEW, ADD = 'contract_object_management.view_contract', 'contract_object_management.add_contract'


def _join(user: User, workspace: Workspace, role: str) -> Group:
    group = Group.objects.create(name=f'koalixcrm:{workspace.pk}:{user.username}-{role}')
    user.groups.add(group)
    RoleInWorkspace.objects.create(group=group, workspace=workspace, role=role)
    project_groups([group.pk])
    return group


@pytest.fixture
def workspace_a():
    return Workspace.objects.create(name='A')


@pytest.fixture
def workspace_b():
    return Workspace.objects.create(name='B')


@pytest.fixture
def member(workspace_a, workspace_b):
    """Viewer in A and Admin in B."""
    user = User.objects.create_user(username='member', password='pw', is_staff=True)
    _join(user, workspace_a, Role.VIEWER)
    _join(user, workspace_b, Role.ADMIN)
    return user


def _fresh(user: User) -> User:
    return User.objects.get(pk=user.pk)


class TestCases:
    def test_covered_and_not_covered(self, member, workspace_a, workspace_b):
        with workspace_context(workspace_a):
            assert member.has_perm(VIEW)
            assert not member.has_perm(ADD)
        with workspace_context(workspace_b):
            assert member.has_perm(ADD)

    def test_roles_add_up_within_a_workspace(self, member, workspace_a):
        _join(member, workspace_a, Role.SALES)

        with workspace_context(workspace_a):
            assert _fresh(member).has_perm(ADD)

    def test_anonymous_and_inactive(self, member, workspace_a):
        member.is_active = False
        with workspace_context(workspace_a):
            assert not member.has_perm(VIEW)
            assert not AnonymousUser().has_perm(VIEW)

    def test_other_apps_are_left_alone(self, member, workspace_a):
        member.user_permissions.add(Permission.objects.get(codename='view_user', content_type__app_label='auth'))

        with workspace_context(workspace_a):
            assert _fresh(member).has_perm('auth.view_user')
        with request_context():
            assert _fresh(member).has_perm('auth.view_user')

    def test_without_a_context_the_group_permissions_count(self, member):
        assert member.has_perm(ADD)
        assert member.has_module_perms('contract_object_management')

    def test_a_request_without_a_workspace_refuses(self, member):
        with request_context():
            assert not member.has_perm(VIEW)
            assert not member.has_module_perms('contract_object_management')

    def test_an_inactive_workspace_gives_nothing(self, member, workspace_b):
        workspace_b.is_active = False
        workspace_b.save()

        with workspace_context(workspace_b):
            assert not member.has_perm(VIEW)

    def test_a_permission_given_by_hand_gives_nothing(self, member, workspace_a):
        member.user_permissions.set(Permission.objects.all())

        with workspace_context(workspace_a):
            assert not _fresh(member).has_perm(ADD)

    def test_a_removed_role_counts_at_once_despite_the_permission_cache(self, member, workspace_b):
        with workspace_context(workspace_b):
            assert member.has_perm(ADD)

            RoleInWorkspace.objects.filter(group__user=member, workspace=workspace_b).delete()

            assert not member.has_perm(ADD)

    def test_a_removed_membership_counts_at_once(self, member, workspace_b):
        with workspace_context(workspace_b):
            assert member.has_perm(ADD)

            member.groups.remove(*member.groups.filter(workspace_roles__workspace=workspace_b))

            assert not member.has_perm(ADD)

    def test_the_async_check_is_narrowed_too(self, member, workspace_a):
        with workspace_context(workspace_a):
            assert not async_to_sync(member.ahas_perm)(ADD)

    def test_superuser(self, admin_user):
        with request_context():
            assert admin_user.has_perm(ADD)

    @pytest.mark.parametrize('inside', ['nothing', 'request', 'workspace'])
    def test_service_account(self, workspace_a, inside):
        user = User.objects.create_user(username='worker')
        _join(user, workspace_a, Role.ADMIN)
        ServiceAccountGrant.objects.create(user=user)
        context = {'nothing': None, 'request': request_context(), 'workspace': workspace_context(workspace_a)}[inside]
        if context:
            context.__enter__()
        try:
            # From SYSTEM, without any group permission for it.
            assert user.has_perm('reporting.view_resourceprice')
            assert user.has_module_perms('reporting')
            # Its group gives it nothing.
            assert not user.has_perm(ADD)
            assert not user.has_module_perms('contacts')
        finally:
            if context:
                context.__exit__(None, None, None)

    def test_a_group_shared_with_the_service_account_carries_nothing_over(self, workspace_a):
        worker = User.objects.create_user(username='worker')
        group = _join(worker, workspace_a, Role.VIEWER)
        ServiceAccountGrant.objects.create(user=worker)
        person = User.objects.create_user(username='person')
        person.groups.add(group)

        with workspace_context(workspace_a):
            assert not person.has_perm('core.change_pdfexportprocess')


class TestRest:
    URL = '/koalixcrm_contracts/api/v1/{}/contracts/'

    def _client(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_viewer_in_a_admin_in_b(self, member, workspace_a, workspace_b):
        contract_a = StandardContractFactory(workspace=workspace_a)
        contract_b = StandardContractFactory(workspace=workspace_b)
        client = self._client(member)

        assert client.get(self.URL.format(workspace_a.pk)).status_code == 200
        assert client.post(self.URL.format(workspace_a.pk), {}).status_code == 403
        assert client.delete(f'{self.URL.format(workspace_a.pk)}{contract_a.pk}/').status_code == 403
        assert client.post(self.URL.format(workspace_b.pk), {}).status_code == 400
        assert client.delete(f'{self.URL.format(workspace_b.pk)}{contract_b.pk}/').status_code == 204


class TestAdmin:
    def _client(self, client, user, workspace):
        client.force_login(user)
        session = client.session
        session['active_workspace_id'] = workspace.pk
        session.save()
        return client

    def test_pages(self, client, member, workspace_a, workspace_b):
        contract_a = StandardContractFactory(workspace=workspace_a)
        add = reverse('admin:contract_object_management_contract_add')
        change = reverse('admin:contract_object_management_contract_change', args=[contract_a.pk])
        client = self._client(client, member, workspace_a)

        assert client.get(add).status_code == 403
        assert client.get(change).status_code == 200
        assert client.post(change, {}).status_code == 403

        self._client(client, member, workspace_b)
        assert client.get(add).status_code == 200

    def test_inlines(self, client, member, workspace_a, workspace_b):
        def add_rights(workspace):
            contract = StandardContractFactory(workspace=workspace)
            url = reverse('admin:contract_object_management_contract_change', args=[contract.pk])
            response = self._client(client, member, workspace).get(url)
            return {
                inline.opts.model.__name__: inline.has_add_permission
                for inline in response.context['inline_admin_formsets']
            }

        viewer, administrator = add_rights(workspace_a), add_rights(workspace_b)

        assert viewer and not any(viewer.values())
        for model in ('ContractAddressAssignment', 'Quotation', 'Invoice', 'Subscription'):
            assert administrator[model]

    def test_menu(self, client, member, workspace_a, workspace_b):
        def entry(workspace):
            response = self._client(client, member, workspace).get(reverse('admin:index'))
            apps = {app['app_label']: app for app in response.context['app_list']}
            # The books are those of the workspace: only its administrator sees them.
            assert ('accounting' in apps) == (workspace == workspace_b)
            return next(
                model for model in apps['contract_object_management']['models']
                if model['object_name'] == 'Contract')

        assert entry(workspace_a)['add_url'] is None
        assert entry(workspace_b)['add_url']

    def test_role_queries_do_not_grow_with_the_permissions(self, client, member, workspace_b, monkeypatch):
        client = self._client(client, member, workspace_b)
        checks = []
        original = User.has_perm
        monkeypatch.setattr(User, 'has_perm', lambda self, *args: checks.append(args) or original(self, *args))
        lookups = []
        monkeypatch.setattr(
            auth_backends, 'is_service_account', lambda user: lookups.append(user) or is_service_account(user))

        with CaptureQueriesContext(connection) as queries:
            response = client.get(reverse('admin:index'))

        assert response.status_code == 200
        assert len(checks) > len(admin.site._registry)
        sql = [query['sql'] for query in queries.captured_queries]
        # The dashboard asks for role labels on its own; this is the query of the backend.
        assert len([
            q for q in sql
            if q.startswith('SELECT "crm_roleinworkspace"."role"') and 'JOIN "auth_user_groups" ON' in q
        ]) == 1
        assert len(lookups) == 1

    @pytest.mark.parametrize('model, action', [
        ('auth_user', 'add'), ('auth_group', 'add'), ('core_workspace', 'add'),
        ('core_roleinworkspace', 'add'), ('core_serviceaccountgrant', 'add'), ('core_oidctenant', 'add'),
    ])
    def test_accounts_and_platform_objects_are_for_superusers(
        self, client, admin_client, member, workspace_b, model, action
    ):
        member.user_permissions.set(Permission.objects.all())
        url = reverse(f'admin:{model}_{action}')

        assert self._client(client, member, workspace_b).get(url).status_code == 403
        assert admin_client.get(url).status_code == 200


class TestSharedMasterData:
    def test_the_entries_exist(self):
        from django.apps import apps

        from koalixcrm.shared.governance import SHARED_MASTER_DATA

        for app_label, model_name in SHARED_MASTER_DATA:
            apps.get_model(app_label, model_name)

    @pytest.mark.parametrize('route', ['project-status', 'task-status', 'agreement-types'])
    def test_reporting_lookups_are_written_by_superusers(self, member, workspace_b, admin_user, route):
        url = f'/koalixcrm_reporting/api/v1/{workspace_b.pk}/{route}/'
        client = APIClient()
        client.force_authenticate(user=member)

        assert client.get(url).status_code == 200
        assert client.post(url, {'title': 'x', 'description': 'x', 'isDone': False}).status_code == 403

        client.force_authenticate(user=admin_user)
        assert client.post(url, {}).status_code == 400


class TestConfiguration:
    def test_the_settings_of_the_project_pass(self):
        assert check_configuration(None) == []

    def test_a_backend_that_is_not_first_is_reported(self, settings):
        settings.AUTHENTICATION_BACKENDS = ['django.contrib.auth.backends.ModelBackend', BACKEND]

        assert [error.id for error in check_configuration(None)] == ['core.E010']


_SERVER = '''
import sys
import django
from django.conf import settings

class NoMigrations(dict):
    def __contains__(self, app): return True
    def __getitem__(self, app): return None

settings.DATABASES['default'] = {'ENGINE': 'django.db.backends.sqlite3', 'NAME': sys.argv[1]}
settings.MIGRATION_MODULES = NoMigrations()
settings.ALLOWED_HOSTS = ['testserver']
settings.AUTHENTICATION_BACKENDS = ['django.contrib.auth.backends.ModelBackend']
settings.MIDDLEWARE = [entry for entry in settings.MIDDLEWARE if 'WorkspaceContext' not in entry]
django.setup()

from django.core.management import call_command
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth.models import Group, User
from rest_framework.test import APIClient
from koalixcrm.core.checks import check_configuration
from koalixcrm.core.models.workspace import Workspace

workspace = Workspace.objects.create(name='A')
user = User.objects.create_user(username='member')
user.groups.add(Group.objects.get(name=f'koalixcrm:{workspace.pk}:admin'))
client = APIClient()
client.force_authenticate(user=user)
response = client.get(f'/koalixcrm_contracts/api/v1/{workspace.pk}/contracts/')
print(settings.AUTHENTICATION_BACKENDS[0], sorted(e.id for e in check_configuration(None)), response.status_code)
'''


def test_a_project_without_backend_and_middleware_is_reported_and_stays_closed(tmp_path):
    root = Path(__file__).resolve().parents[3]
    env = {**os.environ, 'DJANGO_SETTINGS_MODULE': settings.SETTINGS_MODULE}

    server = subprocess.run(
        [sys.executable, '-c', _SERVER, str(tmp_path / 'db.sqlite3')],
        cwd=root, env=env, capture_output=True, text=True, timeout=300)

    assert server.returncode == 0, server.stderr[-3000:]
    assert server.stdout.strip().splitlines()[-1] == f"{BACKEND} ['core.E010', 'core.E011'] 403"
