# -*- coding: utf-8 -*-
"""
Access-control models: Role enum, RoleInWorkspace.

CR-8 §8.2 – §8.3.  Object-level grants (RoleOnObject) are deferred to CR-10.
"""
from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils.translation import gettext_lazy as _

from koalixcrm.core.group_namespace import validate_role_group_name


class Role(models.TextChoices):
    ADMIN           = 'admin',           _('Admin')
    SALES           = 'sales',           _('Sales')
    PURCHASING      = 'purchasing',      _('Purchasing')
    WAREHOUSE       = 'warehouse',       _('Warehouse')
    ACCOUNTING      = 'accounting',      _('Accounting')
    PRODUCT_DATA    = 'product_data',    _('Product Data')
    PROJECT_MANAGER = 'project_manager', _('Project Management')
    EMPLOYEE        = 'employee',        _('Employee')
    VIEWER          = 'viewer',          _('Viewer')


class RoleInWorkspaceQuerySet(models.QuerySet):
    """The bulk writes send no signals, so they do the work of the receivers."""

    def update(self, **kwargs: Any) -> int:
        from koalixcrm.core.auth_backends import expire_role_cache
        from koalixcrm.core.role_projection import project_after_commit

        with transaction.atomic(using=self.db):
            before = list(self.values_list('pk', 'group_id'))
            count = super().update(**kwargs)
            rows = self.model._base_manager.using(self.db).filter(pk__in=[pk for pk, _group_id in before])
            if {'group', 'group_id', 'workspace', 'workspace_id'} & kwargs.keys():
                # Raising here rolls the update back.
                for role_row in rows.select_related('group', 'workspace'):
                    role_row.validate_group_name()
            after = rows.values_list('group_id', flat=True)
            expire_role_cache()
            project_after_commit(*(group_id for _pk, group_id in before), *after)
        return count

    def bulk_create(self, objs: Any, *args: Any, **kwargs: Any) -> list[RoleInWorkspace]:
        from koalixcrm.core.auth_backends import expire_role_cache
        from koalixcrm.core.role_projection import project_after_commit

        objs = list(objs)
        for obj in objs:
            obj.validate_group_name()
        with transaction.atomic(using=self.db):
            created = super().bulk_create(objs, *args, **kwargs)
            expire_role_cache()
            project_after_commit(*(obj.group_id for obj in objs))
        return created


class RoleInWorkspace(models.Model):
    """Workspace-level grant: which groups can access a workspace and at what role.

    Subject is a Django auth Group (not a User directly). Users gain access
    by membership in the group. The name of the group decides in which
    workspaces it can hold a role, see ``koalixcrm.core.group_namespace``.

    CR-8 §8.3.
    """

    objects = RoleInWorkspaceQuerySet.as_manager()

    group = models.ForeignKey(
        'auth.Group',
        on_delete=models.CASCADE,
        related_name='workspace_roles',
        db_index=True,
        verbose_name=_('Group'),
        help_text=_(
            'Group whose members hold this role in the workspace. Its name must be '
            'koalixcrm:<workspace id>:<name>, or oidc:<tenant alias>:<name> for a group from the '
            'OIDC tenant of the workspace.'
        ),
    )
    workspace = models.ForeignKey(
        'core.Workspace',
        on_delete=models.CASCADE,
        related_name='group_role_assignments',
        verbose_name=_('Workspace'),
    )
    role = models.CharField(
        max_length=64,
        choices=Role.choices,
        verbose_name=_('Role'),
    )

    def validate_group_name(self) -> None:
        if self.group_id and self.workspace_id:
            validate_role_group_name(self.group.name, self.workspace)

    def clean(self) -> None:
        super().clean()
        try:
            self.validate_group_name()
        except ValidationError as error:
            raise ValidationError({'group': error.messages}) from error

    def __str__(self) -> str:
        return f'{self.group.name} \u2192 {self.workspace.name} ({self.get_role_display()})'

    class Meta:
        app_label = 'core'
        db_table = 'crm_roleinworkspace'
        verbose_name = _('Role in Workspace')
        verbose_name_plural = _('Roles in Workspace')
        unique_together = [('group', 'workspace', 'role')]
