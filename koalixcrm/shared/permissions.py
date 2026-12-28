# -*- coding: utf-8 -*-
"""
Shared permission classes for koalixcrm REST API.
"""
from __future__ import annotations

from rest_framework import permissions


class WorkspaceMembershipPermission(permissions.BasePermission):
    """Require a role in the workspace named by the URL ``workspace_id`` kwarg.

    Org ADR-0008 line 3 / org ADR-0013 layer 0, specified by REQ-0028.

    Django model permissions are organisation-wide: they answer "may this user
    touch invoices at all", never "may they touch *this tenant's* invoices".
    Without this class the ``<int:workspace_id>`` path segment — which is
    caller-controlled — is accepted verbatim, and any authenticated user with
    ordinary model rights reaches any tenant's rows by editing one path
    segment.

    Routes whose URL resolution yields no ``workspace_id`` kwarg pass through
    untouched: those are the deliberately cross-workspace and platform-wide
    surfaces.

    Must be combined with, not substituted for, the model-permission class:
    this answers *which tenant*, that answers *which model*.
    """

    message = 'You do not have a role in this workspace.'

    def has_permission(self, request, view) -> bool:
        workspace_id = (getattr(view, 'kwargs', None) or {}).get('workspace_id')
        if workspace_id is None:
            return True

        # `roles_in_workspace` already covers superusers and the service
        # account, and already fails closed on a missing or inactive
        # workspace, so neither needs a special case here.
        from koalixcrm.core.access import is_unrestricted_actor, roles_in_workspace
        from koalixcrm.core.managers.workspace_aware import get_active_workspace

        if not roles_in_workspace(request.user, workspace_id):
            return False

        # The model permissions are checked against the active workspace, so it
        # has to be the one of the URL. Without the middleware there is none.
        active = get_active_workspace()
        if active is not None and str(active.pk) == str(workspace_id):
            return True
        return is_unrestricted_actor(request.user)


#: The actions of a view set whose rights the HTTP method tells.
_STANDARD_ACTIONS = frozenset(
    {'list', 'retrieve', 'create', 'update', 'partial_update', 'destroy', 'metadata'})


class ModelPermissionsWithListView(permissions.DjangoModelPermissions):
    """
    Extends DjangoModelPermissions to also check for the 'view' permission
    on GET requests (list and detail views).

    A view set names in ``action_permissions`` what an action of its own needs:
    action name to permissions, all of which the user has to hold. A callable is
    given the view and returns permissions. They replace the ones the HTTP
    method stands for, and an action that writes without being named there is
    left to superusers.
    """

    perms_map = {
        'GET': ['%(app_label)s.view_%(model_name)s'],
        'OPTIONS': [],
        'HEAD': [],
        'POST': ['%(app_label)s.add_%(model_name)s'],
        'PUT': ['%(app_label)s.change_%(model_name)s'],
        'PATCH': ['%(app_label)s.change_%(model_name)s'],
        'DELETE': ['%(app_label)s.delete_%(model_name)s'],
    }

    def has_permission(self, request, view) -> bool:
        action = getattr(view, 'action', None)
        declared = getattr(view, 'action_permissions', {}).get(action)
        if declared is None:
            if action and action not in _STANDARD_ACTIONS and request.method not in permissions.SAFE_METHODS:
                return bool(request.user and request.user.is_superuser)
            return super().has_permission(request, view)
        required: list[str] = []
        for entry in declared:
            required.extend(entry(view) if callable(entry) else [entry])
        return bool(request.user and request.user.is_authenticated) and request.user.has_perms(required)


class ReadModelPermissions(permissions.DjangoModelPermissions):
    """Require the ``view`` model permission whatever the HTTP method is.

    For read-only endpoints whose lookup is expressed as a POST because the
    query does not fit in a URL (a scanned code, an availability window).
    ``DjangoModelPermissions`` would map that POST to ``add_<model>`` and so
    demand a write right for a pure read.

    The model is taken from the view's ``queryset`` as usual, so an APIView
    using this must declare one (``Model.objects.none()`` is enough — the
    queryset is only read for its ``.model``).
    """

    perms_map = {
        'GET': ['%(app_label)s.view_%(model_name)s'],
        'OPTIONS': [],
        'HEAD': [],
        'POST': ['%(app_label)s.view_%(model_name)s'],
        'PUT': ['%(app_label)s.view_%(model_name)s'],
        'PATCH': ['%(app_label)s.view_%(model_name)s'],
        'DELETE': ['%(app_label)s.view_%(model_name)s'],
    }
