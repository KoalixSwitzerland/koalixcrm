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


def call_with_err(name, *args):
    out, err = io.StringIO(), io.StringIO()
    call_command(name, *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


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
    assert path in text and "10 bytes" in text


def test_status_without_snapshot_exits_zero(file_database):
    make_database(file_database, V2_MIGRATIONS)
    assert "No snapshot" in call("v1_snapshot_status")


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
    assert "No snapshot" in call("v1_snapshot_delete", *args)


@pytest.mark.parametrize("command", [v1_snapshot_status, v1_snapshot_delete])
@pytest.mark.parametrize("args", [{}, {"confirm_delete": True}])
def test_unsupported_vendor_reports_and_exits_zero(monkeypatch, command, args):
    class Other:
        vendor = "mysql"

    monkeypatch.setattr(command, "connection", Other())
    out = io.StringIO()
    cmd = command.Command(stdout=out)
    cmd.handle(**{"confirm_delete": False, **args})
    assert "No snapshot possible" in out.getvalue()


PARTIAL = ".v1.14-backup-20260101T000000Z.sqlite3.123-abcd.partial"


def test_status_reports_incomplete_partial_separately(with_snapshot):
    connection, path = with_snapshot
    partial = connection.settings_dict["NAME"] + PARTIAL
    with open(partial, "wb") as handle:
        handle.write(b"y" * 4)
    text = call("v1_snapshot_status")
    assert f"incomplete snapshot file: {partial} (4 bytes)" in text
    assert f"Snapshot file: {path}" in text


def test_status_with_only_a_partial_is_not_none(file_database):
    make_database(file_database, V2_MIGRATIONS)
    partial = file_database.settings_dict["NAME"] + PARTIAL
    open(partial, "wb").close()
    text = call("v1_snapshot_status")
    assert "incomplete snapshot file" in text and "No snapshot" not in text


def test_delete_removes_partials_but_only_matching_names(with_snapshot):
    connection, path = with_snapshot
    name = connection.settings_dict["NAME"]
    partial = name + PARTIAL
    unrelated = name + ".other.partial"
    for target in (partial, unrelated):
        open(target, "wb").close()
    call("v1_snapshot_delete", "--confirm-delete")
    import os

    assert not os.path.exists(partial) and not os.path.exists(path)
    assert os.path.exists(unrelated)


def test_delete_without_flag_keeps_partial(file_database):
    import os

    make_database(file_database, V2_MIGRATIONS)
    partial = file_database.settings_dict["NAME"] + PARTIAL
    open(partial, "wb").close()
    with pytest.raises(CommandError, match="--confirm-delete"):
        call("v1_snapshot_delete")
    assert os.path.exists(partial)


def test_delete_warns_while_database_is_not_v2_but_still_deletes(file_database):
    from koalixcrm.upgrade_safeguard.tests.helpers import V1_14_MIGRATIONS

    make_database(file_database, V1_14_MIGRATIONS)
    open(file_database.settings_dict["NAME"] + ".v1.14-backup-20260101T000000Z.sqlite3", "wb").close()
    out, err = call_with_err("v1_snapshot_delete", "--confirm-delete")
    assert "not at v2 yet" in err and "only fallback" in err
    assert "Snapshot deleted" in out
    assert snapshot.find_snapshots() == []


def test_delete_does_not_warn_on_v2(with_snapshot):
    _, err = call_with_err("v1_snapshot_delete", "--confirm-delete")
    assert err == ""
