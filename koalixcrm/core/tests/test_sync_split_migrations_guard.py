# -*- coding: utf-8 -*-
"""The guard of the one-way upgrade from 1.14.x in ``sync_split_migrations``."""

import io
import logging

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from koalixcrm.core.management.commands import sync_split_migrations as command_module
from koalixcrm.upgrade_safeguard import postgresql_adapter, snapshot, sqlite_adapter
from koalixcrm.upgrade_safeguard.tests.helpers import (
    OLDER_MIGRATIONS,
    V1_14_MIGRATIONS,
    V2_MIGRATIONS,
    dump,
    make_database,
)

CONFIRMED = "i-made-a-backup-before-upgrade-and-stored-it-safely"
LOGGER = "koalix" + "crm.upgrade_safeguard"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.delenv("KOALIXCRM_V1_BACKUP_CONFIRMED", raising=False)
    monkeypatch.delenv("KOALIXCRM_V1_SNAPSHOT", raising=False)


def run():
    out, err = io.StringIO(), io.StringIO()
    call_command("sync_split_migrations", stdout=out, stderr=err)
    return out.getvalue()


def snapshots(connection):
    return snapshot.find_snapshots(connection)


def v1_14(connection):
    make_database(connection, V1_14_MIGRATIONS)
    return dump(connection)


# --- refusal, older, abort table ---------------------------------------------------------------


def test_refusal_without_confirmation_changes_nothing(file_database):
    before = v1_14(file_database)
    with pytest.raises(CommandError) as info:
        run()
    assert "KOALIXCRM_V1_BACKUP_CONFIRMED=" + CONFIRMED in str(info.value)
    assert dump(file_database) == before
    assert snapshots(file_database) == []


@pytest.mark.parametrize("value", ["", CONFIRMED.upper(), CONFIRMED + " ", CONFIRMED[:10]])
def test_wrong_confirmation_is_refused(file_database, monkeypatch, value):
    before = v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", value)
    with pytest.raises(CommandError):
        run()
    assert dump(file_database) == before
    assert snapshots(file_database) == []


@pytest.mark.parametrize("confirmed", [None, CONFIRMED])
@pytest.mark.parametrize("skip", [None, "skip"])
def test_older_state_aborts_regardless_of_variables(file_database, monkeypatch, confirmed, skip):
    make_database(file_database, OLDER_MIGRATIONS)
    before = dump(file_database)
    if confirmed:
        monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", confirmed)
    if skip:
        monkeypatch.setenv("KOALIXCRM_V1_SNAPSHOT", skip)
    with pytest.raises(CommandError, match="1.14.x"):
        run()
    assert dump(file_database) == before
    assert snapshots(file_database) == []


def test_unreadable_migration_log_aborts_before_writing(file_database):
    with file_database.cursor() as cursor:
        cursor.execute("CREATE TABLE django_migrations (foo integer)")
    before = dump_schema(file_database)
    with pytest.raises(CommandError):
        run()
    assert dump_schema(file_database) == before


def dump_schema(connection):
    with connection.cursor() as cursor:
        cursor.execute("SELECT name, sql FROM sqlite_master ORDER BY name")
        return cursor.fetchall()


def test_snapshot_not_creatable_aborts_with_cause_and_skip_hint(file_database, monkeypatch):
    before = v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", CONFIRMED)
    monkeypatch.setattr(sqlite_adapter.os, "link", lambda *a: (_ for _ in ()).throw(OSError("read-only")))
    with pytest.raises(CommandError, match="read-only") as info:
        run()
    assert "KOALIXCRM_V1_SNAPSHOT=skip" in str(info.value)
    assert dump(file_database) == before
    assert snapshots(file_database) == []


def test_snapshot_file_of_same_name_aborts_and_stays(file_database, monkeypatch):
    before = v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", CONFIRMED)
    monkeypatch.setattr(sqlite_adapter, "_utc_timestamp", lambda: "20260101T000000Z")
    target = file_database.settings_dict["NAME"] + ".v1.14-backup-20260101T000000Z.sqlite3"
    with open(target, "wb") as handle:
        handle.write(b"keep")
    with pytest.raises(CommandError):
        run()
    assert dump(file_database) == before
    with open(target, "rb") as handle:
        assert handle.read() == b"keep"


def test_unexpected_exception_before_step_5_aborts_without_writing(file_database, monkeypatch):
    before = v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", CONFIRMED)

    def explode(connection):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(snapshot, "create_snapshot", explode)
    with pytest.raises(CommandError, match="RuntimeError"):
        run()
    assert dump(file_database) == before


@pytest.mark.parametrize("migrations", [None, [], [("auth", "0001_initial")]])
@pytest.mark.parametrize("confirmed", [None, CONFIRMED])
def test_missing_history_with_1_14_tables_is_refused_without_changes(file_database, monkeypatch, migrations, confirmed):
    make_database(file_database, migrations)
    before = dump_schema(file_database)
    if confirmed:
        monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", confirmed)
    with pytest.raises(CommandError, match="migration history is missing") as info:
        run()
    assert "nothing was changed" in str(info.value)
    assert dump_schema(file_database) == before
    assert snapshots(file_database) == []


def test_truly_empty_database_stays_empty_and_runs(file_database):
    make_database(file_database, None, with_contacts=False)
    run()
    assert snapshots(file_database) == []


def test_missing_history_with_1_14_tables_is_refused_on_postgresql(monkeypatch):
    statements = []

    class Introspection:
        @staticmethod
        def table_names():
            return ["crm_contact", "auth_user"]

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            statements.append(sql)

    class PgConnection:
        vendor = "postgresql"
        introspection = Introspection()

        def cursor(self):
            return Cursor()

    monkeypatch.setattr(command_module, "connection", PgConnection())
    with pytest.raises(CommandError, match="migration history is missing"):
        command_module.Command()._guard_upgrade()
    assert statements == []


def test_missing_history_without_1_14_tables_passes_on_postgresql(monkeypatch):
    class PgConnection:
        vendor = "postgresql"

        class introspection:
            @staticmethod
            def table_names():
                return ["auth_user"]

    monkeypatch.setattr(command_module, "connection", PgConnection())
    command_module.Command()._guard_upgrade()


# --- success paths -----------------------------------------------------------------------------


def test_1_14_with_confirmation_creates_exactly_one_snapshot_then_continues(file_database, monkeypatch, caplog):
    v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", CONFIRMED)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        run()
    found = snapshots(file_database)
    assert len(found) == 1
    reminders = [r for r in caplog.records if r.name == LOGGER]
    assert len(reminders) == 1
    assert found[0].location in reminders[0].getMessage()
    assert "python manage.py v1_snapshot_delete --confirm-delete" in reminders[0].getMessage()


def test_second_run_after_migrate_adds_no_snapshot_and_changes_nothing(file_database, monkeypatch):
    v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", CONFIRMED)
    run()
    with file_database.cursor() as cursor:  # what `migrate` records afterwards
        cursor.execute(
            "INSERT INTO django_migrations (app, name, applied) VALUES ('contacts', '0001_initial', '2026-01-01')"
        )
    after_first = dump(file_database)
    run()
    assert len(snapshots(file_database)) == 1
    assert dump(file_database) == after_first


def test_skip_creates_no_snapshot_and_warns(file_database, monkeypatch, caplog):
    v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", CONFIRMED)
    monkeypatch.setenv("KOALIXCRM_V1_SNAPSHOT", "skip")
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        run()
    assert snapshots(file_database) == []
    assert any("KOALIXCRM_V1_SNAPSHOT=skip" in r.getMessage() for r in caplog.records)


def test_skip_does_not_bypass_the_gate(file_database, monkeypatch):
    v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_SNAPSHOT", "skip")
    with pytest.raises(CommandError):
        run()


def test_other_snapshot_value_acts_like_missing(file_database, monkeypatch):
    v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", CONFIRMED)
    monkeypatch.setenv("KOALIXCRM_V1_SNAPSHOT", "Skip")
    run()
    assert len(snapshots(file_database)) == 1


@pytest.mark.parametrize("migrations,with_contacts", [(None, False), ([], False), (V2_MIGRATIONS, True)])
def test_empty_and_v2_run_without_gate_snapshot_or_message(file_database, caplog, migrations, with_contacts):
    make_database(file_database, migrations, with_contacts=with_contacts)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        run()
    assert snapshots(file_database) == []
    assert [r for r in caplog.records if r.name == LOGGER] == []


def test_confirmation_does_not_change_empty_state_behaviour(file_database, monkeypatch):
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", "garbage")
    make_database(file_database, V2_MIGRATIONS)
    run()
    assert snapshots(file_database) == []


# --- reminder ----------------------------------------------------------------------------------


def test_reminder_on_every_successful_run_while_snapshot_exists(file_database, caplog):
    make_database(file_database, V2_MIGRATIONS)
    open(file_database.settings_dict["NAME"] + ".v1.14-backup-20260101T000000Z.sqlite3", "wb").close()
    for _ in range(2):
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            run()
        assert len([r for r in caplog.records if r.name == LOGGER]) == 1


def test_no_reminder_in_an_aborted_run(file_database, caplog):
    v1_14(file_database)
    open(file_database.settings_dict["NAME"] + ".v1.14-backup-20260101T000000Z.sqlite3", "wb").close()
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        with pytest.raises(CommandError):
            run()
    assert [r for r in caplog.records if r.name == LOGGER] == []


def test_failing_snapshot_lookup_does_not_fail_the_run(file_database, monkeypatch, caplog):
    make_database(file_database, V2_MIGRATIONS)

    def explode(connection=None):
        raise OSError("denied")

    monkeypatch.setattr(snapshot, "find_snapshots", explode)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        run()
    assert any("OSError" in r.getMessage() for r in caplog.records)


# --- step order and database systems -----------------------------------------------------------


def test_steps_run_in_order_and_nothing_is_written_before_step_5(file_database, monkeypatch):
    v1_14(file_database)
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", CONFIRMED)
    trace = []
    write_before_step_5 = []
    orig = {
        "classify": command_module.classification.classify,
        "gate": command_module.gate.require_backup_confirmation,
        "snapshot": command_module.snapshot.create_snapshot,
        "remind": command_module.snapshot.remind_if_snapshot_exists,
    }

    def wrap(name):
        def inner(*args, **kwargs):
            trace.append(name)
            return orig[name](*args, **kwargs)

        return inner

    monkeypatch.setattr(command_module.classification, "classify", wrap("classify"))
    monkeypatch.setattr(command_module.gate, "require_backup_confirmation", wrap("gate"))
    monkeypatch.setattr(command_module.snapshot, "create_snapshot", wrap("snapshot"))
    monkeypatch.setattr(command_module.snapshot, "remind_if_snapshot_exists", wrap("remind"))
    for method in ("_upgrade_migrations_table_if_legacy", "_upgrade_legacy_id_columns", "_record_applied"):
        original = getattr(command_module.Command, method)

        def make(method=method, original=original):
            def inner(self, *args, **kwargs):
                trace.append(method)
                if "step5" not in trace:
                    trace.append("step5")
                    write_before_step_5.append(dump(file_database))
                return original(self, *args, **kwargs)

            return inner

        monkeypatch.setattr(command_module.Command, method, make())
    reference = dump(file_database)
    run()
    assert trace[:3] == ["classify", "gate", "snapshot"]
    assert trace.index("_upgrade_migrations_table_if_legacy") < trace.index("_upgrade_legacy_id_columns")
    assert trace[-1] == "remind"
    assert write_before_step_5 == [reference]


def test_sqlite_only_steps_do_not_run_on_postgresql(monkeypatch):
    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            raise AssertionError("statement issued: " + sql)

    class PgConnection:
        vendor = "postgresql"

        class introspection:
            @staticmethod
            def table_names():
                raise AssertionError("introspection used")

        def cursor(self):
            return Cursor()

    monkeypatch.setattr(command_module, "connection", PgConnection())
    command = command_module.Command()
    command._upgrade_migrations_table_if_legacy()
    command._upgrade_legacy_id_columns()
    command._rebuild_sqlite_table("t", "CREATE TABLE t (id integer NOT NULL)")


def test_nothing_of_the_safeguard_hangs_on_migrate():
    """`migrate` itself is unprotected: no signal receiver and no system check belongs to the package."""
    from django.core.checks.registry import registry
    from django.db.models.signals import post_migrate, pre_migrate

    for signal in (pre_migrate, post_migrate):
        assert not [r for r in signal.receivers if "upgrade_safeguard" in repr(r)]
    assert not [c for c in registry.registered_checks if "upgrade_safeguard" in repr(c)]


def test_postgresql_adapter_module_is_selected_by_vendor():
    assert snapshot._ADAPTERS["postgresql"] is postgresql_adapter
