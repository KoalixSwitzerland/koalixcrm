"""PostgreSQL snapshot: one REPEATABLE READ transaction, schema ``koalixcrm_v1_snapshot``."""

from __future__ import annotations

from django.db import DatabaseError, transaction

from . import messages
from .common import Snapshot, SnapshotError, SnapshotExistsError

SCHEMA = messages.POSTGRESQL_SNAPSHOT_SCHEMA

_TABLES_SQL = (
    "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = %s AND c.relkind IN ('r', 'p') ORDER BY c.relname"
)


def _schema_exists(cursor) -> bool:
    cursor.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", [SCHEMA])
    return cursor.fetchone() is not None


def find_snapshots(connection) -> list[Snapshot]:
    with connection.cursor() as cursor:
        if not _schema_exists(cursor):
            return []
        cursor.execute(_TABLES_SQL, [SCHEMA])
        return [Snapshot(location=SCHEMA, table_count=len(cursor.fetchall()))]


def delete_snapshots(connection) -> list[str]:
    if not find_snapshots(connection):
        return []
    quote = connection.ops.quote_name
    with transaction.atomic(using=connection.alias):
        with connection.cursor() as cursor:
            cursor.execute(f"DROP SCHEMA {quote(SCHEMA)} CASCADE")
    return [SCHEMA]


def create_snapshot(connection) -> Snapshot:
    existing = find_snapshots(connection)
    if existing:
        raise SnapshotExistsError(messages.snapshot_exists_message(SCHEMA))
    if connection.in_atomic_block:
        raise SnapshotError(messages.snapshot_failed_message("eine äussere Transaktion ist offen"))
    quote = connection.ops.quote_name
    try:
        # Any exception leaves the atomic block and rolls back: DDL is
        # transactional, so no half-built schema remains.
        with transaction.atomic(using=connection.alias):
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                cursor.execute("SELECT current_schema()")
                source_schema = cursor.fetchone()[0]
                if not source_schema:
                    raise SnapshotError(messages.snapshot_failed_message("kein Schema im search_path vorhanden"))
                cursor.execute(_TABLES_SQL, [source_schema])
                tables = [row[0] for row in cursor.fetchall()]
                cursor.execute(f"CREATE SCHEMA {quote(SCHEMA)}")
                for table in tables:
                    cursor.execute(
                        f"CREATE TABLE {quote(SCHEMA)}.{quote(table)} AS TABLE {quote(source_schema)}.{quote(table)}"
                    )
                for table in tables:
                    cursor.execute(f"SELECT count(*) FROM {quote(source_schema)}.{quote(table)}")
                    source_count = cursor.fetchone()[0]
                    cursor.execute(f"SELECT count(*) FROM {quote(SCHEMA)}.{quote(table)}")
                    if cursor.fetchone()[0] != source_count:
                        raise SnapshotError(
                            messages.snapshot_failed_message(
                                f"die Zeilenzahl der Tabelle '{table}' weicht von der Quelle ab"
                            )
                        )
    except SnapshotError:
        raise
    except DatabaseError as exc:
        raise SnapshotError(messages.snapshot_failed_message(f"{type(exc).__name__}: {exc}")) from exc
    return Snapshot(location=SCHEMA, table_count=len(tables))
