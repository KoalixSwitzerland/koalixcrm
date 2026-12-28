# -*- coding: utf-8 -*-
"""Admin for `AttributeGroup` (ADR-0004). Hybrid scope (global/workspace):
superusers also create GLOBAL-scope (workspace=None) rows here."""
from __future__ import annotations

from django.contrib import admin

from koalixcrm.core.admin.workspace_scoped_admin import SharedMasterDataAdmin, WorkspaceScopedModelAdmin
from koalixcrm.products.models.attribute_group import AttributeGroup


@admin.register(AttributeGroup)
class AttributeGroupAdmin(SharedMasterDataAdmin, WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('key', 'name', 'scope', 'workspace')
    list_filter = ('scope', 'workspace')
    search_fields = ('key', 'name')
