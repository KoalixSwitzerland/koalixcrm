# -*- coding: utf-8 -*-
"""
Access-control helper functions for the CR-8 workspace-level grant substrate.

CR-8 §8.5 — effective_roles(), user_workspaces().
REQ-0028 — roles_in_workspace() and is_unrestricted_actor(): the canonical
resolution point for a caller-supplied ``workspace_id`` and the single
predicate for actors exempt from the role check.

Object-level grants (visible_object_ids / RoleOnObject) are deferred to CR-10.
Model permissions per role are in ``koalixcrm.core.role_policy``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser
    from django.db.models import QuerySet


def is_service_account(user: AbstractBaseUser) -> bool:
    """Identify the non-interactive service account via ``core.ServiceAccountGrant``.

    A plain FK-existence lookup, independent of group membership and of any
    group name: groups are partly created from the claims of an identity
    provider.

    Deliberately *not* keyed on ``is_superuser`` (the service account carries
    ``is_superuser = False``) and deliberately not keyed on the M2M
    auto-provisioning path in ``koalixcrm/auth/m2m_authentication.py``, which
    creates a user from a ``client_id`` claim alone: a token is enough to be
    provisioned, so provisioning must not by itself confer cross-workspace
    reach. Absence of a grant row must not raise — it only means this user is
    not the service account, so this returns False (REQ-0028 AC-8).
    """
    from koalixcrm.core.models.service_account_grant import ServiceAccountGrant

    return ServiceAccountGrant.objects.filter(user=user).exists()


def is_unrestricted_actor(user: AbstractBaseUser | None) -> bool:
    """Return True for actors that are not confined to the workspaces they hold a role in.

    Two of them: Django superusers, and the non-interactive service account of
    our own microservices. They are the same answer to every "may this actor
    look past their own role grants" question, so both conditions live here
    rather than being spelled ``user.is_superuser`` at each call site.

    This says nothing about *which rows* the actor may see: the workspace
    object filter still applies to them, and the effective data space is still
    exactly the URL workspace (REQ-0028 AC-9). It only answers whether the
    role check of the URL-authorization layer applies.
    """
    if user is None or not getattr(user, 'is_authenticated', False):
        return False

    return bool(user.is_superuser) or is_service_account(user)


def roles_in_workspace(user: AbstractBaseUser | None, workspace_id: Any) -> set[str]:
    """Return the set of Role codes this user holds in the workspace ``workspace_id``.

    The resolution point for a workspace id from a URL: viewsets and module-local
    helpers ask here instead of querying ``RoleInWorkspace``. The role backend
    (``koalixcrm.core.auth_backends``) reads the role rows itself on purpose: it
    works on the active workspace, and knows the granted roles only.

    An empty set means "no access". It is returned for an unauthenticated
    caller, for a missing/unparseable ``workspace_id``, and — for *every*
    caller, unrestricted actors included — for a workspace that does not exist
    or is not active (AC-2, AC-7). Passing the unrestricted-actor branch
    therefore does not widen the set of reachable workspaces beyond the active
    ones, which keeps this consistent with :func:`user_workspaces`.
    """
    from koalixcrm.core.models.access import Role, RoleInWorkspace
    from koalixcrm.core.models.workspace import Workspace

    if user is None or not getattr(user, 'is_authenticated', False):
        return set()

    if workspace_id is None or workspace_id == '':
        return set()

    # `RoleInWorkspace` does not inherit `WorkspaceScopedModel` today, so its
    # manager is not workspace-aware and this escape is currently a no-op. It
    # is here because the failure it prevents would be silent if that ever
    # changed: this function is asked about a workspace the caller named, and
    # the ambient scope (set from the session by WorkspaceContextMiddleware)
    # could then only narrow that answer, never correct it — a user with roles
    # in two workspaces would resolve to no roles in every workspace but the
    # ambient one, and the membership guard would turn that into a 403.
    from koalixcrm.core.managers.workspace_aware import all_workspaces

    def _in_active_workspace() -> bool:
        """The unrestricted-actor exemption, bound to an *active* tenant.

        The exemption is from the role check, not from the existence of the
        workspace, so a missing or deactivated one still resolves to no roles.
        """
        return Workspace.objects.filter(pk=workspace_id, is_active=True).exists()

    try:
        with all_workspaces():
            # Ordered for one query on the two paths that get served: a
            # superuser costs the existence check, a role holder costs the
            # join. The group lookup behind `is_service_account` is
            # reached only by callers who hold no role here — who are, except
            # for the service account itself, on their way to a 403 anyway.
            if user.is_superuser:
                return set(Role.values) if _in_active_workspace() else set()

            roles = set(
                RoleInWorkspace.objects.filter(
                    group__in=user.groups.all(),
                    workspace_id=workspace_id,
                    workspace__is_active=True,
                ).values_list('role', flat=True)
            )
            if roles:
                return roles

            if is_service_account(user):
                return set(Role.values) if _in_active_workspace() else set()

            return set()
    except (TypeError, ValueError):
        # A `workspace_id` the database cannot compare against the pk column.
        # Fail closed rather than propagate a 500.
        return set()


def effective_roles(user: AbstractBaseUser | None, obj: Any) -> set[str]:
    """Return the set of Role codes this user holds on ``obj``.

    Returns workspace-level grants only (via ``obj.workspace``). The safety
    guard for objects without a ``.workspace`` attribute is preserved so that
    un-scoped models (pre-CR-9) don't raise.

    Delegates to :func:`roles_in_workspace` so there is exactly one place that
    queries ``RoleInWorkspace``.

    CR-8 §8.5.
    """
    # obj.workspace may not exist if CR-9 scoping hasn't been applied yet
    # (schema-only phase).  Guard gracefully.
    workspace = getattr(obj, 'workspace', None)
    if workspace is None:
        return set()

    return roles_in_workspace(user, workspace.pk)


def user_workspaces(user: AbstractBaseUser | None) -> QuerySet:
    """Return the queryset of Workspace rows the user has any role in.

    Used by the dashboard switcher and the switch view's authorisation check.
    Deactivated workspaces are excluded even if a stale role row still
    references them.

    CR-8 §8.5.
    """
    from koalixcrm.core.models.workspace import Workspace

    if user is None or not getattr(user, 'is_authenticated', False):
        return Workspace.objects.none()

    if is_unrestricted_actor(user):
        return Workspace.objects.filter(is_active=True)

    return Workspace.objects.filter(
        is_active=True,
        group_role_assignments__group__in=user.groups.all(),
    ).distinct()
