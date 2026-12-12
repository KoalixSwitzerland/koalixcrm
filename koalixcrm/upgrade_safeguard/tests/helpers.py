"""Helpers that build 1.14, v2 and older databases in a SQLite file."""

from __future__ import annotations

from koalixcrm.upgrade_safeguard.classification import V1_14_LAST_MIGRATION

MODERN_MIGRATIONS_TABLE = (
    "CREATE TABLE django_migrations (id integer NOT NULL PRIMARY KEY AUTOINCREMENT, "
    "app varchar(255) NOT NULL, name varchar(255) NOT NULL, applied datetime NOT NULL)"
)
# Layout before Django 1.9: `id` without PRIMARY KEY.
LEGACY_MIGRATIONS_TABLE = (
    "CREATE TABLE django_migrations (id integer NOT NULL, "
    "app varchar(255) NOT NULL, name varchar(255) NOT NULL, applied datetime NOT NULL)"
)


def make_database(connection, migrations, legacy_layout=False, with_contacts=True):
    """Create django_migrations with ``migrations`` and a crm_contact table."""
    with connection.cursor() as cursor:
        if migrations is not None:
            cursor.execute(LEGACY_MIGRATIONS_TABLE if legacy_layout else MODERN_MIGRATIONS_TABLE)
            for number, (app, name) in enumerate(migrations, start=1):
                cursor.execute(
                    "INSERT INTO django_migrations (id, app, name, applied) VALUES (%s, %s, %s, '2024-01-01 00:00:00')",
                    [number, app, name],
                )
        if with_contacts:
            cursor.execute("CREATE TABLE crm_contact (id integer NOT NULL PRIMARY KEY, name varchar(50) NOT NULL)")
            cursor.executemany(
                "INSERT INTO crm_contact (id, name) VALUES (%s, %s)", [(1, "Müller"), (2, "Zoë"), (3, "Plain")]
            )


V1_14_MIGRATIONS = [("crm", "0001_initial"), ("crm", V1_14_LAST_MIGRATION)]
V2_MIGRATIONS = [("crm", V1_14_LAST_MIGRATION), ("contacts", "0001_initial")]
OLDER_MIGRATIONS = [("crm", "0001_initial"), ("crm", "0058_older")]


def dump(connection):
    """Schema and django_migrations rows; equal dumps mean nothing was written."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name")
        schema = cursor.fetchall()
        cursor.execute("SELECT app, name FROM django_migrations ORDER BY app, name")
        log = cursor.fetchall()
        cursor.execute("SELECT id, name FROM crm_contact ORDER BY id")
        rows = cursor.fetchall()
    return schema, log, rows
