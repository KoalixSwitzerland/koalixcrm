"""Settings of the 1.14.x side of the upgrade test (ADR-0026 §33).

Owned by the test, not by the 1.14.x tag. It inherits the base settings of the tag and reads ``DATABASES`` from the
same ``SQL_*`` variables the v2 side uses, so both generations see one database. The tag's own checkout is on
``PYTHONPATH`` while this module runs; nothing of the v2 repository is.
"""
import os

from projectsettings.settings.base_settings import *  # noqa: F401,F403

SECRET_KEY = "upgrade-test-only-not-a-secret"
DEBUG = False
ALLOWED_HOSTS = ["*"]

_ENGINE = os.environ.get("SQL_ENGINE", "django.db.backends.sqlite3")

DATABASES = {
    "default": {
        "ENGINE": _ENGINE,
        "NAME": os.environ["SQL_DATABASE"],
        "USER": os.environ.get("SQL_USER", ""),
        "PASSWORD": os.environ.get("SQL_PASSWORD", ""),
        "HOST": os.environ.get("SQL_HOST", ""),
        "PORT": os.environ.get("SQL_PORT", ""),
    }
}
