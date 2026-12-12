"""A migration that mixes a data step with schema changes settles the pending
foreign-key checks after the data step.

On PostgreSQL, rows written by RunPython leave deferred foreign-key checks
pending until commit; a later ALTER TABLE, CREATE INDEX or DROP TABLE on the
same table in the same migration then fails with "pending trigger events".
"""

from unittest import mock

from django.db import migrations
from django.db.migrations.loader import MigrationLoader

from koalixcrm.migration_utils import RunPythonCheckingConstraints, check_deferred_constraints

DATA_OPERATIONS = (migrations.RunPython, migrations.RunSQL)


def _koalixcrm_migrations():
    loader = MigrationLoader(None, ignore_no_migrations=True)
    for key, migration in sorted(loader.disk_migrations.items()):
        if migration.__module__.startswith("koalixcrm."):
            yield key, migration


def test_every_mixed_migration_settles_deferred_checks():
    offenders = []
    for (app_label, name), migration in _koalixcrm_migrations():
        operations = migration.operations
        if not any(not isinstance(op, DATA_OPERATIONS) for op in operations):
            continue
        for op in operations:
            if isinstance(op, migrations.RunPython) and not isinstance(op, RunPythonCheckingConstraints):
                offenders.append(f"{app_label}.{name}")
    assert offenders == [], (
        "These migrations mix RunPython with schema operations; use "
        "koalixcrm.migration_utils.RunPythonCheckingConstraints: " + ", ".join(offenders)
    )


def _schema_editor(vendor):
    editor = mock.Mock()
    editor.connection.vendor = vendor
    return editor


def test_postgresql_settles_all_constraints():
    editor = _schema_editor("postgresql")
    check_deferred_constraints(editor)
    editor.execute.assert_called_once_with("SET CONSTRAINTS ALL IMMEDIATE")


def test_sqlite_runs_nothing():
    editor = _schema_editor("sqlite")
    check_deferred_constraints(editor)
    editor.execute.assert_not_called()


def test_both_directions_settle_after_the_data_step():
    calls = []
    operation = RunPythonCheckingConstraints(
        lambda apps, editor: calls.append("forwards"),
        lambda apps, editor: calls.append("backwards"),
    )
    editor = _schema_editor("postgresql")
    editor.execute.side_effect = lambda sql: calls.append(sql)
    editor.connection.alias = "default"
    state = mock.Mock()
    with mock.patch("django.db.migrations.operations.special.router.allow_migrate", return_value=True):
        operation.database_forwards("core", editor, state, state)
        operation.database_backwards("core", editor, state, state)
    assert calls == [
        "forwards", "SET CONSTRAINTS ALL IMMEDIATE",
        "backwards", "SET CONSTRAINTS ALL IMMEDIATE",
    ]
