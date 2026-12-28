# -*- coding: utf-8 -*-
"""Narrow the model permissions of a user to the roles held in the active workspace.

Django asks ``has_perm`` without naming a workspace, and the permissions of the
groups add up over all workspaces. This backend comes first and only ever takes
away: what the roles do not cover is refused with ``PermissionDenied``, which
ends the chain. What they cover it leaves to the backends behind it, which
grant from the group permissions.
"""
from __future__ import annotations

from typing import Any

from asgiref.sync import sync_to_async
from django.core.exceptions import PermissionDenied

from koalixcrm.core.access import is_service_account
from koalixcrm.core.managers.workspace_aware import get_active_workspace, has_workspace_context
from koalixcrm.core.role_policy import SYSTEM, koalixcrm_app_labels, permissions_for_role

BACKEND = 'koalixcrm.core.auth_backends.WorkspaceRoleBackend'

# Raised on every change of roles, so that entries kept on user objects expire.
_generation = 0


def expire_role_cache() -> None:
    global _generation
    _generation += 1


def _cache_of(user: Any) -> dict:
    cache = getattr(user, '_koalixcrm_role_cache', None)
    if cache is None or cache['generation'] != _generation:
        cache = user._koalixcrm_role_cache = {'generation': _generation, 'roles': {}}
    return cache


def is_cached_service_account(user: Any) -> bool:
    cache = _cache_of(user)
    if 'service_account' not in cache:
        cache['service_account'] = is_service_account(user)
    return cache['service_account']


def roles_held(user: Any, workspace: Any) -> frozenset[str]:
    """The roles given to the groups of ``user`` in ``workspace``.

    Unlike ``access.roles_in_workspace`` this knows the role rows only: it does
    not ascribe every role to superusers and the service account.
    """
    from koalixcrm.core.models.access import RoleInWorkspace

    roles = _cache_of(user)['roles']
    if workspace.pk not in roles:
        roles[workspace.pk] = frozenset(RoleInWorkspace.objects.filter(
            group__user=user, workspace_id=workspace.pk, workspace__is_active=True,
        ).values_list('role', flat=True))
    return roles[workspace.pk]


def _granted(user: Any, workspace: Any) -> set[str]:
    return set().union(*(permissions_for_role(role) for role in roles_held(user, workspace)))


class WorkspaceRoleBackend:
    """Deliberately without ``get_user``: it logs nobody in."""

    def authenticate(self, request: Any, **credentials: Any) -> None:
        return None

    def has_perm(self, user_obj: Any, perm: str, obj: Any = None) -> bool:
        app_label = perm.partition('.')[0]
        return self._decide(user_obj, app_label, lambda permissions: perm in permissions)

    def has_module_perms(self, user_obj: Any, app_label: str) -> bool:
        prefix = f'{app_label}.'
        return self._decide(
            user_obj, app_label, lambda permissions: any(p.startswith(prefix) for p in permissions))

    async def ahas_perm(self, user_obj: Any, perm: str, obj: Any = None) -> bool:
        # Django skips a backend without the async method, which would open it up.
        return await sync_to_async(self.has_perm)(user_obj, perm, obj)

    async def ahas_module_perms(self, user_obj: Any, app_label: str) -> bool:
        return await sync_to_async(self.has_module_perms)(user_obj, app_label)

    @staticmethod
    def _decide(user: Any, app_label: str, covers: Any) -> bool:
        """True grants, False leaves it to the next backend, PermissionDenied refuses."""
        if user.is_anonymous or not user.is_active or app_label not in koalixcrm_app_labels():
            return False
        if is_cached_service_account(user):
            if covers(permissions_for_role(SYSTEM)):
                return True
            raise PermissionDenied
        if not has_workspace_context():
            return False
        workspace = get_active_workspace()
        if workspace is None or not covers(_granted(user, workspace)):
            raise PermissionDenied
        return False
