# -*- coding: utf-8 -*-
"""Duplicate attribute keys: a 400 on ``key``. DRF derives no validator for it,
because ``workspace`` is not an input field."""
from __future__ import annotations

from django.utils.translation import gettext as _
from rest_framework import serializers


class UniqueKeyInWorkspaceMixin:
    def validate_key(self, value: str) -> str:
        if self.instance is not None:
            workspace = self.instance.workspace
        else:
            workspace = getattr(self.context.get('request'), 'active_workspace', None)
        rows = self.Meta.model._base_manager.filter(workspace=workspace, key=value)
        if self.instance is not None:
            rows = rows.exclude(pk=self.instance.pk)
        if rows.exists():
            raise serializers.ValidationError(_('This key is already in use.'))
        return value
