# -*- coding: utf-8 -*-
"""Write the permissions of the roles to the groups.

``Group.permissions`` of a group with a role, or with a name prefix of
``koalixcrm.core.group_namespace``, is output: it is always the union of the
roles of the group, and nothing else writes it. It is a short synchronous write
in the database of the application, done after the commit of the change that
caused it.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterable, Iterator

from django.contrib.auth.models import Group, Permission
from django.db import transaction
from django.db.models import Q

from koalixcrm.core.group_namespace import INTERNAL_PREFIX, OIDC_PREFIX
from koalixcrm.core.role_policy import koalixcrm_app_labels, permissions_for_role

logger = logging.getLogger(__name__)

PROJECTED_PREFIXES = (f'{INTERNAL_PREFIX}:', f'{OIDC_PREFIX}:')

_projecting: ContextVar[bool] = ContextVar('_projecting', default=False)


def is_projected_name(name: str) -> bool:
    return name.startswith(PROJECTED_PREFIXES)


def is_projecting() -> bool:
    return _projecting.get()


@contextmanager
def _projection() -> Iterator[None]:
    token = _projecting.set(True)
    try:
        yield
    finally:
        _projecting.reset(token)


@dataclass(frozen=True)
class GroupChange:
    group: str
    added: list[str]
    removed: list[str]


def _projected_groups() -> Q:
    condition = Q(workspace_roles__isnull=False)
    for prefix in PROJECTED_PREFIXES:
        condition |= Q(name__startswith=prefix)
    return condition


def project_groups(group_ids: Iterable[int] | None = None, dry_run: bool = False) -> list[GroupChange]:
    """Set the permissions of the groups, or only say what would change."""
    from koalixcrm.core.models.access import RoleInWorkspace

    groups = Group.objects.filter(_projected_groups())
    if group_ids is not None:
        # A group that just lost its last role is named here and has to be emptied.
        groups = Group.objects.filter(pk__in=list(group_ids))
    rows = Permission.objects.filter(content_type__app_label__in=koalixcrm_app_labels()).values_list(
        'content_type__app_label', 'codename', 'pk')
    ids = {f'{app_label}.{codename}': pk for app_label, codename, pk in rows}

    changes = []
    with transaction.atomic():
        if not dry_run:
            # Lock first: a concurrent role change must not write older roles
            # over newer ones. In pk order, so that two runs cannot deadlock.
            # PostgreSQL does not lock a DISTINCT query, hence the subquery.
            list(Group.objects.select_for_update().filter(pk__in=groups.values('pk')).order_by('pk'))
        for group in groups.distinct().order_by('name'):
            roles = RoleInWorkspace.objects.filter(group=group).values_list('role', flat=True)
            wanted = {ids[name] for role in set(roles) for name in permissions_for_role(role) if name in ids}
            held = {
                pk: f'{app_label}.{codename}' for app_label, codename, pk in
                group.permissions.values_list('content_type__app_label', 'codename', 'pk')
            }
            names = {pk: name for name, pk in ids.items()}
            added = sorted(names[pk] for pk in wanted - set(held))
            removed = sorted(held[pk] for pk in set(held) - wanted)
            if not added and not removed:
                continue
            changes.append(GroupChange(group.name, added, removed))
            if dry_run:
                continue
            with _projection():
                group.permissions.remove(*(set(held) - wanted))
                group.permissions.add(*(wanted - set(held)))
            for name in removed:
                logger.warning('Removed the permission %s from the group %s.', name, group.name)
    return changes


def project_after_commit(*group_ids: int | None) -> None:
    ids = {group_id for group_id in group_ids if group_id is not None}
    if ids:
        transaction.on_commit(lambda: project_groups(ids))


def ensure_role_groups(workspace_ids: Iterable[int]) -> None:
    """Give every role of a workspace that no group holds its own group, without members."""
    from koalixcrm.core.models.access import Role, RoleInWorkspace

    for workspace_id in workspace_ids:
        held = set(RoleInWorkspace.objects.filter(workspace_id=workspace_id).values_list('role', flat=True))
        for role in Role.values:
            if role in held:
                continue
            group, _created = Group.objects.get_or_create(name=f'{INTERNAL_PREFIX}:{workspace_id}:{role}')
            if group.user_set.exists():
                logger.warning(
                    'The group %s has members, so it is not given the role %s: nobody gets a role this way.',
                    group.name, role)
                continue
            RoleInWorkspace.objects.create(group=group, workspace_id=workspace_id, role=role)
