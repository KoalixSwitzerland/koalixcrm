"""
Utility migration operations for handling the monolithic-to-split-app transition.

These operations make migrations work for BOTH:
- Fresh installs (no existing DB) -> tables get created normally
- Upgrades from old monolithic CRM -> tables already exist, skip creation
"""

from typing import Any

from django.apps import apps
from django.db import migrations


class CreateModelIfNotExists(migrations.CreateModel):
    """
    Like CreateModel, but skips the database CREATE TABLE if the table
    already exists. State is always updated regardless.

    This handles the case where the old monolithic app already created
    the table, so we just need Django to know about it in the new app.
    """

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = to_state.apps.get_model(app_label, self.name)
        table_name = model._meta.db_table
        existing_tables = schema_editor.connection.introspection.table_names()
        if table_name not in existing_tables:
            super().database_forwards(app_label, schema_editor, from_state, to_state)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        model = from_state.apps.get_model(app_label, self.name)
        table_name = model._meta.db_table
        existing_tables = schema_editor.connection.introspection.table_names()
        if table_name in existing_tables:
            super().database_backwards(app_label, schema_editor, from_state, to_state)


class AddFieldIfNotExists(migrations.AddField):
    """
    Like AddField, but skips the database ALTER TABLE if the column
    already exists on the table.
    """

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = to_state.apps.get_model(app_label, self.model_name)
        table_name = model._meta.db_table
        columns = [
            col.name
            for col in schema_editor.connection.introspection.get_table_description(
                schema_editor.connection.cursor(), table_name
            )
        ]
        field = model._meta.get_field(self.name)
        column_name = field.column  # handles FK _id suffix etc.
        if column_name not in columns:
            super().database_forwards(app_label, schema_editor, from_state, to_state)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        model = from_state.apps.get_model(app_label, self.model_name)
        table_name = model._meta.db_table
        columns = [
            col.name
            for col in schema_editor.connection.introspection.get_table_description(
                schema_editor.connection.cursor(), table_name
            )
        ]
        field = model._meta.get_field(self.name)
        column_name = field.column
        if column_name in columns:
            super().database_backwards(app_label, schema_editor, from_state, to_state)


def cleanup_legacy_migrations(apps, schema_editor):
    """
    Remove old migration records from the monolithic app era.

    This runs once as the very first migration operation. It clears out
    the old migration history so Django doesn't see inconsistencies
    between old app-scoped records and new app-scoped migrations.
    """
    # We can't use the ORM here because the Migration model isn't in
    # INSTALLED_APPS. Use raw SQL instead.
    cursor = schema_editor.connection.cursor()

    # Check if django_migrations table exists (fresh install won't have it
    # populated with old records)
    cursor.execute(
        "SELECT COUNT(*) FROM django_migrations WHERE app = 'crm' AND name = '0002_auto_20170927_2042'"
    )
    is_upgrade = cursor.fetchone()[0] > 0

    if not is_upgrade:
        return  # Fresh install, nothing to clean up

    # Remove ALL old migration records for apps that have been restructured.
    # The new migrations will re-record themselves as they run.
    old_apps = [
        'accounting',
        'crm',
        'djangoUserExtension',
        'subscriptions',
    ]
    for app in old_apps:
        cursor.execute("DELETE FROM django_migrations WHERE app = %s", [app])

    # Also remove any records for apps that didn't exist before
    # (contract_object_management, products, reporting) - just in case
    new_only_apps = [
        'contract_object_management',
        'products',
        'reporting',
        'contacts',
        'core',
        'settings',
    ]
    for app in new_only_apps:
        cursor.execute("DELETE FROM django_migrations WHERE app = %s", [app])


def check_deferred_constraints(schema_editor):
    """Settle the pending foreign-key checks of the current transaction.

    PostgreSQL creates Django's foreign keys DEFERRABLE INITIALLY DEFERRED, so
    rows written by a data step leave pending trigger events until commit. A
    later ALTER TABLE, CREATE INDEX or DROP TABLE on such a table in the same
    transaction fails with "pending trigger events". Running the checks now
    empties that queue. Other backends have no deferred checks to settle.
    """
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class RunPythonCheckingConstraints(migrations.RunPython):
    """RunPython for a migration that also changes the schema.

    After the data step, in both directions, the pending foreign-key checks
    are settled (see `check_deferred_constraints`), so the schema operations
    and the deferred SQL that follow can touch the same tables on PostgreSQL.
    """

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        super().database_forwards(app_label, schema_editor, from_state, to_state)
        check_deferred_constraints(schema_editor)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        super().database_backwards(app_label, schema_editor, from_state, to_state)
        check_deferred_constraints(schema_editor)


def if_installed(app_name: str, *items: Any) -> list:
    """``items`` when the app is installed, nothing otherwise.

    For the dependencies, fields and operations of a migration that name an
    optional app. With the app installed the migration is what it always was.
    Whether it is installed is decided before the first ``migrate``.
    """
    return list(items) if apps.is_installed(app_name) else []
