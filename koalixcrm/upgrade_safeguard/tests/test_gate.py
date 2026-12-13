import pytest

from koalixcrm.upgrade_safeguard import gate, messages
from koalixcrm.upgrade_safeguard.common import GateRefusedError

VALUE = "i-made-a-backup-before-upgrade-and-stored-it-safely"


def test_constants():
    assert messages.BACKUP_CONFIRMED_VARIABLE == "KOALIXCRM_V1_BACKUP_CONFIRMED"
    assert messages.BACKUP_CONFIRMED_VALUE == VALUE
    assert messages.SNAPSHOT_VARIABLE == "KOALIXCRM_V1_SNAPSHOT"


def test_correct_value_passes():
    gate.require_backup_confirmation({"KOALIXCRM_V1_BACKUP_CONFIRMED": VALUE})


@pytest.mark.parametrize("value", [None, "", VALUE.upper(), " " + VALUE, VALUE + " ", VALUE[:-1], "yes"])
def test_missing_or_wrong_value_is_refused(value):
    environ = {} if value is None else {"KOALIXCRM_V1_BACKUP_CONFIRMED": value}
    with pytest.raises(GateRefusedError):
        gate.require_backup_confirmation(environ)


def test_refusal_message_has_the_five_parts():
    text = messages.refusal_message()
    assert "one-way" in text and "rolled back" in text
    assert 'sqlite3 <path-to-database> ".backup <path-to-database>.backup"' in text
    assert "stop the application" in text
    assert "pg_dump" in text
    assert f"KOALIXCRM_V1_BACKUP_CONFIRMED={VALUE}" in text
    assert "docs/migration-v1.14.0-to-v2.0.0.md" in text


def test_environment_is_read_on_each_call(monkeypatch):
    monkeypatch.delenv("KOALIXCRM_V1_BACKUP_CONFIRMED", raising=False)
    assert not gate.is_backup_confirmed()
    monkeypatch.setenv("KOALIXCRM_V1_BACKUP_CONFIRMED", VALUE)
    assert gate.is_backup_confirmed()


@pytest.mark.parametrize(
    "value,expected", [("skip", True), ("SKIP", False), (" skip", False), ("1", False), ("", False)]
)
def test_skip_is_exact(value, expected):
    assert gate.is_snapshot_skipped({"KOALIXCRM_V1_SNAPSHOT": value}) is expected
    assert gate.is_snapshot_skipped({}) is False
