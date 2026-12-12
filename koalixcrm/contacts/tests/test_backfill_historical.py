# -*- coding: utf-8 -*-
"""The legacy-to-Party backfill against the historical models of its own migration.

The backfill runs inside `contacts.0005` with the app registry of that migration
state, which has fewer fields than the final models (the address split arrives
in 0013-0015). These tests migrate a real database to 0004, store legacy rows
through the historical registry, run the real migrations on, and read the result
through the final models.
"""

import os
import pathlib
import sqlite3
import subprocess
import sys

import pytest
from django.db.migrations.executor import MigrationExecutor

from koalixcrm.contacts import backfill

BEFORE_BACKFILL = [("contacts", "0004_party_data_model")]
REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]


def _manage_migrate(database_path, *args):
    """Run the real `manage.py migrate` against the database file, as a deployment does.

    A separate process keeps the migration state of the rest of the chain out of
    this test process.
    """
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "projectsettings.settings.production_docker_postgres_settings",
        "SECRET_KEY": "test-only",
        "SQL_ENGINE": "django.db.backends.sqlite3",
        "SQL_DATABASE": str(database_path),
        "KOALIXCRM_LANGUAGE_CODE": "de-ch",
    }
    done = subprocess.run(
        [sys.executable, "manage.py", "migrate", "--noinput", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr[-2000:]


def _executor(connection):
    return MigrationExecutor(connection)


def _legacy_rows(apps):
    User = apps.get_model("auth", "User")
    Supplier = apps.get_model("contacts", "Supplier")
    Person = apps.get_model("contacts", "Person")
    PostalAddressForContact = apps.get_model("contacts", "PostalAddressForContact")
    user = User.objects.create(username="legacy")
    contact = Supplier.objects.create(name="Müller AG", last_modified_by=user, offers_shipment_to_customers=True)
    Person.objects.create(name="Zoë", pre_name="Anna", email="a@example.org", phone="+41000", prefix="W")
    PostalAddressForContact.objects.create(
        person_id=contact.pk,
        purpose="O",
        address_line_1="Bahnhofstrasse 12",
        address_line_2="c/o Büro",
        address_line_3="Stock 3",
        address_line_4="Hinterhaus",
        zip_code=8001,
        town="Zürich",
        country="CH",
    )
    return contact.pk


@pytest.fixture
def migrated_to_0004(file_database):
    executor = _executor(file_database)
    executor.migrate(BEFORE_BACKFILL)
    return file_database


def _supplier_columns(connection):
    with connection.cursor() as cursor:
        return {c.name for c in connection.introspection.get_table_description(cursor, "crm_supplier")}


def test_historical_address_model_has_only_the_pre_split_fields(migrated_to_0004):
    apps = _executor(migrated_to_0004).loader.project_state(BEFORE_BACKFILL).apps
    names = {f.name for f in apps.get_model("contacts", "Address")._meta.get_fields()}
    assert {"address_line_1", "address_line_4"} <= names
    assert not names & {"street", "number", "additional_address_line_1"}


def test_backfill_with_a_legacy_postal_address_survives_the_address_split(migrated_to_0004, settings):
    apps = _executor(migrated_to_0004).loader.project_state(BEFORE_BACKFILL).apps
    _legacy_rows(apps)
    path = migrated_to_0004.settings_dict["NAME"]
    migrated_to_0004.close()

    _manage_migrate(path, "contacts", "0015_address_split_step3_remove")

    with sqlite3.connect(path) as db:
        columns = {r[1] for r in db.execute("PRAGMA table_info(crm_address)")}
        assert not columns & {"address_line_1", "address_line_4"}
        row = db.execute(
            "SELECT street, number, additional_address_line_1, additional_address_line_2, "
            "additional_address_line_3, zip_code, town, country FROM crm_address"
        ).fetchall()
    # de-ch: a trailing house number is the number (the split of the address migration).
    assert row == [("Bahnhofstrasse", "12", "c/o Büro", "Stock 3", "Hinterhaus", "8001", "Zürich", "CH")]


def test_supplier_column_of_a_1_14_database_is_aligned_with_the_migration_state(migrated_to_0004):
    with migrated_to_0004.cursor() as cursor:
        cursor.execute(
            'ALTER TABLE crm_supplier RENAME COLUMN "offersShipmentToCustomers" TO offers_shipment_to_customers'
        )
    assert "offers_shipment_to_customers" in _supplier_columns(migrated_to_0004)
    path = migrated_to_0004.settings_dict["NAME"]
    migrated_to_0004.close()

    _manage_migrate(path, "contacts", "0005_backfill_party")

    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM crm_party").fetchone()[0] == 0


def test_align_is_a_no_op_without_a_schema_editor_or_on_a_current_column(migrated_to_0004):
    backfill.align_legacy_supplier_column(None, None)
    columns = _supplier_columns(migrated_to_0004)
    with migrated_to_0004.schema_editor() as editor:
        backfill.align_legacy_supplier_column(None, editor)
    assert _supplier_columns(migrated_to_0004) == columns
