# -*- coding: utf-8 -*-
"""Admin actions are offered to whoever holds every right they need.

Every action says with :func:`requires` what it creates, changes and deletes.
Django's ``permissions=`` is not enough for that, it asks for any of them. An
action without the declaration, for example one added by a plugin, is left to
superusers. Django refuses a posted action that it does not offer.
"""
from __future__ import annotations

from typing import Any, Callable

from django.contrib.admin.actions import delete_selected
from django.http import HttpRequest


def requires(*permissions: str | Callable[[Any], Any]) -> Callable:
    """Declare the rights of an action. A callable is given the model admin and
    returns permissions."""
    def decorate(action: Callable) -> Callable:
        action.required_permissions = permissions
        return action
    return decorate


def permissions_of(model_admin: Any, action: Callable) -> list[str] | None:
    declared = getattr(action, 'required_permissions', None)
    if declared is None:
        return None
    permissions: list[str] = []
    for entry in declared:
        permissions.extend(entry(model_admin) if callable(entry) else [entry])
    return permissions


class ActionPermissionsMixin:
    def get_actions(self, request: HttpRequest) -> dict:
        actions = super().get_actions(request)
        if request.user.is_superuser:
            return actions
        for name, (function, _name, _description) in list(actions.items()):
            # Django's own action checks the delete right itself.
            if function is delete_selected:
                continue
            permissions = permissions_of(self, function)
            if permissions is None or not request.user.has_perms(permissions):
                del actions[name]
        return actions
