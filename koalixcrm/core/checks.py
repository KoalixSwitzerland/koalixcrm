# -*- coding: utf-8 -*-
"""System checks of the role permissions."""
from __future__ import annotations

from collections import Counter
from typing import Any

from django.conf import settings
from django.core.checks import Error, register

from koalixcrm.core.auth_backends import BACKEND
from koalixcrm.core.role_policy import koalixcrm_app_configs, policy_module

MIDDLEWARE = 'koalixcrm.core.middleware.workspace_context.WorkspaceContextMiddleware'

#: The list `CoreConfig.ready()` set because the configured one did not start
#: with the role backend.
backend_list_as_installed: list | None = None


@register()
def check_configuration(app_configs: Any, **kwargs: Any) -> list[Error]:
    errors = []
    backends = settings.AUTHENTICATION_BACKENDS
    if backends is backend_list_as_installed or list(backends[:1]) != [BACKEND]:
        errors.append(Error(
            f'{BACKEND} must be the first entry of AUTHENTICATION_BACKENDS.',
            id='core.E010',
        ))
    if MIDDLEWARE not in settings.MIDDLEWARE:
        errors.append(Error(
            f'MIDDLEWARE must contain {MIDDLEWARE}.',
            hint='Without it no request has a workspace and the API refuses every call.',
            id='core.E011',
        ))
    return errors


@register()
def check_policies(app_configs: Any, **kwargs: Any) -> list[Error]:
    errors = []
    for config in koalixcrm_app_configs():
        module = policy_module(config)
        if module is None:
            errors.append(Error(f'{config.name} has no permission_policy module.', id='core.E012'))
            continue
        errors.extend(policy_errors(config, module.TABLE))
    return errors


def policy_errors(config: Any, table: Any) -> list[Error]:
    """What the policy of one app says wrong about the models of the app."""
    where = f'{config.name}.permission_policy'
    models = {model._meta.model_name: model for model in config.get_models()}
    rows = Counter(table.model_names())
    errors = [
        Error(f'{where}: {model._meta.label} stands in {rows[name]} rows, it must stand in one.', id='core.E013')
        for name, model in models.items() if rows[name] != 1
    ]
    named = set(rows) | {codename.partition('_')[2] for codename in table.system}
    errors.extend(
        Error(f'{where} names the unknown model {name}.', id='core.E014')
        for name in sorted(named - set(models))
    )
    return errors
