# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.contrib import admin
from django.contrib.contenttypes.admin import GenericTabularInline
from django.http import HttpRequest

from koalixcrm.reporting.models.generic_project_link import GenericProjectLink


class GenericLinkInlineAdminView(admin.TabularInline):
    model = GenericProjectLink
    readonly_fields = ('project_link_type',
                       'content_type',
                       'object_id',
                       'date_of_creation',
                       'last_modified_by')
    extra = 0

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False


class InlineGenericProjectLinkAdmin(GenericTabularInline):
    """Links from projects to the object of the page."""
    model = GenericProjectLink
    fields = ('project',
              'project_link_type',
              'date_of_creation',
              'last_modified_by')
    readonly_fields = ('date_of_creation',
                       'last_modified_by')
    extra = 0

    def get_formset(self, request: HttpRequest, obj: Any = None, **kwargs: Any) -> type:
        formset = super().get_formset(request, obj, **kwargs)

        class StampedForm(formset.form):
            def clean(self) -> Any:
                self.instance.last_modified_by = request.user
                return super().clean()

        formset.form = StampedForm
        return formset

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False
