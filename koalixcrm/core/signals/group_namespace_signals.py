# -*- coding: utf-8 -*-
"""Check the group names of workspace roles on every ``save()``.

Forms already run the same functions and show the message next to the field.
These receivers cover commands, scripts and the shell. Fixtures (``raw``) are
left out, because the rows they refer to may not be loaded yet.
"""
from __future__ import annotations

from typing import Any

from django.contrib.auth.models import Group
from django.db.models.signals import pre_save
from django.dispatch import receiver

from koalixcrm.core.group_namespace import validate_group_rename
from koalixcrm.core.models.access import RoleInWorkspace
from koalixcrm.core.models.oidc_tenant import OidcTenant
from koalixcrm.core.models.workspace import Workspace


@receiver(pre_save, sender=RoleInWorkspace, dispatch_uid='core.role_in_workspace_group_name')
def check_group_of_role(sender: Any, instance: RoleInWorkspace, raw: bool = False, **kwargs: Any) -> None:
    if not raw:
        instance.validate_group_name()


@receiver(pre_save, sender=Group, dispatch_uid='core.group_rename')
def check_group_rename(sender: Any, instance: Group, raw: bool = False, **kwargs: Any) -> None:
    if not raw:
        validate_group_rename(instance, instance.name)


@receiver(pre_save, sender=Workspace, dispatch_uid='core.workspace_oidc_tenant')
def check_tenant_of_workspace(sender: Any, instance: Workspace, raw: bool = False, **kwargs: Any) -> None:
    if not raw:
        instance.validate_oidc_tenant()


@receiver(pre_save, sender=OidcTenant, dispatch_uid='core.oidc_tenant_alias')
def check_alias_of_tenant(sender: Any, instance: OidcTenant, raw: bool = False, **kwargs: Any) -> None:
    if not raw:
        instance.validate_alias()
