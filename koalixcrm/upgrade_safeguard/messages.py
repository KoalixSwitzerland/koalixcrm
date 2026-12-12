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
        "KoalixCRM v2.0.0: Die Datenbank ist ein 1.14.x-Stand. Die Migration ist einseitig und kennt kein\n"
        "Zurückdrehen in der Datenbank (kein In-Place-Downgrade). Sichern Sie die Datenbank zuerst:\n"
        "  SQLite:     cp <pfad-zur-datenbank> <pfad-zur-datenbank>.backup\n"
        "  PostgreSQL: pg_dump --format=custom --file=koalixcrm-backup.dump <datenbank>\n"
        "Setzen Sie danach die Umgebungsvariable\n"
        f"  {BACKUP_CONFIRMED_VARIABLE}={BACKUP_CONFIRMED_VALUE}\n"
        f"Anleitung: {MIGRATION_DOCUMENT}"
    )


def older_than_1_14_message() -> str:
    return (
        "KoalixCRM v2.0.0: Die Datenbank ist älter als Version 1.14.x. Für diesen Stand gibt es keinen "
        "Migrationspfad. Aktualisieren Sie zuerst auf Version 1.14.x und danach auf v2.0.0. "
        f"Anleitung: {MIGRATION_DOCUMENT}"
    )


def classification_failed_message() -> str:
    return (
        "KoalixCRM v2.0.0: Der Zustand der Datenbank lässt sich nicht bestimmen; das Migrationsprotokoll "
        "ist nicht lesbar. Es wurde nichts verändert."
    )


def unexpected_error_message(error_type: str) -> str:
    return (
        f"KoalixCRM v2.0.0: Unerwarteter Fehler vor dem ersten Schema-Eingriff ({error_type}). "
        "Es wurde nichts verändert."
    )


def snapshot_unsupported_message(vendor: str) -> str:
    return f"Für das Datenbanksystem '{vendor}' ist kein Snapshot möglich."


def snapshot_exists_message(location: str) -> str:
    return (
        f"KoalixCRM v2.0.0: Ein Snapshot besteht bereits ({location}) und wird nicht überschrieben. "
        f"Entfernen Sie ihn mit '{DELETE_COMMAND}' oder überspringen Sie den Snapshot mit {SKIP_ASSIGNMENT}. "
        "Es wurde nichts verändert."
    )


def snapshot_failed_message(cause: str) -> str:
    return (
        f"KoalixCRM v2.0.0: Der Snapshot der 1.14-Daten konnte nicht angelegt werden: {cause}. "
        f"Beheben Sie die Ursache oder überspringen Sie den Snapshot mit {SKIP_ASSIGNMENT}. "
        "Es wurde nichts verändert."
    )


def snapshot_created_message(location: str) -> str:
    return f"Snapshot der 1.14-Daten angelegt: {location}"


def snapshot_skipped_warning() -> str:
    return (
        f"{SKIP_ASSIGNMENT} ist gesetzt: Es wird kein Snapshot der 1.14-Daten angelegt. "
        "Die Rückkehr zu 1.14.x ist nur über das Backup des Betreibers möglich."
    )


def reminder_message(locations: Iterable[str]) -> str:
    joined = ", ".join(locations)
    return (
        f"Ein Snapshot der 1.14-Daten besteht ({joined}) und belegt Speicher. "
        f"Entfernen Sie ihn nach der Prüfung von v2 mit '{DELETE_COMMAND}'."
    )


def reminder_failed_message(error_type: str) -> str:
    return f"Der Snapshot der 1.14-Daten konnte nicht geprüft werden ({error_type}); der Lauf wird nicht abgebrochen."


def status_none_message() -> str:
    return "Kein Snapshot der 1.14-Daten vorhanden."


def status_unsupported_message(vendor: str) -> str:
    return snapshot_unsupported_message(vendor)


def status_sqlite_line(path: str, size_bytes: int) -> str:
    return f"Snapshot-Datei: {path} ({size_bytes} Bytes)"


def status_postgresql_line(schema: str, table_count: int) -> str:
    return f"Snapshot-Schema: {schema} ({table_count} Tabellen)"


def delete_requires_flag_message(locations: Iterable[str]) -> str:
    joined = ", ".join(locations)
    return (
        f"Es wurde nichts gelöscht. Snapshot: {joined}. "
        f"Zum Löschen rufen Sie '{DELETE_COMMAND}' auf (Flag {DELETE_FLAG})."
    )


def deleted_message(locations: Iterable[str]) -> str:
    return "Snapshot gelöscht: " + ", ".join(locations)
