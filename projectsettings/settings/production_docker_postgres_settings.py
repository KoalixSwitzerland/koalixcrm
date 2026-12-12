"""
Django settings for koalixcrm in production, driven only by environment variables.

Database (``SQL_*``), ``SECRET_KEY``, ``DEBUG`` and ``DJANGO_ALLOWED_HOSTS`` keep
the names of the 1.14 operator image. The settings of the v2 services (object
storage, OIDC, ``SITE_URL``) come from ``v2_service_settings``, shared with the
development settings; the OIDC audience settings come from ``base_settings``.

The module contains no operator-specific value. Without ``SECRET_KEY`` the import
fails; ``DEBUG`` is off unless switched on; ``ALLOWED_HOSTS`` defaults to
``['localhost']``.
"""

import os
import re

from django.core.exceptions import ImproperlyConfigured

from .base_settings import *  # noqa: F401,F403
from .v2_service_settings import *  # noqa: F401,F403

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured("The environment variable SECRET_KEY is required and must not be empty.")

DEBUG = os.environ.get("DEBUG", "").strip().lower() in ("true", "1", "yes")

ALLOWED_HOSTS = [host for host in re.split(r"[,\s]+", os.environ.get("DJANGO_ALLOWED_HOSTS", "")) if host] or [
    "localhost"
]

DATABASES = {
    "default": {
        "ENGINE": os.environ.get("SQL_ENGINE", "django.db.backends.postgresql"),
        "NAME": os.environ.get("SQL_DATABASE", ""),
        "USER": os.environ.get("SQL_USER", ""),
        "PASSWORD": os.environ.get("SQL_PASSWORD", ""),
        "HOST": os.environ.get("SQL_HOST", ""),
        "PORT": os.environ.get("SQL_PORT", ""),
    }
}

GRAPPELLI_INDEX_DASHBOARD = "projectsettings.dashboard.CustomIndexDashboard"

KOALIXCRM_REST_API_AUTH = True
