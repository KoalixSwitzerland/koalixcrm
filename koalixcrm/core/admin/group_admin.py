# -*- coding: utf-8 -*-
"""Group admin that explains and checks the names of groups with a role."""
from __future__ import annotations

from django import forms
from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as DjangoGroupAdmin
from django.contrib.auth.models import Group
from django.utils.translation import gettext_lazy as _

from koalixcrm.core.group_namespace import validate_group_rename


class GroupForm(forms.ModelForm):
    class Meta:
        model = Group
        fields = '__all__'
        help_texts = {
            'name': _(
                'A group that holds a role in a workspace must be named koalixcrm:<workspace id>:<name>, '
                'for example koalixcrm:1:admin.'
            ),
        }

    def clean_name(self) -> str:
        name = self.cleaned_data['name']
        validate_group_rename(self.instance, name)
        return name


class GroupAdmin(DjangoGroupAdmin):
    form = GroupForm


if admin.site.is_registered(Group):
    admin.site.unregister(Group)
admin.site.register(Group, GroupAdmin)
