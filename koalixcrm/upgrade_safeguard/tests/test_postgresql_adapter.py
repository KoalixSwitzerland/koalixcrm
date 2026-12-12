"""PostgreSQL adapter without a server: statements against a recording connection.

The proof against a real PostgreSQL server is the CI upgrade job.
"""

from contextlib import contextmanager

import pytest

from koalixcrm.upgrade_safeguard import postgresql_adapter, snapshot
from koalixcrm.upgrade_safeguard.common import SnapshotError, SnapshotExistsError


class FakeOps:
    @staticmethod
    def quote_name(name):
        return '"%s"' % name


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append(sql)
        self.rows = self.conn.answer(sql, params)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class FakeConnection:
    vendor = "postgresql"
    alias = "default"
    in_atomic_block = False
    ops = FakeOps()

    def __init__(self, schema_exists=False, copy_count=2):
        self.statements = []
        self.schema_exists = schema_exists
        self.copy_count = copy_count

    def cursor(self):
        return FakeCursor(self)

    def answer(self, sql, params):
        if "FROM pg_namespace WHERE" in sql:
            return [(1,)] if self.schema_exists else []
        if "current_schema" in sql:
            return [("public",)]
        if "FROM pg_class" in sql:
            return [("django_migrations",), ("crm_contact",)]
        if sql.startswith("SELECT count(*)"):
            return [(2,)] if '"public".' in sql else [(self.copy_count,)]
        return []


@pytest.fixture
def events(monkeypatch):
    log = []

    @contextmanager
    def atomic(using=None):
        log.append("BEGIN")
        try:
            yield
        except BaseException:
            log.append("ROLLBACK")
            raise
        log.append("COMMIT")

    monkeypatch.setattr(postgresql_adapter.transaction, "atomic", atomic)
    return log


def test_statements_in_one_repeatable_read_transaction(events):
    conn = FakeConnection()
    created = snapshot.create_snapshot(conn)
    write = [s for s in conn.statements if s.startswith(("SET", "CREATE"))]
    assert write[0] == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
    assert write[1] == 'CREATE SCHEMA "koalixcrm_v1_snapshot"'
    assert write[2:] == [
        'CREATE TABLE "koalixcrm_v1_snapshot"."django_migrations" AS TABLE "public"."django_migrations"',
        'CREATE TABLE "koalixcrm_v1_snapshot"."crm_contact" AS TABLE "public"."crm_contact"',
    ]
    assert events == ["BEGIN", "COMMIT"]
    assert (created.location, created.table_count) == ("koalixcrm_v1_snapshot", 2)
    assert not any("LIKE" in s or "IF NOT EXISTS" in s for s in conn.statements)


def test_row_count_mismatch_rolls_back(events):
    conn = FakeConnection(copy_count=1)
    with pytest.raises(SnapshotError, match="Zeilenzahl"):
        snapshot.create_snapshot(conn)
    assert events == ["BEGIN", "ROLLBACK"]


def test_database_error_rolls_back_and_names_cause(events):
    from django.db import DatabaseError

    conn = FakeConnection()
    original = conn.answer

    def answer(sql, params):
        if sql.startswith("CREATE SCHEMA"):
            raise DatabaseError("permission denied for database")
        return original(sql, params)

    conn.answer = answer
    with pytest.raises(SnapshotError, match="permission denied") as info:
        snapshot.create_snapshot(conn)
    assert "KOALIXCRM_V1_SNAPSHOT=skip" in str(info.value)
    assert events == ["BEGIN", "ROLLBACK"]


def test_existing_schema_is_never_touched(events):
    conn = FakeConnection(schema_exists=True)
    with pytest.raises(SnapshotExistsError) as info:
        snapshot.create_snapshot(conn)
    assert "v1_snapshot_delete --confirm-delete" in str(info.value)
    assert "KOALIXCRM_V1_SNAPSHOT=skip" in str(info.value)
    assert events == []
    assert not any(s.startswith(("CREATE", "DROP", "SET")) for s in conn.statements)


def test_find_reports_schema_and_table_count():
    assert snapshot.find_snapshots(FakeConnection()) == []
    found = snapshot.find_snapshots(FakeConnection(schema_exists=True))
    assert (found[0].location, found[0].table_count) == ("koalixcrm_v1_snapshot", 2)


def test_delete_drops_only_the_snapshot_schema(events):
    conn = FakeConnection(schema_exists=True)
    assert snapshot.delete_snapshots(conn) == ["koalixcrm_v1_snapshot"]
    drops = [s for s in conn.statements if s.startswith("DROP")]
    assert drops == ['DROP SCHEMA "koalixcrm_v1_snapshot" CASCADE']
    assert snapshot.delete_snapshots(FakeConnection()) == []
