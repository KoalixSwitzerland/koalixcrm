"""State classification: reads ``django_migrations``, nothing else, only with SELECT."""

from __future__ import annotations

import enum

from django.db import DEFAULT_DB_ALIAS, connections

from . import messages
from .common import ClassificationError

V2_APPS = frozenset({"core", "contacts", "contract_object_management", "products", "reporting", "stock"})
V1_14_APP = "crm"
V1_14_LAST_MIGRATION = "0059_auto_20240329_2207"
MIGRATIONS_TABLE = "django_migrations"
# Tables that prove 1.14 data exists even when the migration history is missing.
V1_14_DATA_TABLES = ("crm_contact",)


class State(enum.Enum):
    EMPTY = "empty"
    V2 = "v2"
    V1_14 = "1.14"
    OLDER = "older"


def classify(connection=None) -> State:
    """Return exactly one state of the database.

    Reads only the columns ``app`` and ``name``, so the table layout before
    Django 1.9 (``id`` without PRIMARY KEY) is readable. Neither the
    ``MigrationRecorder`` nor ``ensure_schema`` is used because both write.
    Any failure raises ``ClassificationError`` (fail-closed).
    """
    connection = connection or connections[DEFAULT_DB_ALIAS]
    try:
        if MIGRATIONS_TABLE not in connection.introspection.table_names():
            return State.EMPTY
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT app, name FROM {MIGRATIONS_TABLE}")
            rows = cursor.fetchall()
    except Exception as exc:
        raise ClassificationError(messages.classification_failed_message()) from exc
    return _state_of(rows)


def _state_of(rows) -> State:
    apps = {app for app, _name in rows}
    if apps & V2_APPS:
        return State.V2
    if (V1_14_APP, V1_14_LAST_MIGRATION) in {(app, name) for app, name in rows}:
        return State.V1_14
    if V1_14_APP in apps:
        return State.OLDER
    return State.EMPTY


def has_v1_14_data_tables(connection=None) -> bool:
    """True if a known 1.14 data table exists (read only, fail-closed)."""
    connection = connection or connections[DEFAULT_DB_ALIAS]
    try:
        present = set(connection.introspection.table_names())
    except Exception as exc:
        raise ClassificationError(messages.classification_failed_message()) from exc
    return any(table in present for table in V1_14_DATA_TABLES)
