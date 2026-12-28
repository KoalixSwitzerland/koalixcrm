# -*- coding: utf-8 -*-
"""Lookups and autocompletes return what the admin of the model shows."""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from koalixcrm.core.models.access import Role
from koalixcrm.shared.tests.tenant_objects import Tenant, admin_client, make_workspace, role_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def tenant():
    return Tenant(make_workspace('A'), 'a')


@pytest.fixture
def foreign():
    return Tenant(make_workspace('B'), 'b')


def _label(client, url_name, row):
    response = client.get(reverse(url_name), {
        'object_id': row.pk, 'app_label': row._meta.app_label, 'model_name': row._meta.model_name})
    assert response.status_code == 200
    return json.loads(response.content)[0]['label']


@pytest.mark.parametrize('url_name', ['grp_related_lookup', 'grp_m2m_lookup'])
def test_a_lookup_names_rows_of_the_workspace_only(tenant, foreign, url_name):
    client = admin_client(role_user(tenant.workspace, Role.VIEWER))

    assert _label(client, url_name, tenant['Address']) == str(tenant['Address'])
    assert _label(client, url_name, foreign['Address']) == '?'


def test_being_staff_alone_shows_nothing(tenant):
    client = admin_client(User.objects.create_user(username='staff', password='pw', is_staff=True))

    assert _label(client, 'grp_related_lookup', tenant['Address']) == ''


def test_a_superuser_needs_no_role_to_look_up(tenant, admin_user):
    address = tenant['Address']
    client = admin_client(admin_user)
    session = client.session
    session['active_workspace_id'] = tenant.workspace.pk
    session.save()

    assert _label(client, 'grp_related_lookup', address) == str(address)


def test_the_autocomplete_of_grappelli_is_narrowed(tenant, foreign):
    tenant['Contract'], foreign['Contract']
    client = admin_client(role_user(tenant.workspace, Role.VIEWER))

    response = client.get(reverse('grp_autocomplete_lookup'), {
        'term': 'Contract', 'app_label': 'contract_object_management', 'model_name': 'contract'})

    assert response.status_code == 200
    assert {row['value'] for row in json.loads(response.content)} <= {tenant['Contract'].pk, None}


@pytest.mark.parametrize(('role', 'status'), [(Role.WAREHOUSE, 200), (None, 403)])
def test_the_autocomplete_of_django_is_narrowed(tenant, foreign, role, status):
    own, other = tenant['ProductVariant'], foreign['ProductVariant']
    user = role_user(tenant.workspace, role) if role else User.objects.create_user(
        username='staff', password='pw', is_staff=True)

    response = admin_client(user).get(reverse('admin:autocomplete'), {
        'app_label': 'stock', 'model_name': 'batch', 'field_name': 'variant', 'term': ''})

    assert response.status_code == status
    if status == 200:
        listed = {row['id'] for row in response.json()['results']}
        assert str(own.pk) in listed
        assert str(other.pk) not in listed


# What a client may send with a lookup is no way to ask about other rows.


def _lookup(client, url_name, row, **parameters):
    object_id = str(row.pk) if url_name != 'grp_autocomplete_lookup' else None
    query = {'app_label': row._meta.app_label, 'model_name': row._meta.model_name, **parameters}
    query.update({'object_id': object_id} if object_id else {'term': ''})
    return client.get(reverse(url_name), query)


@pytest.mark.parametrize(('model', 'lookup'), [
    ('Project', 'project_manager__password__startswith=pbkdf2'),
    ('Task', 'agreement__costs__price__gte=100'),
    ('Product', 'supplies__supplier__display_name__startswith=Org'),
])
@pytest.mark.parametrize('url_name', ['grp_related_lookup', 'grp_m2m_lookup'])
def test_a_query_string_cannot_ask_about_related_rows(tenant, url_name, model, lookup):
    client = admin_client(role_user(tenant.workspace, Role.EMPLOYEE, Role.VIEWER))
    row = tenant[model]
    path, _, value = lookup.partition('=')
    # One condition that the row meets and one that it cannot meet.
    other = f'{path}={"0" * 3 if value == "pbkdf2" else "999999" if value == "100" else "zzz"}'

    answers = {
        _lookup(client, url_name, row, query_string=query).content for query in (lookup, other)
    }

    assert answers == {_lookup(client, url_name, row).content}


def test_a_query_string_of_limit_choices_to_still_narrows(tenant):
    client = admin_client(role_user(tenant.workspace, Role.ADMIN))
    staff = tenant.user()
    other = User.objects.create_user(username='nostaff', password='pw')

    def label(user):
        response = _lookup(client, 'grp_related_lookup', user, query_string='is_staff=1')
        return json.loads(response.content)[0]['label']

    # Users are looked up by superusers only, so the answer is checked there.
    superuser = User.objects.create_superuser(username='root', password='pw', email='r@example.com')
    client = admin_client(superuser)
    assert label(staff) == str(staff)
    assert label(other) == '?'


@pytest.mark.parametrize('to_field', [
    'project_manager__password', 'project_manager__password__startswith', 'description',
])
@pytest.mark.parametrize('url_name', ['grp_related_lookup', 'grp_autocomplete_lookup'])
def test_to_field_is_only_what_the_admin_allows(tenant, url_name, to_field):
    client = admin_client(role_user(tenant.workspace, Role.VIEWER))

    response = _lookup(client, url_name, tenant['Project'], to_field=to_field)

    assert [row['value'] for row in json.loads(response.content)] == [None]


def test_to_field_may_name_the_primary_key(tenant):
    client = admin_client(role_user(tenant.workspace, Role.VIEWER))

    response = _lookup(client, 'grp_related_lookup', tenant['Project'], to_field='id')

    assert response.status_code == 200
    assert json.loads(response.content)[0]['label'] != '?'


@pytest.mark.parametrize(('role', 'found'), [(Role.ADMIN, True), (Role.EMPLOYEE, False)])
def test_autocomplete_searches_only_relations_the_user_may_read(tenant, role, found, monkeypatch):
    from grappelli.views import related

    # An embedding project may configure search fields that lead elsewhere.
    monkeypatch.setitem(related.AUTOCOMPLETE_SEARCH_FIELDS, 'reporting',
                        {'task': ('agreement__costs__price__gte',)})
    tenant['Agreement']
    client = admin_client(role_user(tenant.workspace, role))

    response = client.get(reverse('grp_autocomplete_lookup'),
                          {'term': '1', 'app_label': 'reporting', 'model_name': 'task'})

    listed = {row['value'] for row in json.loads(response.content)}
    assert (tenant['Task'].pk in listed) is found


@pytest.mark.parametrize(('model', 'lookup'), [
    ('project', 'project_manager__password__startswith=pbkdf2'),
    ('project', 'tasks__agreement__costs__price__gte=1'),
    ('task', 'agreement__costs__price__gte=1'),
])
def test_the_change_list_refuses_such_lookups_too(tenant, model, lookup):
    client = admin_client(role_user(tenant.workspace, Role.EMPLOYEE))
    client.raise_request_exception = False

    response = client.get(reverse(f'admin:reporting_{model}_changelist') + f'?{lookup}')

    assert response.status_code == 400


@pytest.mark.parametrize('url_name', ['grp_related_lookup', 'grp_m2m_lookup'])
def test_a_lookup_names_only_the_rows_the_admin_lists(tenant, url_name):
    """Rows of the own workspace that the role does not reach."""
    colleague_work = tenant['Work']
    client = admin_client(role_user(tenant.workspace, Role.EMPLOYEE))

    assert _label(client, url_name, colleague_work) == '?'
