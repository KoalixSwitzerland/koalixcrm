# -*- coding: utf-8 -*-
"""Accounts are managed by superusers only: whoever may edit a user could turn
any account into a superuser."""
from __future__ import annotations

from django.contrib import admin
from django.contrib.auth import get_user_model

from koalixcrm.core.admin.workspace_scoped_admin import SuperuserWritesAdmin

User = get_user_model()

if admin.site.is_registered(User):
    # Keeps the admin class of the project, whichever it is.
    registered = type(admin.site._registry[User])
    if not issubclass(registered, SuperuserWritesAdmin):
        admin.site.unregister(User)
        admin.site.register(User, type(f'Superuser{registered.__name__}', (SuperuserWritesAdmin, registered), {}))
