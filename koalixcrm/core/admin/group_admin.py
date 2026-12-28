# -*- coding: utf-8 -*-
"""Group admin: managed by superusers, explains the names and locks projected permissions."""
from __future__ import annotations

from typing import Any

from django import forms
from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as DjangoGroupAdmin
from django.contrib.auth.models import Group
from django.utils.translation import gettext_lazy as _

from koalixcrm.core.admin.workspace_scoped_admin import SuperuserWritesAdmin
from koalixcrm.core.group_namespace import validate_group_rename
from koalixcrm.core.role_projection import is_projected_name


class GroupForm(forms.ModelForm):
    class Meta:
        model = Group
        fields = '__all__'
        help_texts = {
            'name': _(
                'A group that holds a role in a workspace must be named koalixcrm:<workspace id>:<name>, '
                'for example koalixcrm:1:admin. Renaming a group to a name that starts with koalixcrm: or '
                'oidc: removes at once the permissions that were given to it by hand.'
            ),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        field = self.fields.get('permissions')
        if field is not None and self.instance.pk and is_projected_name(self.instance.name):
            field.disabled = True
            field.help_text = _('The permissions of this group follow from its roles in workspaces.')

    def clean(self) -> dict:
        cleaned = super().clean()
        # Also for a group that gets such a name only now: nothing picked by
        # hand is written, the roles decide after the save.
        if 'permissions' in cleaned and is_projected_name(cleaned.get('name', '')):
            cleaned['permissions'] = self.instance.permissions.all() if self.instance.pk else []
        return cleaned

    def clean_name(self) -> str:
        name = self.cleaned_data['name']
        validate_group_rename(self.instance, name)
        return name


class GroupAdmin(SuperuserWritesAdmin, DjangoGroupAdmin):
    form = GroupForm


if admin.site.is_registered(Group):
    admin.site.unregister(Group)
admin.site.register(Group, GroupAdmin)
