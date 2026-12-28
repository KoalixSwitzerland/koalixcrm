# -*- coding: utf-8 -*-
"""Rows that a role reaches only when they belong to the user.

Which permissions are restricted says the policy of each app, and by which path
a row belongs to a user. REST, admin and pages all narrow through here.
"""
from __future__ import annotations

from typing import Any

from django.db.models import Model, QuerySet

from koalixcrm.core import auth_backends
from koalixcrm.core.managers.workspace_aware import get_active_workspace
from koalixcrm.core.role_policy import own_rows_for_role, own_rows_path


def action_of_method(method: str) -> str:
    """The permission action an HTTP request on an existing row stands for."""
    if method in ('GET', 'HEAD', 'OPTIONS'):
        return 'view'
    return 'delete' if method == 'DELETE' else 'change'


def is_restricted(user: Any, model: type[Model], action: str) -> bool:
    """Whether ``user`` may ``action`` only own rows of ``model``. The broadest
    role wins: one role granting the permission without restriction lifts it."""
    if own_rows_path(model) is None or user.is_superuser or auth_backends.is_cached_service_account(user):
        return False
    workspace = get_active_workspace()
    if workspace is None:
        return True
    permission = f'{model._meta.app_label}.{action}_{model._meta.model_name}'
    return all(
        permission in own_rows_for_role(role)
        for role in auth_backends.roles_held(user, workspace)
        if permission in auth_backends.permissions_for_role(role)
    )


def restrict_to_own(queryset: QuerySet, user: Any, action: str = 'view') -> QuerySet:
    if not is_restricted(user, queryset.model, action):
        return queryset
    return queryset.filter(**{own_rows_path(queryset.model): user})


def own_choices(queryset: QuerySet, user: Any, model: type[Model], field_name: str, action: str) -> QuerySet:
    """The choices for ``field_name`` of a row of ``model``, narrowed if that
    field is how the row belongs to a user."""
    if not is_restricted(user, model, action):
        return queryset
    head, _, rest = own_rows_path(model).partition('__')
    return queryset.filter(**{rest or 'pk': user}) if head == field_name else queryset


def names_another_user(user: Any, model: type[Model], data: dict, action: str) -> bool:
    """Whether the values ``data`` of a row would hand it to somebody else.
    A relation is given as an instance or as ``{'id': ...}``."""
    if not is_restricted(user, model, action):
        return False
    name = own_rows_path(model).partition('__')[0]
    if name not in data:
        return False
    value = data[name]
    pk = value.get('id') if isinstance(value, dict) else getattr(value, 'pk', None)
    related = model._meta.get_field(name).related_model
    return not own_choices(related._base_manager.filter(pk=pk), user, model, name, action).exists()
