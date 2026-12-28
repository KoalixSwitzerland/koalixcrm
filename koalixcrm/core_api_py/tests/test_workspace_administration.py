"""Workspaces and role assignments are managed by superusers; everybody else
reads those of the own workspaces."""
from __future__ import annotations

import pytest
from django.urls import reverse

from koalixcrm.core.models.access import RoleInWorkspace
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.shared.tests.tenant_objects import make_member, make_workspace

pytestmark = pytest.mark.usefixtures('all_role_rights')


def _url(model, view, *args):
    return reverse(f'admin:core_{model._meta.model_name}_{view}', args=args)


@pytest.fixture
def world(db):
    own, other = make_workspace('Workspace A'), make_workspace('Workspace B')
    staff = make_member(own, username='staff', is_staff=True)
    make_member(other, username='outsider')
    return own, other, staff


def _row(model, workspace):
    return workspace if model is Workspace else RoleInWorkspace.objects.get(workspace=workspace)


@pytest.mark.django_db
@pytest.mark.parametrize('model', [Workspace, RoleInWorkspace], ids=['workspace', 'role'])
def test_model_rights_give_read_access_to_the_own_workspaces_only(client, world, model):
    own, other, staff = world
    client.force_login(staff)
    own_row, foreign_row = _row(model, own), _row(model, other)
    before = set(model.objects.values_list('pk', flat=True))

    listed = client.get(_url(model, 'changelist')).context['cl']
    refused = {
        'add': client.get(_url(model, 'add')).status_code,
        'change': client.post(_url(model, 'change', own_row.pk), {}).status_code,
        'delete': client.post(_url(model, 'delete', own_row.pk), {'post': 'yes'}).status_code,
    }

    assert [row.pk for row in listed.result_list] == [own_row.pk]
    assert refused == {'add': 403, 'change': 403, 'delete': 403}
    assert client.get(_url(model, 'change', foreign_row.pk)).status_code != 200
    assert 'Workspace B' not in client.get(_url(model, 'changelist')).content.decode()
    assert set(model.objects.values_list('pk', flat=True)) == before


@pytest.mark.django_db
@pytest.mark.parametrize('model', [Workspace, RoleInWorkspace], ids=['workspace', 'role'])
def test_superuser_manages_them(admin_client, world, model):
    row = _row(model, world[1])

    assert admin_client.get(_url(model, 'add')).status_code == 200
    assert admin_client.post(_url(model, 'delete', row.pk), {'post': 'yes'}).status_code == 302
    assert not model.objects.filter(pk=row.pk).exists()
