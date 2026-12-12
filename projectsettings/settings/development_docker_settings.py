"""
Django settings for koalixcrm project in Docker development environment.
Uses PostgreSQL, connects to ElasticMQ/MinIO/Keycloak via docker-compose.
"""

from .base_settings import *

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'modify_during_deployment')

DEBUG = os.environ.get('DJANGO_DEBUG', 'True').lower() in ('true', '1', 'yes')

ALLOWED_HOSTS = ['*']

# Database: PostgreSQL in Docker, with SQLite fallback
DB_CHOICE = os.environ.get('DB_CHOICE', 'postgresql')

if DB_CHOICE == 'sqlite3':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': os.environ.get('SQLITE_DB_FILE', os.path.join(BASE_DIR, 'db.sqlite3')),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('POSTGRES_DB', 'koalixcrm'),
            'USER': os.environ.get('POSTGRES_USER', 'koalixcrm'),
            'PASSWORD': os.environ.get('POSTGRES_PASSWORD', 'koalixcrm'),
            'HOST': os.environ.get('POSTGRES_HOST', 'postgres'),
            'PORT': os.environ.get('POSTGRES_PORT', '5432'),
        }
    }

GRAPPELLI_INDEX_DASHBOARD = 'projectsettings.dashboard.CustomIndexDashboard'

KOALIXCRM_REST_API_AUTH = True

# S3 storage, OIDC clients and SITE_URL: shared with the production settings.
from .v2_service_settings import *  # noqa: E402,F401,F403
