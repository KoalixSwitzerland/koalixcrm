# -*- coding: utf-8 -*-
"""projectsettings.settings.production_docker_postgres_settings (REQ-0047)."""

import importlib
import sys

import pytest
from django.core.exceptions import ImproperlyConfigured

MODULE = "projectsettings.settings.production_docker_postgres_settings"
VARIABLES = [
    "SECRET_KEY",
    "DEBUG",
    "DJANGO_ALLOWED_HOSTS",
    "SQL_ENGINE",
    "SQL_DATABASE",
    "SQL_USER",
    "SQL_PASSWORD",
    "SQL_HOST",
    "SQL_PORT",
    "S3_ENDPOINT_URL",
    "S3_PDF_BUCKET",
    "S3_MEDIA_BUCKET",
    "S3_PUBLIC_ENDPOINT_URL",
    "PRESIGNED_DOWNLOAD_URL_EXPIRY",
    "ADMIN_OIDC_ISSUER",
    "ADMIN_OIDC_CLIENT_ID",
    "ADMIN_OIDC_CLIENT_SECRET",
    "CELERY_WORKER_M2M_OIDC_ISSUER",
    "CELERY_WORKER_M2M_CLIENT_ID",
    "CELERY_WORKER_M2M_CLIENT_SECRET",
    "OIDC_ISSUER",
    "OIDC_ACCEPTED_AUDIENCES",
    "M2M_MICROSERVICE_GROUP_NAME",
    "SITE_URL",
]


@pytest.fixture
def load(monkeypatch):
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)

    def _load(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        for name in (MODULE, "projectsettings.settings.v2_service_settings", "projectsettings.settings.base_settings"):
            sys.modules.pop(name, None)
        return importlib.import_module(MODULE)

    yield _load
    for name in (MODULE, "projectsettings.settings.v2_service_settings", "projectsettings.settings.base_settings"):
        sys.modules.pop(name, None)


def test_secret_key_is_mandatory_and_named(load):
    with pytest.raises(ImproperlyConfigured, match="SECRET_KEY"):
        load()


def test_empty_secret_key_fails(load):
    with pytest.raises(ImproperlyConfigured, match="SECRET_KEY"):
        load(SECRET_KEY="")


def test_error_does_not_leak_the_value(load):
    load(SECRET_KEY="s3cr3t-value")  # loads; nothing to leak
    with pytest.raises(ImproperlyConfigured) as info:
        load(SECRET_KEY="")
    assert "s3cr3t" not in str(info.value)


def test_defaults(load):
    settings = load(SECRET_KEY="k")
    assert settings.SECRET_KEY == "k"
    assert settings.DEBUG is False
    assert settings.ALLOWED_HOSTS == ["localhost"]
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"
    assert settings.S3_PDF_BUCKET == "koalixcrm-pdf-exports"
    assert settings.S3_MEDIA_BUCKET == settings.S3_PDF_BUCKET
    assert settings.PRESIGNED_DOWNLOAD_URL_EXPIRY == 300
    assert settings.SITE_URL == ""
    assert settings.S3_ENDPOINT_URL is None


@pytest.mark.parametrize(
    "value,expected",
    [
        ("true", True),
        ("TRUE", True),
        ("1", True),
        ("Yes", True),
        ("false", False),
        ("0", False),
        ("on", False),
        ("", False),
    ],
)
def test_debug_parsing(load, value, expected):
    assert load(SECRET_KEY="k", DEBUG=value).DEBUG is expected


@pytest.mark.parametrize(
    "raw", ["a.example b.example", "a.example,b.example", "a.example, b.example", " a.example  b.example,"]
)
def test_allowed_hosts_split_on_spaces_or_commas(load, raw):
    assert load(SECRET_KEY="k", DJANGO_ALLOWED_HOSTS=raw).ALLOWED_HOSTS == ["a.example", "b.example"]


def test_empty_allowed_hosts_falls_back_to_localhost(load):
    assert load(SECRET_KEY="k", DJANGO_ALLOWED_HOSTS="").ALLOWED_HOSTS == ["localhost"]


def test_database_variables(load):
    db = load(
        SECRET_KEY="k",
        SQL_ENGINE="django.db.backends.postgresql",
        SQL_DATABASE="d",
        SQL_USER="u",
        SQL_PASSWORD="p",
        SQL_HOST="h",
        SQL_PORT="5433",
    ).DATABASES["default"]
    assert db == {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "d",
        "USER": "u",
        "PASSWORD": "p",
        "HOST": "h",
        "PORT": "5433",
    }


def test_sqlite_engine_with_database_path_only(load, tmp_path):
    path = str(tmp_path / "x.sqlite3")
    settings = load(SECRET_KEY="k", SQL_ENGINE="django.db.backends.sqlite3", SQL_DATABASE=path)
    db = settings.DATABASES["default"]
    assert (db["ENGINE"], db["NAME"]) == ("django.db.backends.sqlite3", path)
    from django.db.utils import ConnectionHandler

    connection = ConnectionHandler(settings.DATABASES)["default"]
    assert connection.get_connection_params()["database"] == path


def test_service_settings_read_their_variables(load):
    env = {
        "S3_ENDPOINT_URL": "http://s3",
        "S3_PDF_BUCKET": "pdf",
        "S3_MEDIA_BUCKET": "media",
        "S3_PUBLIC_ENDPOINT_URL": "http://public",
        "PRESIGNED_DOWNLOAD_URL_EXPIRY": "60",
        "ADMIN_OIDC_ISSUER": "i1",
        "ADMIN_OIDC_CLIENT_ID": "c1",
        "ADMIN_OIDC_CLIENT_SECRET": "s1",
        "CELERY_WORKER_M2M_OIDC_ISSUER": "i2",
        "CELERY_WORKER_M2M_CLIENT_ID": "c2",
        "CELERY_WORKER_M2M_CLIENT_SECRET": "s2",
        "OIDC_ISSUER": "i3",
        "OIDC_ACCEPTED_AUDIENCES": "a, b",
        "M2M_MICROSERVICE_GROUP_NAME": "grp",
        "SITE_URL": "https://crm.example",
    }
    s = load(SECRET_KEY="k", **env)
    assert (s.S3_ENDPOINT_URL, s.S3_PDF_BUCKET, s.S3_MEDIA_BUCKET, s.S3_PUBLIC_ENDPOINT_URL) == (
        "http://s3",
        "pdf",
        "media",
        "http://public",
    )
    assert s.PRESIGNED_DOWNLOAD_URL_EXPIRY == 60
    assert (s.ADMIN_OIDC_ISSUER, s.ADMIN_OIDC_CLIENT_ID, s.ADMIN_OIDC_CLIENT_SECRET) == ("i1", "c1", "s1")
    assert (s.CELERY_WORKER_M2M_OIDC_ISSUER, s.CELERY_WORKER_M2M_CLIENT_ID, s.CELERY_WORKER_M2M_CLIENT_SECRET) == (
        "i2",
        "c2",
        "s2",
    )
    assert s.OIDC_ISSUER == "i3" and s.OIDC_ACCEPTED_AUDIENCES == ["a", "b"]
    assert s.M2M_MICROSERVICE_GROUP_NAME == "grp" and s.SITE_URL == "https://crm.example"


def test_wsgi_and_entrypoint_name_the_same_importable_module():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    assert MODULE in (root / "projectsettings" / "wsgi.py").read_text()
    assert f"DJANGO_SETTINGS_MODULE:-{MODULE}" in (root / "docker" / "prod" / "entrypoint.sh").read_text()
    assert importlib.util.find_spec(MODULE) is not None
