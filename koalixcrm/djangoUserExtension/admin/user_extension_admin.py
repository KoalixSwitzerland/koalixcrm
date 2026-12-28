# -*- coding: utf-8 -*-
from __future__ import annotations

from django.contrib import admin

from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.djangoUserExtension.models.template_set import (
    OptionTemplateSet,
    TemplateSet,
)
from koalixcrm.djangoUserExtension.models.user_extension import (
    OptionUserExtension,
    UserAddressAssignment,
    UserEmailAssignment,
    UserExtension,
    UserPhoneAssignment,
)

admin.site.register(UserExtension, OptionUserExtension)
admin.site.register(TemplateSet, OptionTemplateSet)


@admin.register(UserAddressAssignment)
class UserAddressAssignmentAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('id', 'user', 'address', 'purpose', 'is_primary', 'valid_from', 'valid_to')
    list_filter = ('purpose', 'is_primary', 'workspace')
    raw_id_fields = ('user', 'address')


@admin.register(UserPhoneAssignment)
class UserPhoneAssignmentAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('id', 'user', 'phone_number', 'purpose', 'is_primary', 'valid_from', 'valid_to')
    list_filter = ('purpose', 'is_primary', 'workspace')
    raw_id_fields = ('user', 'phone_number')


@admin.register(UserEmailAssignment)
class UserEmailAssignmentAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('id', 'user', 'email', 'purpose', 'is_primary', 'valid_from', 'valid_to')
    list_filter = ('purpose', 'is_primary', 'workspace')
    raw_id_fields = ('user', 'email')
