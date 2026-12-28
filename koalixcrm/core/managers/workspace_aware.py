# -*- coding: utf-8 -*-
"""
WorkspaceAwareManager and context helpers.

CR-9 §9.2.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Iterator

from django.db import models
from django.db.models import Q

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser
    from django.db.models import QuerySet

    from koalixcrm.core.models.workspace import Workspace

_active_workspace: ContextVar['Workspace | None'] = ContextVar(
    '_active_workspace', default=None
)

#: In force for a caller without any workspace: only shared rows are visible.
_NO_WORKSPACE = object()

_in_request: ContextVar[bool] = ContextVar('_in_request', default=False)


class WorkspaceContextMissing(Exception):
    """Raised by WorkspaceAwareManager when raise_on_missing_context=True and no workspace is active."""


def activate_workspace(ws: 'Workspace') -> None:
    _active_workspace.set(ws)


def activate_no_workspace() -> None:
    _active_workspace.set(_NO_WORKSPACE)


def deactivate_workspace() -> None:
    _active_workspace.set(None)


def get_active_workspace() -> 'Workspace | None':
    active = _active_workspace.get()
    return None if active is _NO_WORKSPACE else active


def has_workspace_context() -> bool:
    """False where nothing decides about a workspace, as in a command or a task.

    A request without a workspace has a context: there is none to act in.
    """
    return _in_request.get() or _active_workspace.get() is not None


@contextmanager
def request_context() -> Iterator[None]:
    token = _in_request.set(True)
    try:
        yield
    finally:
        _in_request.reset(token)


@contextmanager
def workspace_context(ws: 'Workspace') -> Iterator['Workspace']:
    token = _active_workspace.set(ws)
    try:
        yield ws
    finally:
        _active_workspace.reset(token)


@contextmanager
def all_workspaces() -> Iterator[None]:
    """Suspend the ambient workspace scope for the duration of the block.

    The inverse of :func:`workspace_context`: inside it, every
    :class:`WorkspaceAwareManager` behaves as an ordinary manager again.

    Needed by code that has been *told* which workspace to answer about — the
    URL-supplied ``workspace_id`` of the authorization layer — rather than
    inheriting one from the request. There the ambient scope can only narrow
    the answer, never correct it, and narrowing it would be silent.
    """
    token = _active_workspace.set(None)
    try:
        yield
    finally:
        _active_workspace.reset(token)


class WorkspaceAwareManager(models.Manager):
    raise_on_missing_context: bool = False

    def get_queryset(self) -> 'QuerySet':
        qs = super().get_queryset()
        active = _active_workspace.get()
        if active is _NO_WORKSPACE:
            return qs.filter(workspace__isnull=True)
        if active is not None:
            return qs.filter(self._restriction(active))
        if self.raise_on_missing_context:
            raise WorkspaceContextMissing(
                "No active workspace set. Use activate_workspace() or workspace_context()."
            )
        return qs

    def _restriction(self, workspace: 'Workspace') -> Q:
        return Q(workspace=workspace)

    def visible_to(self, user: 'AbstractBaseUser') -> 'QuerySet':
        from koalixcrm.core.access import user_workspaces
        return self.filter(workspace__in=user_workspaces(user))


class OwnOrSharedManager(WorkspaceAwareManager):
    """For models that also have rows without a workspace, shared by all."""

    def _restriction(self, workspace: 'Workspace') -> Q:
        return Q(workspace=workspace) | Q(workspace__isnull=True)
