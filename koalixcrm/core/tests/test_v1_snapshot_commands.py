# -*- coding: utf-8 -*-
"""``v1_snapshot_status`` and ``v1_snapshot_delete`` (UC-0014)."""

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from koalixcrm.core.management.commands import v1_snapshot_delete, v1_snapshot_status
from koalixcrm.upgrade_safeguard import snapshot
from koalixcrm.upgrade_safeguard.tests.helpers import V2_MIGRATIONS, dump, make_database


def call(name, *args):
    out = io.StringIO()
    call_command(name, *args, stdout=out, stderr=io.StringIO())
    return out.getvalue()


@pytest.fixture
def with_snapshot(file_database):
    make_database(file_database, V2_MIGRATIONS)
    path = file_database.settings_dict["NAME"] + ".v1.14-backup-20260101T000000Z.sqlite3"
    with open(path, "wb") as handle:
        handle.write(b"x" * 10)
    return file_database, path


def test_status_shows_path_and_size(with_snapshot):
    _, path = with_snapshot
    text = call("v1_snapshot_status")
    assert path in text and "10 Bytes" in text


def test_status_without_snapshot_exits_zero(file_database):
    make_database(file_database, V2_MIGRATIONS)
    assert "Kein Snapshot" in call("v1_snapshot_status")


def test_status_changes_nothing(with_snapshot):
    connection, path = with_snapshot
    before = dump(connection)
    call("v1_snapshot_status")
    assert dump(connection) == before


def test_delete_without_flag_deletes_nothing_and_fails(with_snapshot):
    _, path = with_snapshot
    with pytest.raises(CommandError) as info:
        call("v1_snapshot_delete")
    assert path in str(info.value) and "--confirm-delete" in str(info.value)
    assert len(snapshot.find_snapshots()) == 1


def test_delete_with_flag_removes_snapshot_and_keeps_database(with_snapshot):
    connection, path = with_snapshot
    before = dump(connection)
    call("v1_snapshot_delete", "--confirm-delete")
    assert snapshot.find_snapshots() == []
    assert dump(connection) == before


@pytest.mark.parametrize("args", [(), ("--confirm-delete",)])
def test_delete_without_snapshot_exits_zero(file_database, args):
    make_database(file_database, V2_MIGRATIONS)
    assert "Kein Snapshot" in call("v1_snapshot_delete", *args)


@pytest.mark.parametrize("command", [v1_snapshot_status, v1_snapshot_delete])
@pytest.mark.parametrize("args", [{}, {"confirm_delete": True}])
def test_unsupported_vendor_reports_and_exits_zero(monkeypatch, command, args):
    class Other:
        vendor = "mysql"

    monkeypatch.setattr(command, "connection", Other())
    out = io.StringIO()
    cmd = command.Command(stdout=out)
    cmd.handle(**{"confirm_delete": False, **args})
    assert "kein Snapshot möglich" in out.getvalue()
