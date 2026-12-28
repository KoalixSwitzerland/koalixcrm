# -*- coding: utf-8 -*-
"""The permissions of each role, collected from the policy of every app.

Permissions are given as ``<app label>.<codename>``, as ``has_perm`` takes them.
"""
from __future__ import annotations

from functools import cache
from importlib import import_module
from types import ModuleType

from django.apps import AppConfig, apps

#: The service account of our own services. It is not a role that anybody can be given.
SYSTEM = 'system'


def koalixcrm_app_configs() -> list[AppConfig]:
    """The installed koalixcrm apps that have models."""
    return [
        config for config in apps.get_app_configs()
        if config.name.startswith('koalixcrm.') and list(config.get_models())
    ]


@cache
def koalixcrm_app_labels() -> frozenset[str]:
    return frozenset(config.label for config in apps.get_app_configs() if config.name.startswith('koalixcrm.'))


def policy_module(config: AppConfig) -> ModuleType | None:
    name = f'{config.name}.permission_policy'
    try:
        return import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name:
            raise
        return None


def policy_modules() -> dict[str, ModuleType]:
    """App label to policy module."""
    modules = {config.label: policy_module(config) for config in koalixcrm_app_configs()}
    return {label: module for label, module in modules.items() if module is not None}


@cache
def permissions_for_role(role: str) -> frozenset[str]:
    return frozenset(
        f'{label}.{codename}'
        for label, module in policy_modules().items()
        for codename in module.TABLE.permissions_for_role(role)
    )


@cache
def own_rows_for_role(role: str) -> frozenset[str]:
    """The permissions of ``role`` that reach only rows belonging to the user."""
    return frozenset(
        f'{label}.{codename}'
        for label, module in policy_modules().items()
        for codename in module.TABLE.own_rows_for_role(role)
    )


@cache
def calculated_models() -> frozenset[type]:
    """The models whose rows are worked out from other rows and go with them."""
    return frozenset(
        apps.get_model(label, name)
        for label, module in policy_modules().items()
        for name in module.TABLE.calculated_model_names()
    )


def own_rows_path(model: type) -> str | None:
    """The path from a row of ``model`` to the user it belongs to."""
    module = policy_modules().get(model._meta.app_label)
    return getattr(module, 'OWN_ROWS_PATHS', {}).get(model._meta.model_name)
