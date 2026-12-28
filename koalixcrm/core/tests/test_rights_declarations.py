# -*- coding: utf-8 -*-
"""Every admin action and every view under a workspace says which rights it needs."""
from __future__ import annotations

import pytest
from django.contrib import admin
from django.contrib.admin.actions import delete_selected
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from rest_framework.permissions import DjangoModelPermissions, IsAuthenticated

from koalixcrm.core.admin.action_permissions import ActionPermissionsMixin, permissions_of
from koalixcrm.core.models.access import Role
from koalixcrm.shared.permissions import ModelPermissionsWithListView
from koalixcrm.shared.tests.tenant_objects import make_workspace, role_user, workspace_url_patterns

pytestmark = pytest.mark.django_db

_STANDARD = {'list', 'retrieve', 'create', 'update', 'partial_update', 'destroy'}
_WRITING = {'post', 'put', 'patch', 'delete'}


def _known_permissions():
    return {f'{app}.{code}' for app, code in
            Permission.objects.values_list('content_type__app_label', 'codename')}


def _actions(superuser):
    request = RequestFactory().get('/admin/')
    request.user = superuser
    for model, model_admin in admin.site._registry.items():
        if not model.__module__.startswith('koalixcrm.'):
            continue
        for name, (function, _name, _description) in model_admin.get_actions(request).items():
            if function is not delete_selected:
                yield model_admin, name, function


def test_every_admin_action_names_its_rights(admin_user):
    known = _known_permissions()
    missing = []
    checked = 0

    for model_admin, name, function in _actions(admin_user):
        permissions = permissions_of(model_admin, function)
        checked += 1
        if not isinstance(model_admin, ActionPermissionsMixin):
            missing.append(f'{type(model_admin).__name__}: no mixin')
        if not permissions or not set(permissions) <= known:
            missing.append(f'{type(model_admin).__name__}.{name}: {permissions}')

    assert checked > 20
    assert missing == []


def _workspace_views():
    for path, pattern in workspace_url_patterns():
        view = getattr(pattern.callback, 'cls', None)
        if view is not None and view.__module__.startswith('koalixcrm.'):
            yield path, view, getattr(pattern.callback, 'actions', None) or {}


def test_every_workspace_view_requires_a_model_permission():
    missing = {
        view.__name__ for _path, view, _actions_ in _workspace_views()
        if not any(issubclass(p, DjangoModelPermissions) for p in view.permission_classes)
    }

    assert missing == set()


def test_every_writing_action_names_its_rights():
    known = _known_permissions()
    missing = set()

    for _path, view, actions in _workspace_views():
        for method, action in actions.items():
            if method not in _WRITING or action in _STANDARD:
                continue
            declared = getattr(view, 'action_permissions', {}).get(action)
            if not declared or not {p for p in declared if isinstance(p, str)} <= known:
                missing.add(f'{view.__name__}.{action}')

    assert missing == set()


@pytest.mark.parametrize(('is_superuser', 'allowed'), [(False, False), (True, True)])
def test_a_writing_action_that_names_nothing_is_left_to_superusers(admin_user, is_superuser, allowed):
    workspace = make_workspace('A')
    user = admin_user if is_superuser else role_user(workspace, Role.ADMIN)

    class View:
        action = 'plugin_action'
        permission_classes = [IsAuthenticated]

    request = RequestFactory().post('/')
    request.user = user

    assert ModelPermissionsWithListView().has_permission(request, View()) is allowed


@pytest.mark.parametrize(('is_superuser', 'offered'), [(False, False), (True, True)])
def test_an_action_of_a_plugin_that_names_nothing_is_left_to_superusers(admin_user, is_superuser, offered):
    from koalixcrm.reporting.models.work import Work

    model_admin = admin.site._registry[Work]

    def plugin_action(modeladmin, request, queryset):
        pass

    request = RequestFactory().get('/admin/')
    request.user = admin_user if is_superuser else role_user(make_workspace('A'), Role.ADMIN)
    original = model_admin.actions
    model_admin.actions = [*original, plugin_action]
    try:
        actions = model_admin.get_actions(request)
    finally:
        model_admin.actions = original

    assert ('plugin_action' in actions) is offered
