# -*- coding: utf-8 -*-
"""
Admin registration for Workspace.

CR-8 §8.1.
"""
from __future__ import annotations

from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from koalixcrm.core.admin.workspace_scoped_admin import SuperuserManagedAdmin
from koalixcrm.core.models.workspace import Workspace


@admin.register(Workspace)
class WorkspaceAdmin(SuperuserManagedAdmin, admin.ModelAdmin):
    workspace_lookup = 'pk'
    list_display = ('name', 'id', 'organization', 'oidc_tenant', 'color', 'is_active', 'date_added')
    search_fields = ('name', 'organization__party_ptr__matchcode')
    readonly_fields = ('date_added', 'last_modified')
    fieldsets = (
        (None, {
            'fields': ('name', 'organization', 'color', 'oidc_tenant', 'is_active'),
        }),
        (_('Timestamps'), {
            'fields': ('date_added', 'last_modified'),
            'classes': ('collapse',),
        }),
    )
