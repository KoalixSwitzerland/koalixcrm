# -*- coding: utf-8 -*-
"""Which groups may hold a role in a workspace (ADR-0025, REQ-0028 AC-15).

The name of a group says where it comes from and where it is valid:

* ``koalixcrm:<workspaceId>:<name>`` is managed by an administrator and valid
  in exactly this workspace.
* ``oidc:<tenantAlias>:<name>`` comes from an identity provider and is valid in
  the workspaces that are bound to this OIDC tenant.

Every other group may exist and carry model permissions, but it cannot hold a
role in a workspace. The rule is checked when a role is assigned and when
something it depends on changes later: the name of the group, the tenant of the
workspace, or the alias of the tenant.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.contrib.auth.models import Group

    from koalixcrm.core.models.workspace import Workspace

INTERNAL_PREFIX = 'koalixcrm'
OIDC_PREFIX = 'oidc'


def validate_role_group_name(name: str, workspace: Workspace) -> None:
    """Raise ``ValidationError`` unless a group called ``name`` may hold a role in ``workspace``."""
    prefix, _sep, rest = name.partition(':')
    scope, _sep, label = rest.partition(':')
    names = {
        'group': name,
        'workspace': workspace.name,
        'expected': f'{INTERNAL_PREFIX}:{workspace.pk}:<name>',
    }

    if prefix == INTERNAL_PREFIX and label.strip():
        if scope == str(workspace.pk):
            return
        raise ValidationError(_(
            'The group "%(group)s" does not belong to the workspace "%(workspace)s". '
            'Use a group named %(expected)s.'
        ) % names)

    if prefix == OIDC_PREFIX and label.strip():
        tenant = workspace.oidc_tenant
        if tenant is not None and scope == tenant.alias:
            return
        raise ValidationError(_(
            'The group "%(group)s" comes from the OIDC tenant "%(tenant)s", but the workspace '
            '"%(workspace)s" is not bound to this tenant.'
        ) % {**names, 'tenant': scope})

    raise ValidationError(_(
        'The group "%(group)s" cannot hold a role in the workspace "%(workspace)s", because its name '
        'does not say where it is valid. The name must be %(expected)s.'
    ) % names)


def validate_group_rename(group: Group, name: str) -> None:
    """Refuse a new name under which the group would lose the right to a role it holds."""
    from koalixcrm.core.models.access import RoleInWorkspace

    if group.pk is None or type(group).objects.filter(pk=group.pk, name=name).exists():
        return
    for grant in RoleInWorkspace.objects.filter(group=group).select_related('workspace__oidc_tenant'):
        try:
            validate_role_group_name(name, grant.workspace)
        except ValidationError as error:
            # Whoever may edit groups need not know the workspace, so it is not named.
            raise ValidationError(_(
                'This group holds a role in a workspace. Its name must be %(expected)s.'
            ) % {'expected': f'{INTERNAL_PREFIX}:{grant.workspace_id}:<name>'}) from error


def validate_oidc_roles(workspaces: Iterable[Workspace]) -> None:
    """Refuse a tenant or an alias that no longer fits the ``oidc:`` groups holding a role."""
    for workspace in workspaces:
        if workspace.pk is None:
            continue
        for name in workspace.group_role_assignments.filter(
            group__name__startswith=f'{OIDC_PREFIX}:'
        ).values_list('group__name', flat=True):
            validate_role_group_name(name, workspace)
