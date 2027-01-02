# -*- coding: utf-8 -*-
"""
Shared mixin to make a DRF ViewSet workspace-aware.

The workspace in force is decided by ``WorkspaceContextMiddleware``, which
gives the ``<workspace_id>`` URL segment precedence over the session
(REQ-0028). This mixin only consumes that decision; it re-reads the URL kwarg
solely so it still behaves correctly when the middleware is not installed
(bare ``APIRequestFactory`` tests, embedders running a reduced stack).

There is no fallback workspace. A read must never create a tenant row, and a
substituted tenant is a wrong answer rather than a lenient one: where no
authorized workspace can be determined the answer is 403 (AC-10). Whether the
caller may reach the workspace at all is not decided here either — that is
``WorkspaceMembershipPermission``, injected centrally in ``CoreConfig.ready()``.

Inheriting ViewSets get:
  * ``get_queryset()`` filtered to that workspace — for *every* caller,
    unrestricted actors included: passing the authorization gate does not
    widen the data space (AC-9).
  * ``perform_create()`` / ``perform_update()`` that refuse references into
    another workspace and stamp ``workspace`` so serializer ``create()``
    methods can pick it up via ``validated_data``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q
from rest_framework.exceptions import PermissionDenied, ValidationError

from koalixcrm.core.own_rows import action_of_method, names_another_user, restrict_to_own
from koalixcrm.shared.workspace_guard import (
    FOREIGN_REFERENCE_MESSAGE,
    foreign_references,
    own_or_shared,
)

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from rest_framework.serializers import BaseSerializer

    from koalixcrm.core.models.workspace import Workspace


class WorkspaceScopedViewSetMixin:
    """Mixin for ViewSets backing WorkspaceScopedModel resources."""

    def _resolve_workspace(self) -> Workspace | None:
        from koalixcrm.core.models.workspace import Workspace

        active = getattr(self.request, 'active_workspace', None)
        if active is not None:
            return active

        ws_id = (getattr(self, 'kwargs', None) or {}).get('workspace_id')
        if ws_id is None:
            return None

        try:
            return Workspace.objects.filter(pk=ws_id, is_active=True).first()
        except (TypeError, ValueError):
            return None

    #: Path from the served model to its workspace.
    workspace_lookup = 'workspace'

    def get_queryset(self) -> QuerySet:
        qs = super().get_queryset()
        active = self._resolve_workspace()
        if active is None:
            return qs.none()
        action = action_of_method(self.request.method)
        return restrict_to_own(qs.filter(self._visible_in(active)), self.request.user, action)

    def _visible_in(self, workspace: Workspace) -> Q:
        return Q(**{self.workspace_lookup: workspace})

    def perform_create(self, serializer: BaseSerializer) -> None:
        self._save_in_workspace(serializer)

    def perform_update(self, serializer: BaseSerializer) -> None:
        self._save_in_workspace(serializer)

    def _save_in_workspace(self, serializer: BaseSerializer) -> None:
        active = self._resolve_workspace()
        if active is None:
            # Reached only if a route without a `workspace_id` kwarg mounts a
            # workspace-scoped resource; there is no tenant to attribute the
            # row to, and inventing one is what AC-10 forbids.
            raise PermissionDenied('No authorized workspace for this request.')
        self._refuse_foreign_references(serializer, active)
        action = 'add' if serializer.instance is None else 'change'
        if names_another_user(self.request.user, serializer.Meta.model, serializer.validated_data, action):
            raise PermissionDenied('Your role allows only rows of your own.')
        serializer.save(**self._server_values(serializer, active))

    def _refuse_foreign_references(self, serializer: BaseSerializer, workspace: Workspace) -> None:
        bad = foreign_references(
            serializer.Meta.model, serializer.validated_data, workspace, serializer.instance)
        if bad:
            raise ValidationError({name: [FOREIGN_REFERENCE_MESSAGE] for name in bad})

    def _server_values(self, serializer: BaseSerializer, workspace: Workspace) -> dict:
        """The values the backend decides, whatever the client sent."""
        # A model reached through a relation has no workspace of its own.
        return {'workspace': workspace} if self.workspace_lookup == 'workspace' else {}


class OwnOrSharedViewSetMixin(WorkspaceScopedViewSetMixin):
    """For models with rows per workspace and rows shared by all of them.
    Who may write shared rows is decided by ``SharedMasterDataPermission``."""

    def _visible_in(self, workspace: Workspace) -> Q:
        return own_or_shared(workspace)

    def _server_values(self, serializer: BaseSerializer, workspace: Workspace) -> dict:
        # A change keeps what the row is; a new row always belongs to the caller.
        if serializer.instance is not None:
            return {}
        return {'workspace': workspace, 'scope': 'WORKSPACE'}
