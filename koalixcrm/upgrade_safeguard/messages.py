"""All texts, variable names and values of the upgrade safeguard.

Commands, entrypoints and tests use these definitions; no other place words
them.
"""

from __future__ import annotations

from collections.abc import Iterable

BACKUP_CONFIRMED_VARIABLE = "KOALIXCRM_V1_BACKUP_CONFIRMED"
BACKUP_CONFIRMED_VALUE = "i-made-a-backup-before-upgrade-and-stored-it-safely"
SNAPSHOT_VARIABLE = "KOALIXCRM_V1_SNAPSHOT"
SNAPSHOT_SKIP_VALUE = "skip"

POSTGRESQL_SNAPSHOT_SCHEMA = "koalixcrm_v1_snapshot"

MIGRATION_DOCUMENT = "docs/migration-v1.14.0-to-v2.0.0.md"
DELETE_COMMAND = "python manage.py v1_snapshot_delete --confirm-delete"
DELETE_FLAG = "--confirm-delete"
SKIP_ASSIGNMENT = f"{SNAPSHOT_VARIABLE}={SNAPSHOT_SKIP_VALUE}"


def refusal_message() -> str:
    """The gate refuses: the operator has not confirmed a backup."""
    return (
        "KoalixCRM v2.0.0: The database is at version 1.14.x. The migration is one-way and cannot be\n"
        "rolled back inside the database (no in-place downgrade). Back up the database first:\n"
        "  SQLite:     stop the application first, then\n"
        '          sqlite3 <path-to-database> ".backup <path-to-database>.backup"\n'
        "  PostgreSQL: pg_dump --format=custom --file=koalixcrm-backup.dump <database>\n"
        "Store the backup in a safe place, then set the environment variable\n"
        f"  {BACKUP_CONFIRMED_VARIABLE}={BACKUP_CONFIRMED_VALUE}\n"
        f"Guide: {MIGRATION_DOCUMENT}"
    )


def older_than_1_14_message() -> str:
    return (
        "KoalixCRM v2.0.0: The database is older than version 1.14.x. There is no migration path from "
        "this state. Upgrade to version 1.14.x first, then to v2.0.0. "
        f"Guide: {MIGRATION_DOCUMENT}"
    )


def history_missing_message() -> str:
    return (
        "KoalixCRM v2.0.0: The migration history is missing, but 1.14 data tables are present; "
        f"nothing was changed. See the guide: {MIGRATION_DOCUMENT}"
    )


def classification_failed_message() -> str:
    return (
        "KoalixCRM v2.0.0: The state of the database cannot be determined; the migration history "
        "is not readable. Nothing was changed."
    )


def unexpected_error_message(error_type: str) -> str:
    return (
        f"KoalixCRM v2.0.0: Unexpected error before the first schema change ({error_type}). "
        "Nothing was changed."
    )


def snapshot_unsupported_message(vendor: str) -> str:
    return f"No snapshot possible for the database system '{vendor}'."


def snapshot_exists_message(location: str) -> str:
    return (
        f"KoalixCRM v2.0.0: A snapshot already exists ({location}) and is not overwritten. "
        f"Remove it with '{DELETE_COMMAND}' or skip the snapshot with {SKIP_ASSIGNMENT}. "
        "Nothing was changed."
    )


def snapshot_failed_message(cause: str) -> str:
    return (
        f"KoalixCRM v2.0.0: The snapshot of the 1.14 data could not be created: {cause}. "
        f"Fix the cause or skip the snapshot with {SKIP_ASSIGNMENT}. "
        "Nothing was changed."
    )


def snapshot_created_message(location: str) -> str:
    return f"Snapshot of the 1.14 data created: {location}"


def snapshot_skipped_warning() -> str:
    return (
        f"{SKIP_ASSIGNMENT} is set: no snapshot of the 1.14 data is created. "
        "Returning to 1.14.x is only possible from the operator's own backup."
    )


def reminder_message(locations: Iterable[str]) -> str:
    joined = ", ".join(locations)
    return (
        f"A snapshot of the 1.14 data exists ({joined}) and takes up storage. "
        f"Once you have checked v2, remove it with '{DELETE_COMMAND}'."
    )


def reminder_failed_message(error_type: str) -> str:
    return f"The snapshot of the 1.14 data could not be checked ({error_type}); the run continues."


def status_none_message() -> str:
    return "No snapshot of the 1.14 data exists."


def status_unsupported_message(vendor: str) -> str:
    return snapshot_unsupported_message(vendor)


def status_sqlite_line(path: str, size_bytes: int) -> str:
    return f"Snapshot file: {path} ({size_bytes} bytes)"


def status_postgresql_line(schema: str, table_count: int) -> str:
    return f"Snapshot schema: {schema} ({table_count} tables)"


def status_incomplete_line(path: str, size_bytes: int) -> str:
    return f"incomplete snapshot file: {path} ({size_bytes} bytes)"


def delete_before_v2_warning(state: str) -> str:
    return (
        f"Warning: the database is not at v2 yet (state: {state}). The snapshot may be the only "
        "fallback besides your own backup. It is deleted because --confirm-delete is set."
    )


def delete_requires_flag_message(locations: Iterable[str]) -> str:
    joined = ", ".join(locations)
    return (
        f"Nothing was deleted. Snapshot: {joined}. "
        f"To delete it, run '{DELETE_COMMAND}' (flag {DELETE_FLAG})."
    )


def deleted_message(locations: Iterable[str]) -> str:
    return "Snapshot deleted: " + ", ".join(locations)
