# -*- coding: utf-8 -*-
"""Keep the group permissions and the role caches in step with the roles."""
from __future__ import annotations

from typing import Any

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.management import create_permissions
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import connections, router, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save
from django.dispatch import receiver

from koalixcrm.core import role_projection
from koalixcrm.core.auth_backends import expire_role_cache
from koalixcrm.core.models.access import RoleInWorkspace
from koalixcrm.core.models.service_account_grant import ServiceAccountGrant
from koalixcrm.core.models.workspace import Workspace
from koalixcrm.core.role_policy import koalixcrm_app_configs, koalixcrm_app_labels

LOCKED_MESSAGE = 'The permissions of this group follow from its roles in workspaces.'


@receiver(pre_save, sender=RoleInWorkspace, dispatch_uid='core.role_previous_group')
def remember_previous_group(sender: Any, instance: RoleInWorkspace, raw: bool = False, **kwargs: Any) -> None:
    instance._previous_group_id = None
    if not raw and instance.pk is not None:
        instance._previous_group_id = sender.objects.filter(pk=instance.pk).values_list(
            'group_id', flat=True).first()


@receiver(post_save, sender=RoleInWorkspace, dispatch_uid='core.role_saved')
def project_saved_role(sender: Any, instance: RoleInWorkspace, raw: bool = False, **kwargs: Any) -> None:
    expire_role_cache()
    if not raw:
        role_projection.project_after_commit(instance.group_id, instance._previous_group_id)


@receiver(post_delete, sender=RoleInWorkspace, dispatch_uid='core.role_deleted')
def project_deleted_role(sender: Any, instance: RoleInWorkspace, **kwargs: Any) -> None:
    expire_role_cache()
    role_projection.project_after_commit(instance.group_id)


@receiver(post_save, sender=Group, dispatch_uid='core.group_saved')
def project_saved_group(sender: Any, instance: Group, raw: bool = False, **kwargs: Any) -> None:
    if not raw and role_projection.is_projected_name(instance.name):
        role_projection.project_after_commit(instance.pk)


@receiver(post_save, sender=Workspace, dispatch_uid='core.workspace_role_groups')
def create_role_groups(
    sender: Any, instance: Workspace, created: bool = False, raw: bool = False, **kwargs: Any
) -> None:
    expire_role_cache()
    if created and not raw:
        transaction.on_commit(lambda: role_projection.ensure_role_groups([instance.pk]))


@receiver(post_save, sender=ServiceAccountGrant, dispatch_uid='core.service_account_saved')
@receiver(post_delete, sender=ServiceAccountGrant, dispatch_uid='core.service_account_deleted')
def expire_on_service_account(sender: Any, **kwargs: Any) -> None:
    expire_role_cache()


@receiver(m2m_changed, sender=get_user_model().groups.through, dispatch_uid='core.membership_changed')
def expire_on_membership(sender: Any, **kwargs: Any) -> None:
    expire_role_cache()


@receiver(m2m_changed, sender=Group.permissions.through, dispatch_uid='core.locked_group_permissions')
def refuse_manual_permissions(
    sender: Any, instance: Any, action: str, reverse: bool, pk_set: set | None, **kwargs: Any
) -> None:
    """Only the projection writes the permissions of a projected group."""
    if action not in ('pre_add', 'pre_remove', 'pre_clear') or role_projection.is_projecting():
        return
    if action != 'pre_clear' and not pk_set:
        return
    if not reverse:
        names = [instance.name]
    else:
        # The other side of the relation: ``instance`` is a permission.
        groups = instance.group_set.all() if action == 'pre_clear' else Group.objects.filter(pk__in=pk_set)
        names = list(groups.values_list('name', flat=True))
    if any(role_projection.is_projected_name(name) for name in names):
        raise PermissionDenied(LOCKED_MESSAGE)


def project_after_migrate(sender: Any, using: str, **kwargs: Any) -> None:
    """Runs once, at the signal of the last app, when all tables and models are there."""
    last = [config for config in apps.get_app_configs() if config.models_module is not None][-1]
    if sender.label != last.label or using != router.db_for_write(RoleInWorkspace):
        return
    if RoleInWorkspace._meta.db_table not in connections[using].introspection.table_names():
        return
    # After a migration to an earlier state the models do not fit the tables.
    executor = MigrationExecutor(connections[using])
    ours = [leaf for leaf in executor.loader.graph.leaf_nodes() if leaf[0] in koalixcrm_app_labels()]
    if executor.migration_plan(ours):
        return
    # Django creates the permissions app by app, so the later ones are still missing.
    state = kwargs.get('apps', apps)
    for config in koalixcrm_app_configs():
        create_permissions(config, verbosity=0, using=using, apps=state)
    role_projection.ensure_role_groups(Workspace.objects.values_list('pk', flat=True))
    role_projection.project_groups()
