# -*- coding: utf-8 -*-
"""CI proof of the safeguarded upgrade from 1.14.x to v2 (REQ-0043, ADR-0026 section D).

This module owns the whole proof: it builds a 1.14.x database with the code of the git tag (Python 3.10, own
virtualenv, run as subprocess), upgrades it with the code under test (this interpreter), and compares the result.
The two code generations share nothing but the database. The workflow only builds the environments and calls pytest.

Environment (the module skips itself when ``KOALIXCRM_UPGRADE_TEST_DB`` is not set, so the normal unit run, which
selects by marker ``not front_end_tests and not integration``, does not execute it):

    KOALIXCRM_UPGRADE_TEST_DB        ``sqlite`` or ``postgresql``
    KOALIXCRM_UPGRADE_TEST_V1_DIR    checkout of the 1.14.x tag
    KOALIXCRM_UPGRADE_TEST_V1_PYTHON interpreter (Python 3.10) of the virtualenv of the 1.14.x side
    KOALIXCRM_UPGRADE_TEST_REQUIRE_DOCKER  ``1``: a missing Docker daemon fails the image test instead of skipping it
    SQL_ENGINE, SQL_DATABASE, SQL_USER, SQL_PASSWORD, SQL_HOST, SQL_PORT   PostgreSQL only; the SQLite leg picks a
                                     database file in a temporary directory itself

Run: ``pytest tests/upgrade_from_1_14 -m upgrade_from_1_14``. The order of the tests is the order of the scenario;
tests that need the upgraded database trigger it themselves once.
"""
from __future__ import annotations

import dataclasses
import datetime
import decimal
import hashlib
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Callable

import pytest

from koalixcrm.upgrade_safeguard import messages

ENV_DB = "KOALIXCRM_UPGRADE_TEST_DB"
ENV_V1_DIR = "KOALIXCRM_UPGRADE_TEST_V1_DIR"
ENV_V1_PYTHON = "KOALIXCRM_UPGRADE_TEST_V1_PYTHON"
ENV_REQUIRE_DOCKER = "KOALIXCRM_UPGRADE_TEST_REQUIRE_DOCKER"

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
V1_SIDE_DIR = pathlib.Path(__file__).resolve().parent / "v1_side"
BUILT_IN_SETTINGS = "projectsettings.settings.production_docker_postgres_settings"
V1_SETTINGS = "v1_settings"
TEST_SECRET_KEY = "upgrade-test-only-not-a-secret"
LAST_V1_MIGRATION = ("crm", "0059_auto_20240329_2207")
SAMPLE_MINIMUM = 3
COMMAND_TIMEOUT = 900

pytestmark = [
    pytest.mark.upgrade_from_1_14,
    pytest.mark.skipif(
        not (os.environ.get(ENV_DB) and os.environ.get(ENV_V1_DIR) and os.environ.get(ENV_V1_PYTHON)),
        reason=f"{ENV_DB}, {ENV_V1_DIR} and {ENV_V1_PYTHON} are not set (see module docstring)",
    ),
]


# --------------------------------------------------------------------------------------------------------------
# Value normalisation: the same logical value read from SQLite or PostgreSQL, from 1.14.x or v2, must compare equal.
# --------------------------------------------------------------------------------------------------------------

def _datetime(value) -> str:
    if isinstance(value, str):
        value = datetime.datetime.fromisoformat(value)
    if value.tzinfo is not None:
        value = value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return value.replace(microsecond=0).isoformat(sep=" ")


NORMALISERS: dict[str, Callable[[object], object]] = {
    "str": str,
    "int": int,
    "bool": lambda v: bool(int(v)),
    "date": lambda v: str(v)[:10],
    "datetime": _datetime,
    "decimal": lambda v: str(decimal.Decimal(str(v)).quantize(decimal.Decimal("0.0001"))),
    # The v2 address split moves a house number out of the street line; compare the words, not their order.
    "words": lambda v: " ".join(sorted(str(v).split())),
}


def normalise(value, kind: str):
    return None if value is None else NORMALISERS[kind](value)


# --------------------------------------------------------------------------------------------------------------
# Manifest written by the 1.14.x side
# --------------------------------------------------------------------------------------------------------------

class Manifest:
    def __init__(self, data: dict):
        self.data = data

    @classmethod
    def load(cls, path: pathlib.Path) -> "Manifest":
        return cls(json.loads(path.read_text(encoding="utf-8")))

    @property
    def tables(self) -> dict:
        return self.data["tables"]

    def count(self, table: str) -> int:
        return self.tables[table]["count"]

    def rows(self, table: str) -> list[dict]:
        return self.tables[table]["rows"]

    def all_rows(self, table: str) -> list[dict]:
        """Every row of a table; fails when the manifest holds only a sample."""
        rows = self.rows(table)
        assert len(rows) == self.count(table), f"{table}: manifest holds {len(rows)} of {self.count(table)} rows"
        return rows

    def follow(self, row: dict, path: str):
        """Value behind ``column`` or ``fk_column->table.column[->...]`` of a 1.14 row."""
        column, *hops = path.split("->")
        value = row[column]
        for hop in hops:
            table, target = hop.split(".")
            matches = [r for r in self.rows(table) if r.get("id") == value]
            assert len(matches) == 1, f"manifest: {table} id {value!r} not found for path {path!r}"
            row = matches[0]
            value = row[target]
        return value


# --------------------------------------------------------------------------------------------------------------
# Mapping table: 1.14 table and field -> v2 table and field, per entity group of REQ-0043 AC-4.
# A field is (name, 1.14 source, kind). The 1.14 source is a column, a path ``fk->table.column`` or a function.
# The v2 side is one SELECT per group whose output columns carry the same names.
# --------------------------------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Group:
    entity: str
    v1_table: str
    v2_table: str
    v2_select: str
    fields: tuple
    v2_where: str = ""
    expected_count: Callable[[Manifest], int] | None = None
    check_count: bool = True
    v1_filter: Callable[[dict], bool] = lambda row: True


def _full_name(row: dict) -> str:
    return " ".join(part for part in (row["pre_name"], row["name"]) if part)


_PURPOSE = {"H": "other", "O": "billing", "P": "other", "B": "billing"}


GROUPS: tuple[Group, ...] = (
    Group(
        "Organisationen", "crm_contact", "crm_organization",
        "SELECT p.display_name AS name, o.legal_name AS legal_name "
        "FROM crm_organization o JOIN crm_party p ON p.id = o.party_ptr_id",
        (("name", "name", "str"), ("legal_name", "name", "str")),
    ),
    Group(
        "Personen", "crm_person", "crm_partycontact",
        "SELECT c.family_name AS name, c.given_name AS pre_name, c.prefix AS prefix, p.display_name AS display "
        "FROM crm_partycontact c JOIN crm_party p ON p.id = c.party_ptr_id",
        (("name", "name", "str"), ("pre_name", "pre_name", "str"), ("prefix", "prefix", "str"),
         ("display", lambda m, r: _full_name(r), "str")),
    ),
    Group(
        "Rolle Kunde", "crm_customer", "crm_partyrole",
        "SELECT p.display_name AS party, r.role_type AS role_type "
        "FROM crm_partyrole r JOIN crm_party p ON p.id = r.party_id WHERE r.role_type = 'customer'",
        (("party", "contact_ptr_id->crm_contact.name", "str"), ("role_type", lambda m, r: "customer", "str")),
        v2_where="role_type = 'customer'",
    ),
    Group(
        "Rolle Lieferant", "crm_supplier", "crm_partyrole",
        "SELECT p.display_name AS party, r.role_type AS role_type "
        "FROM crm_partyrole r JOIN crm_party p ON p.id = r.party_id WHERE r.role_type = 'supplier'",
        (("party", "contact_ptr_id->crm_contact.name", "str"), ("role_type", lambda m, r: "supplier", "str")),
        v2_where="role_type = 'supplier'",
    ),
    Group(
        "Mitgliedschaften", "crm_contactpersonassociation", "crm_organizationmembership",
        "SELECT o.display_name AS organization, c.display_name AS member, m.title AS title "
        "FROM crm_organizationmembership m JOIN crm_party o ON o.id = m.organization_id "
        "JOIN crm_party c ON c.id = m.contact_id",
        (("organization", "contact_id->crm_contact.name", "str"),
         ("member", lambda m, r: _full_name(next(p for p in m.rows("crm_person") if p["id"] == r["person_id"])), "str"),
         ("title", "person_id->crm_person.role", "str")),
    ),
    Group(
        "Adresszuordnungen", "crm_postaladdressforcontact", "crm_addressassignment",
        "SELECT p.display_name AS party, a.zip_code AS zip_code, a.town AS town, a.state AS state, "
        "a.country AS country, a.street AS street, a.number AS number, "
        "a.additional_address_line_1 AS line_2, s.purpose AS purpose "
        "FROM crm_addressassignment s JOIN crm_party p ON p.id = s.party_id JOIN crm_address a ON a.id = s.address_id",
        (("party", "person_id->crm_contact.name", "str"),
         ("zip_code", "postaladdress_ptr_id->crm_postaladdress.zip_code", "str"),
         ("town", "postaladdress_ptr_id->crm_postaladdress.town", "str"),
         ("state", "postaladdress_ptr_id->crm_postaladdress.state", "str"),
         ("country", "postaladdress_ptr_id->crm_postaladdress.country", "str"),
         ("street_words", "postaladdress_ptr_id->crm_postaladdress.address_line_1", "words"),
         ("line_2", "postaladdress_ptr_id->crm_postaladdress.address_line_2", "str"),
         ("purpose", lambda m, r: _PURPOSE[r["purpose"]], "str")),
    ),
    Group(
        "E-Mail-Zuordnungen (Kontakt)", "crm_emailaddressforcontact", "crm_emailassignment",
        "SELECT p.display_name AS party, e.email AS email "
        "FROM crm_emailassignment s JOIN crm_party p ON p.id = s.party_id JOIN crm_partyemail e ON e.id = s.email_id",
        (("party", "person_id->crm_contact.name", "str"), ("email", "emailaddress_ptr_id->crm_emailaddress.email", "str")),
        expected_count=lambda m: m.count("crm_emailaddressforcontact")
        + sum(1 for r in m.all_rows("crm_person") if r["email"]),
    ),
    Group(
        "E-Mail-Zuordnungen (Person)", "crm_person", "crm_emailassignment",
        "SELECT p.display_name AS party, e.email AS email "
        "FROM crm_emailassignment s JOIN crm_party p ON p.id = s.party_id JOIN crm_partyemail e ON e.id = s.email_id",
        (("party", lambda m, r: _full_name(r), "str"), ("email", "email", "str")),
        check_count=False, v1_filter=lambda row: bool(row["email"]),
    ),
    Group(
        "Telefonzuordnungen (Kontakt)", "crm_phoneaddressforcontact", "crm_phoneassignment",
        "SELECT p.display_name AS party, n.phone_e164 AS phone "
        "FROM crm_phoneassignment s JOIN crm_party p ON p.id = s.party_id JOIN crm_phonenumber n ON n.id = s.phone_id",
        (("party", "person_id->crm_contact.name", "str"), ("phone", "phoneaddress_ptr_id->crm_phoneaddress.phone", "str")),
        expected_count=lambda m: m.count("crm_phoneaddressforcontact")
        + sum(1 for r in m.all_rows("crm_person") if r["phone"]),
    ),
    Group(
        "Telefonzuordnungen (Person)", "crm_person", "crm_phoneassignment",
        "SELECT p.display_name AS party, n.phone_e164 AS phone "
        "FROM crm_phoneassignment s JOIN crm_party p ON p.id = s.party_id JOIN crm_phonenumber n ON n.id = s.phone_id",
        (("party", lambda m, r: _full_name(r), "str"), ("phone", "phone", "str")),
        check_count=False, v1_filter=lambda row: bool(row["phone"]),
    ),
    Group(
        "Kundengruppen", "crm_customergroup", "crm_partygroup",
        "SELECT name AS name FROM crm_partygroup WHERE role_type_scope = 'customer'",
        (("name", "name", "str"),),
        v2_where="role_type_scope = 'customer'",
    ),
    Group(
        "Kundengruppen-Mitgliedschaften", "crm_customer_is_member_of", "crm_partygroupmembership",
        "SELECT p.display_name AS party, g.name AS group_name "
        "FROM crm_partygroupmembership m JOIN crm_party p ON p.id = m.party_id "
        "JOIN crm_partygroup g ON g.id = m.party_group_id",
        (("party", "customer_id->crm_contact.name", "str"), ("group_name", "customergroup_id->crm_customergroup.name", "str")),
    ),
    Group(
        "Verträge", "crm_contract", "crm_contract",
        "SELECT c.description AS description, b.display_name AS buyer, s.display_name AS supplier, "
        "cur.short_name AS currency "
        "FROM crm_contract c LEFT JOIN crm_party b ON b.id = c.buyer_party_id "
        "LEFT JOIN crm_party s ON s.id = c.supplier_party_id JOIN crm_currency cur ON cur.id = c.default_currency_id",
        (("description", "description", "str"), ("buyer", "default_customer_id->crm_contact.name", "str"),
         ("supplier", "default_supplier_id->crm_contact.name", "str"),
         ("currency", "default_currency_id->crm_currency.short_name", "str")),
    ),
    Group(
        "Dokumente", "crm_salesdocument", "crm_commercialdocument",
        "SELECT d.description AS description, d.party_reference AS reference, d.discount AS discount, "
        "d.last_calculated_price AS price, d.last_calculated_tax AS tax, d.last_pricing_date AS pricing_date, "
        "d.custom_date_field AS custom_date, p.display_name AS party "
        "FROM crm_commercialdocument d JOIN crm_party p ON p.id = d.party_id",
        (("description", "description", "str"), ("reference", "external_reference", "str"),
         ("discount", "discount", "decimal"), ("price", "last_calculated_price", "decimal"),
         ("tax", "last_calculated_tax", "decimal"), ("pricing_date", "last_pricing_date", "date"),
         ("custom_date", "custom_date_field", "date"), ("party", "customer_id->crm_contact.name", "str")),
    ),
    Group(
        "Angebote", "crm_quote", "crm_quotation",
        "SELECT d.description AS description, q.valid_until AS valid_until, q.status AS status "
        "FROM crm_quotation q JOIN crm_commercialdocument d ON d.id = q.commercialdocument_ptr_id",
        (("description", "salesdocument_ptr_id->crm_salesdocument.description", "str"),
         ("valid_until", "valid_until", "date"), ("status", "status", "str")),
    ),
    Group(
        "Rechnungen", "crm_invoice", "crm_invoice",
        "SELECT d.description AS description, i.payable_until AS payable_until, "
        "i.payment_bank_reference AS bank_reference, i.status AS status "
        "FROM crm_invoice i JOIN crm_commercialdocument d ON d.id = i.commercialdocument_ptr_id",
        (("description", "salesdocument_ptr_id->crm_salesdocument.description", "str"),
         ("payable_until", "payable_until", "date"), ("bank_reference", "payment_bank_reference", "str"),
         ("status", "status", "str")),
    ),
    Group(
        "Positionen", "crm_salesdocumentposition", "crm_commercialdocumentposition",
        "SELECT pos.position_number AS position_number, pos.quantity AS quantity, pos.description AS description, "
        "pos.discount AS discount, pos.position_price_per_unit AS unit_price, pos.sent_on AS sent_on, "
        "pos.last_calculated_price AS net, pos.last_calculated_tax AS tax, pos.last_pricing_date AS pricing_date, "
        "d.description AS document "
        "FROM crm_commercialdocumentposition c JOIN crm_position pos ON pos.id = c.position_ptr_id "
        "JOIN crm_commercialdocument d ON d.id = c.commercial_document_id",
        (("position_number", "position_ptr_id->crm_position.position_number", "int"),
         ("quantity", "position_ptr_id->crm_position.quantity", "decimal"),
         ("description", "position_ptr_id->crm_position.description", "str"),
         ("discount", "position_ptr_id->crm_position.discount", "decimal"),
         ("unit_price", "position_ptr_id->crm_position.position_price_per_unit", "decimal"),
         ("sent_on", "position_ptr_id->crm_position.sent_on", "date"),
         ("net", "position_ptr_id->crm_position.last_calculated_price", "decimal"),
         ("tax", "position_ptr_id->crm_position.last_calculated_tax", "decimal"),
         ("pricing_date", "position_ptr_id->crm_position.last_pricing_date", "date"),
         ("document", "sales_document_id->crm_salesdocument.description", "str")),
    ),
    Group(
        "Preise", "crm_productprice", "crm_productprice",
        "SELECT pr.price AS price, pr.valid_from AS valid_from, pr.valid_until AS valid_until, "
        "g.name AS group_name, prod.title AS product "
        "FROM crm_productprice pp JOIN crm_price pr ON pr.id = pp.price_ptr_id "
        "LEFT JOIN crm_partygroup g ON g.id = pr.party_group_id "
        "JOIN products_productvariant v ON v.id = pp.variant_id JOIN products_product prod ON prod.id = v.product_id",
        (("price", "price_ptr_id->crm_price.price", "decimal"),
         ("valid_from", "price_ptr_id->crm_price.valid_from", "date"),
         ("valid_until", "price_ptr_id->crm_price.valid_until", "date"),
         ("group_name", "price_ptr_id->crm_price.customer_group_id->crm_customergroup.name", "str"),
         ("product", "product_type_id->crm_producttype.title", "str")),
    ),
    Group(
        "Kundengruppen-Umrechner", "crm_customergrouptransform", "crm_customergrouptransform",
        "SELECT f.name AS from_group, t.name AS to_group, prod.title AS product, x.factor AS factor "
        "FROM crm_customergrouptransform x JOIN crm_partygroup f ON f.id = x.from_party_group_id "
        "JOIN crm_partygroup t ON t.id = x.to_party_group_id JOIN products_product prod ON prod.id = x.product_type_id",
        (("from_group", "from_customer_group_id->crm_customergroup.name", "str"),
         ("to_group", "to_customer_group_id->crm_customergroup.name", "str"),
         ("product", "product_type_id->crm_producttype.title", "str"), ("factor", "factor", "decimal")),
    ),
    Group(
        "Produkte", "crm_producttype", "products_product",
        "SELECT title AS title, description AS description, product_type_identifier AS identifier FROM products_product",
        (("title", "title", "str"), ("description", "description", "str"),
         ("identifier", "product_type_identifier", "str")),
    ),
    Group(
        "Konten", "accounting_account", "accounting_account",
        "SELECT account_number AS number, title AS title, account_type AS account_type, description AS description "
        "FROM accounting_account",
        (("number", "account_number", "int"), ("title", "title", "str"), ("account_type", "account_type", "str"),
         ("description", "description", "str")),
    ),
    Group(
        "Buchungen", "accounting_booking", "accounting_booking",
        "SELECT b.amount AS amount, b.description AS description, b.booking_date AS booking_date, "
        "f.account_number AS from_account, t.account_number AS to_account "
        "FROM accounting_booking b JOIN accounting_account f ON f.id = b.from_account_id "
        "JOIN accounting_account t ON t.id = b.to_account_id",
        (("amount", "amount", "decimal"), ("description", "description", "str"),
         ("booking_date", "booking_date", "datetime"),
         ("from_account", "from_account_id->accounting_account.account_number", "int"),
         ("to_account", "to_account_id->accounting_account.account_number", "int")),
    ),
    Group(
        "Dokumentvorlagen", "djangoUserExtension_documenttemplate", "djangoUserExtension_documenttemplate",
        'SELECT title AS title, xsl_file AS xsl_file, fop_config_file AS fop_config_file, logo AS logo '
        'FROM "djangoUserExtension_documenttemplate"',
        (("title", "title", "str"), ("xsl_file", "xsl_file", "str"), ("fop_config_file", "fop_config_file", "str"),
         ("logo", "logo", "str")),
    ),
)

# Tables that keep their name or are renamed; only the row counts are compared (fields are covered above).
COUNT_ONLY = (
    ("Angebotsvorlagen", "djangoUserExtension_quotetemplate", "djangoUserExtension_quotationtemplate"),
    ("Rechnungsvorlagen", "djangoUserExtension_invoicetemplate", "djangoUserExtension_invoicetemplate"),
    ("Positionen (Basistabelle)", "crm_position", "crm_position"),
)


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


# --------------------------------------------------------------------------------------------------------------
# Database access (plain DB-API; this module never imports the code under test beyond the message definitions)
# --------------------------------------------------------------------------------------------------------------

class Database:
    def __init__(self, kind: str, directory: pathlib.Path):
        self.kind = kind
        self.directory = directory
        if kind == "sqlite":
            self.sqlite_path = directory / "koalix.sqlite3"
            self.env = {"SQL_ENGINE": "django.db.backends.sqlite3", "SQL_DATABASE": str(self.sqlite_path)}
        else:
            self.env = {
                name: os.environ.get(name, "")
                for name in ("SQL_ENGINE", "SQL_DATABASE", "SQL_USER", "SQL_PASSWORD", "SQL_HOST", "SQL_PORT")
            }
            assert self.env["SQL_ENGINE"] == "django.db.backends.postgresql", "SQL_ENGINE must name the PostgreSQL driver"
            assert self.env["SQL_DATABASE"], "SQL_DATABASE is required for the PostgreSQL leg"

    def connect(self):
        if self.kind == "sqlite":
            if not self.sqlite_path.exists():
                raise FileNotFoundError(self.sqlite_path)
            return sqlite3.connect(f"file:{self.sqlite_path}?mode=ro", uri=True)
        import psycopg2

        connection = psycopg2.connect(
            dbname=self.env["SQL_DATABASE"], user=self.env["SQL_USER"], password=self.env["SQL_PASSWORD"],
            host=self.env["SQL_HOST"] or None, port=self.env["SQL_PORT"] or None,
        )
        connection.autocommit = True
        return connection

    def execute(self, sql: str, params: tuple = ()) -> list[tuple]:
        connection = self.connect()
        try:
            cursor = connection.cursor()
            cursor.execute(sql, params)
            return cursor.fetchall() if cursor.description else []
        finally:
            connection.close()

    def reset(self) -> None:
        """An empty database: new file (SQLite) or empty public schema and no snapshot schema (PostgreSQL)."""
        if self.kind == "sqlite":
            return
        connection = self.connect()
        try:
            cursor = connection.cursor()
            cursor.execute(f"DROP SCHEMA IF EXISTS {messages.POSTGRESQL_SNAPSHOT_SCHEMA} CASCADE")
            cursor.execute("DROP SCHEMA public CASCADE")
            cursor.execute("CREATE SCHEMA public")
        finally:
            connection.close()

    # -- introspection --------------------------------------------------------------------------------------
    def table_names(self) -> list[str]:
        if self.kind == "sqlite":
            rows = self.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        else:
            rows = self.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' ORDER BY table_name")
        return [row[0] for row in rows]

    def count(self, table: str, schema: str | None = None) -> int:
        name = _quote(table) if schema is None else f"{_quote(schema)}.{_quote(table)}"
        return self.execute(f"SELECT COUNT(*) FROM {name}")[0][0]

    def schema_fingerprint(self) -> list:
        """Tables, columns and indexes with their definitions."""
        if self.kind == "sqlite":
            return [tuple(r) for r in self.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name")]
        columns = self.execute(
            "SELECT table_name, column_name, data_type, is_nullable, column_default, character_maximum_length, "
            "numeric_precision, numeric_scale FROM information_schema.columns "
            "WHERE table_schema = current_schema() ORDER BY table_name, ordinal_position")
        indexes = self.execute(
            "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() "
            "ORDER BY tablename, indexname")
        constraints = self.execute(
            "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE connamespace = current_schema()::regnamespace ORDER BY 1, 2")
        return [tuple(map(str, r)) for r in columns + indexes + constraints]

    def migration_rows(self) -> list[tuple]:
        return [tuple(map(str, r)) for r in self.execute("SELECT app, name, applied FROM django_migrations ORDER BY app, name")]

    def data_fingerprint(self) -> dict[str, str]:
        """Per table, a digest of all rows (order independent)."""
        digests = {}
        for table in self.table_names():
            rows = sorted(
                repr(tuple(bytes(v) if isinstance(v, memoryview) else v for v in r))
                for r in self.execute(f"SELECT * FROM {_quote(table)}")
            )
            digests[table] = hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()
        return digests

    def snapshot_locations(self) -> list[str]:
        if self.kind == "sqlite":
            prefix = self.sqlite_path.name + ".v1.14-backup-"
            return sorted(p.name for p in self.directory.iterdir() if p.name.startswith(prefix) and p.name.endswith(".sqlite3"))
        rows = self.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name = %s",
                            (messages.POSTGRESQL_SNAPSHOT_SCHEMA,))
        return [row[0] for row in rows]

    def snapshot_table_counts(self) -> dict[str, int]:
        locations = self.snapshot_locations()
        assert len(locations) == 1, f"expected exactly one snapshot, found {locations}"
        if self.kind == "sqlite":
            copy = sqlite3.connect(f"file:{self.directory / locations[0]}?mode=ro", uri=True)
            try:
                names = [r[0] for r in copy.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
                return {n: copy.execute(f"SELECT COUNT(*) FROM {_quote(n)}").fetchone()[0] for n in names}
            finally:
                copy.close()
        names = [r[0] for r in self.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = %s AND table_type = 'BASE TABLE'",
            (messages.POSTGRESQL_SNAPSHOT_SCHEMA,))]
        return {n: self.count(n, schema=messages.POSTGRESQL_SNAPSHOT_SCHEMA) for n in names}

    def snapshot_contact_keys(self) -> list[int]:
        locations = self.snapshot_locations()
        if self.kind == "sqlite":
            copy = sqlite3.connect(f"file:{self.directory / locations[0]}?mode=ro", uri=True)
            try:
                return sorted(r[0] for r in copy.execute("SELECT id FROM crm_contact"))
            finally:
                copy.close()
        rows = self.execute(f"SELECT id FROM {messages.POSTGRESQL_SNAPSHOT_SCHEMA}.crm_contact")
        return sorted(r[0] for r in rows)


# --------------------------------------------------------------------------------------------------------------
# Subprocess helpers
# --------------------------------------------------------------------------------------------------------------

@dataclasses.dataclass
class Result:
    command: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        return self.stdout + self.stderr

    def describe(self) -> str:
        return f"$ {' '.join(self.command)}\nexit {self.returncode}\n--- stdout\n{self.stdout[-4000:]}\n--- stderr\n{self.stderr[-4000:]}"


def _run(command: list[str], env: dict, cwd: pathlib.Path, timeout: int = COMMAND_TIMEOUT) -> Result:
    completed = subprocess.run(command, env=env, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return Result(command, completed.returncode, completed.stdout, completed.stderr)


def _clean_environment() -> dict:
    """Process environment without anything of the gate: every test sets what it needs."""
    env = {k: v for k, v in os.environ.items()
           if k not in (messages.BACKUP_CONFIRMED_VARIABLE, messages.SNAPSHOT_VARIABLE, "PYTHONPATH",
                        "DJANGO_SETTINGS_MODULE", "PYTHONHOME", "VIRTUAL_ENV")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


class Scenario:
    """One database through the whole story: 1.14.x build, refusals, upgrade, second run."""

    def __init__(self, kind: str, directory: pathlib.Path):
        self.db = Database(kind, directory)
        self.v1_dir = pathlib.Path(os.environ[ENV_V1_DIR]).resolve()
        self.v1_python = os.environ[ENV_V1_PYTHON]
        self.manifest_path = directory / "manifest-before.json"
        self.upgrade_results: list[Result] | None = None
        self.second_run: dict | None = None

    # -- 1.14.x side (subprocess, interpreter and settings of the 1.14.x side) --------------------------------
    def v1_env(self) -> dict:
        env = _clean_environment()
        env.update(self.db.env)
        env["PYTHONPATH"] = os.pathsep.join([str(self.v1_dir), str(V1_SIDE_DIR)])
        env["DJANGO_SETTINGS_MODULE"] = V1_SETTINGS
        return env

    def run_v1(self, *arguments: str) -> Result:
        return _run([self.v1_python, *arguments], self.v1_env(), self.v1_dir)

    def build_v1_database(self) -> None:
        self.db.reset()
        for step in (["-m", "django", "migrate", "--noinput"], [str(V1_SIDE_DIR / "seed.py")],
                     [str(V1_SIDE_DIR / "manifest.py"), str(self.manifest_path)]):
            result = self.run_v1(*step)
            assert result.returncode == 0, "1.14.x side failed:\n" + result.describe()
        self.manifest = Manifest.load(self.manifest_path)
        self.before_schema = self.db.schema_fingerprint()
        self.before_migrations = self.db.migration_rows()
        self.before_data = self.db.data_fingerprint()

    def v1_migration_names(self) -> set[tuple[str, str]]:
        code = ("import django, json; django.setup(); "
                "from django.db.migrations.loader import MigrationLoader; "
                "print(json.dumps(sorted(MigrationLoader(None).disk_migrations)))")
        result = self.run_v1("-c", code)
        assert result.returncode == 0, result.describe()
        return {tuple(item) for item in json.loads(result.stdout.strip().splitlines()[-1])}

    # -- v2 side (this interpreter, built-in production settings) ---------------------------------------------
    def v2_env(self, **extra: str) -> dict:
        env = _clean_environment()
        env.update(self.db.env)
        env["DJANGO_SETTINGS_MODULE"] = BUILT_IN_SETTINGS
        env["SECRET_KEY"] = TEST_SECRET_KEY
        env.update(extra)
        return env

    def run_v2(self, *arguments: str, **extra: str) -> Result:
        return _run([sys.executable, *arguments], self.v2_env(**extra), REPO_ROOT)

    def manage(self, command: str, *arguments: str, **extra: str) -> Result:
        return self.run_v2("manage.py", command, *arguments, **extra)

    def v2_migration_names(self) -> set[tuple[str, str]]:
        code = ("import django, json; django.setup(); "
                "from django.db.migrations.loader import MigrationLoader; "
                "print(json.dumps(sorted(MigrationLoader(None).disk_migrations)))")
        result = self.run_v2("-c", code)
        assert result.returncode == 0, result.describe()
        return {tuple(item) for item in json.loads(result.stdout.strip().splitlines()[-1])}

    # -- state ------------------------------------------------------------------------------------------------
    @property
    def upgraded(self) -> bool:
        return self.upgrade_results is not None

    def assert_untouched(self, why: str) -> None:
        assert not self.upgraded, "scenario error: the database was upgraded before a check that needs the 1.14 state"
        assert self.db.schema_fingerprint() == self.before_schema, f"{why}: tables or columns changed"
        assert self.db.migration_rows() == self.before_migrations, f"{why}: django_migrations changed"
        assert self.db.snapshot_locations() == [], f"{why}: a snapshot exists"

    def upgrade(self) -> list[Result]:
        if self.upgrade_results is None:
            confirmed = {messages.BACKUP_CONFIRMED_VARIABLE: messages.BACKUP_CONFIRMED_VALUE}
            self.upgrade_results = [self.manage("sync_split_migrations", **confirmed),
                                    self.manage("migrate", "--noinput", **confirmed)]
        return self.upgrade_results


@pytest.fixture(scope="module")
def scenario(tmp_path_factory) -> Scenario:
    state = Scenario(os.environ[ENV_DB], tmp_path_factory.mktemp("upgrade-db"))
    state.build_v1_database()
    return state


@pytest.fixture(scope="module")
def upgraded(scenario: Scenario) -> Scenario:
    results = scenario.upgrade()
    for result in results:
        assert result.returncode == 0, "upgrade failed:\n" + result.describe()
    return scenario


# --------------------------------------------------------------------------------------------------------------
# AC-1: synthetic 1.14 database
# --------------------------------------------------------------------------------------------------------------

def test_ac1_database_is_built_by_the_1_14_code(scenario: Scenario):
    log = {tuple(row[:2]) for row in scenario.before_migrations}
    assert LAST_V1_MIGRATION in log, f"{LAST_V1_MIGRATION} missing from django_migrations"
    v1_names = scenario.v1_migration_names()
    v2_only = scenario.v2_migration_names() - v1_names
    assert not (log & v2_only), f"v2 migrations in a 1.14 database: {sorted(log & v2_only)[:5]}"


def test_ac1_seed_contains_every_required_entity(scenario: Scenario):
    required = {
        "crm_contact": "organisations", "crm_person": "persons", "crm_customer": "customers",
        "crm_supplier": "suppliers", "crm_customergroup": "customer groups",
        "crm_postaladdressforcontact": "postal addresses", "crm_emailaddressforcontact": "e-mail addresses",
        "crm_phoneaddressforcontact": "phone numbers", "crm_contactpersonassociation": "person-organisation links",
        "crm_contract": "contracts", "crm_quote": "quotes", "crm_invoice": "invoices",
        "crm_salesdocumentposition": "positions", "crm_productprice": "prices with customer group",
        "crm_customergrouptransform": "customer group transforms", "crm_producttype": "products",
        "accounting_account": "accounts", "accounting_booking": "bookings",
        "djangoUserExtension_documenttemplate": "document templates",
    }
    for table, label in required.items():
        assert scenario.manifest.count(table) >= SAMPLE_MINIMUM, f"seed has too few {label} ({table})"
    contract = scenario.manifest.rows("crm_contract")[0]
    assert contract["default_customer_id"] and contract["default_supplier_id"]


def test_ac1_postgresql_server_is_version_16_and_role_is_a_non_superuser_owner(scenario: Scenario):
    if scenario.db.kind != "postgresql":
        pytest.skip("PostgreSQL leg only")
    expected_major = os.environ.get("KOALIXCRM_UPGRADE_TEST_POSTGRES_MAJOR")
    version = scenario.db.execute("SHOW server_version")[0][0]
    if expected_major:
        assert version.split(".")[0] == expected_major, f"server {version}, expected major {expected_major}"
    assert scenario.db.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")[0][0] is False
    owner = scenario.db.execute(
        "SELECT pg_get_userbyid(datdba) = current_user FROM pg_database WHERE datname = current_database()")
    assert owner[0][0] is True, "the test role does not own the database"


# --------------------------------------------------------------------------------------------------------------
# AC-2: refusal without confirmation
# --------------------------------------------------------------------------------------------------------------

REFUSAL_FIRST_LINE = messages.refusal_message().splitlines()[0]


@pytest.mark.parametrize("label,extra", [
    ("variable missing", {}),
    ("wrong value", {messages.BACKUP_CONFIRMED_VARIABLE: "yes"}),
    ("value with trailing blank", {messages.BACKUP_CONFIRMED_VARIABLE: messages.BACKUP_CONFIRMED_VALUE + " "}),
])
def test_ac2_refusal_without_correct_confirmation(scenario: Scenario, label: str, extra: dict):
    result = scenario.manage("sync_split_migrations", **extra)
    assert result.returncode != 0, f"{label}: sync_split_migrations exited 0\n" + result.describe()
    assert REFUSAL_FIRST_LINE in result.stderr, f"{label}: failed, but not with the refusal text\n" + result.describe()
    scenario.assert_untouched(label)
    assert scenario.db.data_fingerprint() == scenario.before_data, f"{label}: data changed"


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def test_ac2_refusal_through_the_prod_image_entrypoint(scenario: Scenario):
    if not _docker_available():
        if os.environ.get(ENV_REQUIRE_DOCKER) == "1":
            pytest.fail("Docker is required (KOALIXCRM_UPGRADE_TEST_REQUIRE_DOCKER=1) but not available")
        pytest.skip("no Docker daemon")
    tag = f"koalixcrm-django-upgrade-test:{uuid.uuid4().hex[:12]}"
    name = f"koalixcrm-upgrade-test-{uuid.uuid4().hex[:12]}"
    build = _run(["docker", "build", "-f", "docker/prod/Dockerfile.django", "-t", tag, "."],
                 _clean_environment(), REPO_ROOT)
    assert build.returncode == 0, "image build failed:\n" + build.describe()
    try:
        command = ["docker", "run", "--name", name]
        env_flags: dict[str, str] = {"SECRET_KEY": TEST_SECRET_KEY, "DJANGO_ALLOWED_HOSTS": "localhost"}
        env_flags.update(scenario.db.env)
        if scenario.db.kind == "sqlite":
            env_flags["SQL_DATABASE"] = "/db/" + scenario.db.sqlite_path.name
            command += ["-v", f"{scenario.db.directory}:/db"]
        else:
            command += ["--network", "host"]
        for key, value in env_flags.items():
            command += ["-e", f"{key}={value}"]
        # No DJANGO_SETTINGS_MODULE and no gate variable: the entrypoint's default (the built-in module) applies.
        try:
            run = _run(command + [tag], _clean_environment(), REPO_ROOT, timeout=300)
        except subprocess.TimeoutExpired:
            pytest.fail("the container kept running: the entrypoint did not stop at the refusal (gunicorn started?)")
        state = subprocess.run(["docker", "inspect", "-f", "{{.State.Status}} {{.State.ExitCode}}", name],
                               capture_output=True, text=True).stdout.split()
        assert state and state[0] == "exited", f"container not exited: {state}"
        assert int(state[1]) != 0 and run.returncode != 0, "container exited with 0\n" + run.describe()
        assert REFUSAL_FIRST_LINE in run.output, "container failed, but not with the refusal text\n" + run.describe()
        assert not re.search(r"Listening at|Starting gunicorn|Booting worker", run.output), "gunicorn started"
        assert "Collecting static files" not in run.output and "static files copied" not in run.output
        scenario.assert_untouched("prod image refusal")
        assert scenario.db.data_fingerprint() == scenario.before_data
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)


# --------------------------------------------------------------------------------------------------------------
# AC-5 (part): an existing snapshot schema aborts the upgrade attempt
# --------------------------------------------------------------------------------------------------------------

def test_ac5_existing_snapshot_schema_aborts_the_upgrade(scenario: Scenario):
    """REQ-0043 AC-5: a second attempt against a PostgreSQL database with the snapshot schema aborts.

    The SQLite counterpart is not asserted: ADR-0026 section 24 names only a file of the same name as an abort
    cause, and the timestamp in the name differs per run.
    """
    if scenario.db.kind != "postgresql":
        pytest.skip("PostgreSQL leg only (REQ-0043 AC-5)")
    confirmed = {messages.BACKUP_CONFIRMED_VARIABLE: messages.BACKUP_CONFIRMED_VALUE}
    scenario.db.execute(f"CREATE SCHEMA {messages.POSTGRESQL_SNAPSHOT_SCHEMA}")
    try:
        result = scenario.manage("sync_split_migrations", **confirmed)
        assert result.returncode != 0, "sync_split_migrations exited 0 with an existing snapshot\n" + result.describe()
        assert messages.snapshot_exists_message("").split("(")[0].strip() in result.stderr, result.describe()
        assert scenario.db.schema_fingerprint() == scenario.before_schema
        assert scenario.db.migration_rows() == scenario.before_migrations
        assert scenario.db.data_fingerprint() == scenario.before_data
        assert scenario.db.snapshot_locations() == [messages.POSTGRESQL_SNAPSHOT_SCHEMA]
        assert scenario.db.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = %s",
            (messages.POSTGRESQL_SNAPSHOT_SCHEMA,))[0][0] == 0, "the existing snapshot schema was changed"
    finally:
        scenario.db.execute(f"DROP SCHEMA IF EXISTS {messages.POSTGRESQL_SNAPSHOT_SCHEMA} CASCADE")
    scenario.assert_untouched("after removing the existing snapshot schema")


# --------------------------------------------------------------------------------------------------------------
# AC-3: successful upgrade
# --------------------------------------------------------------------------------------------------------------

def test_ac3_upgrade_with_confirmation_exits_zero(upgraded: Scenario):
    sync, migrate = upgraded.upgrade_results
    assert sync.returncode == 0, sync.describe()      # on PostgreSQL this is the proof of REQ-0038 AC-5
    assert migrate.returncode == 0, migrate.describe()


def test_ac3_every_v2_app_has_a_migration_in_the_log(upgraded: Scenario):
    apps_in_code = {app for app, _ in upgraded.v2_migration_names()}
    apps_in_log = {row[0] for row in upgraded.db.migration_rows()}
    assert apps_in_code - apps_in_log == set(), f"apps without a recorded migration: {sorted(apps_in_code - apps_in_log)}"


# --------------------------------------------------------------------------------------------------------------
# AC-4: data preservation
# --------------------------------------------------------------------------------------------------------------

def _v1_projection(group: Group, manifest: Manifest, row: dict) -> tuple:
    values = []
    for _, source, kind in group.fields:
        value = source(manifest, row) if callable(source) else manifest.follow(row, source)
        values.append(normalise(value, kind))
    return tuple(values)


def _v2_projection(group: Group, rows: list[tuple]) -> list[tuple]:
    kinds = [kind for *_, kind in group.fields]
    return [tuple(normalise(value, kind) for value, kind in zip(row, kinds)) for row in rows]


def _v2_rows_for(group: Group, db: Database) -> list[tuple]:
    rows = db.execute(group.v2_select)
    if group.entity == "Adresszuordnungen":
        # street and number are two v2 columns; fold them into the compared word list in the 1.14 column order
        folded = []
        for party, zip_code, town, state, country, street, number, line_2, purpose in rows:
            folded.append((party, zip_code, town, state, country, " ".join(p for p in (street, number) if p), line_2, purpose))
        return folded
    return rows


@pytest.mark.parametrize("group", GROUPS, ids=lambda g: g.entity)
def test_ac4_row_counts(upgraded: Scenario, group: Group):
    if not group.check_count:
        pytest.skip("counted together with the other source of the same v2 table")
    expected = group.expected_count(upgraded.manifest) if group.expected_count else upgraded.manifest.count(group.v1_table)
    where = f" WHERE {group.v2_where}" if group.v2_where else ""
    actual = upgraded.db.execute(f"SELECT COUNT(*) FROM {_quote(group.v2_table)}{where}")[0][0]
    assert actual == expected, f"Entität {group.entity}: {group.v1_table} had {expected} rows, {group.v2_table} has {actual}"


@pytest.mark.parametrize("entity,v1_table,v2_table", COUNT_ONLY, ids=[entry[0] for entry in COUNT_ONLY])
def test_ac4_row_counts_of_type_tables(upgraded: Scenario, entity: str, v1_table: str, v2_table: str):
    expected = upgraded.manifest.count(v1_table)
    actual = upgraded.db.count(v2_table)
    assert actual == expected, f"Entität {entity}: {v1_table} had {expected} rows, {v2_table} has {actual}"


@pytest.mark.parametrize("group", GROUPS, ids=lambda g: g.entity)
def test_ac4_sampled_values(upgraded: Scenario, group: Group):
    sample = [row for row in upgraded.manifest.rows(group.v1_table) if group.v1_filter(row)]
    assert len(sample) >= SAMPLE_MINIMUM, f"Entität {group.entity}: manifest holds {len(sample)} sampled rows"
    actual = _count_rows(_v2_projection(group, _v2_rows_for(group, upgraded.db)))
    missing = []
    for row in sample:
        projected = _v1_projection(group, upgraded.manifest, row)
        if actual.get(projected, 0) == 0:
            missing.append((row.get("id", row), projected))
    names = [name for name, *_ in group.fields]
    assert not missing, (
        f"Entität {group.entity}: {len(missing)} of {len(sample)} sampled 1.14 rows have no equal v2 row.\n"
        f"fields {names}\nfirst missing (1.14 row, expected values): {missing[0]}\n"
        f"v2 rows (first 5): {list(actual)[:5]}"
    )


def _count_rows(rows: list[tuple]) -> dict:
    counts: dict = {}
    for row in rows:
        counts[row] = counts.get(row, 0) + 1
    return counts


def test_ac4_non_ascii_values_are_unchanged(upgraded: Scenario):
    names = [r["name"] for r in upgraded.manifest.rows("crm_contact") if not r["name"].isascii()]
    assert names, "the seed contains no non-ASCII organisation name"
    present = {row[0] for row in upgraded.db.execute("SELECT display_name FROM crm_party")}
    assert set(names) <= present, f"non-ASCII names changed by the upgrade: {sorted(set(names) - present)}"


# The books of 1.14 know no workspace.
ACCOUNTING_TABLES = (
    "accounting_account", "accounting_accountingperiod", "accounting_booking", "accounting_productcategory",
    "accounting_productcategoryassignment", "accounting_taxaccountassignment",
)


@pytest.mark.parametrize("table", ACCOUNTING_TABLES)
def test_accounting_rows_are_in_the_default_workspace(upgraded: Scenario, table: str):
    default = upgraded.db.execute("SELECT id FROM crm_workspace WHERE name = 'Default Workspace'")[0][0]
    workspaces = [row[0] for row in upgraded.db.execute(f"SELECT workspace_id FROM {table}")]
    assert workspaces and set(workspaces) == {default}, f"{table}: {workspaces}"


def test_accounting_bookings_are_classified(upgraded: Scenario):
    rows = upgraded.db.execute("SELECT description, entry_kind, credit_note_reference_id FROM accounting_booking")
    kinds = {description: kind for description, kind, _ in rows}
    assert kinds.pop("Rechnung gebucht") == "document"
    assert kinds.pop("Zahlung erfasst") == "payment"
    assert kinds and set(kinds.values()) == {""}, kinds
    assert all(credit_note is None for *_, credit_note in rows)


def test_accounting_keeps_one_open_interest_account(upgraded: Scenario):
    rows = upgraded.db.execute("SELECT account_number, is_open_interest_account FROM accounting_account")
    assert [number for number, flag in rows if flag] == [1100]


def test_accounting_assignments_replace_the_1_14_columns(upgraded: Scenario):
    categories = upgraded.db.execute(
        "SELECT c.title FROM accounting_productcategoryassignment a "
        "JOIN accounting_productcategory c ON c.id = a.category_id")
    assert [title for (title,) in categories] == ["Dienstleistungen Größe"] * upgraded.manifest.count("crm_producttype")
    taxes = upgraded.db.execute(
        "SELECT activa.account_number, passiva.account_number FROM accounting_taxaccountassignment a "
        "JOIN accounting_account activa ON activa.id = a.activa_account_id "
        "JOIN accounting_account passiva ON passiva.id = a.passiva_account_id")
    assert [tuple(row) for row in taxes] == [(1000, 2000)]


# --------------------------------------------------------------------------------------------------------------
# Variants: one per product, and the one of its product on every document position
# --------------------------------------------------------------------------------------------------------------

def test_every_product_has_one_variant_with_a_sku_of_its_own(upgraded: Scenario):
    rows = upgraded.db.execute(
        "SELECT p.id, p.product_type_identifier, p.title, v.sku FROM products_product p "
        "LEFT JOIN products_productvariant v ON v.product_id = p.id ORDER BY p.id")
    assert len(rows) == upgraded.manifest.count("crm_producttype") == len({row[0] for row in rows}), rows
    assert all(sku for *_, sku in rows) and len({sku for *_, sku in rows}) == len(rows), rows
    twins = [(title, sku) for _, number, title, sku in rows if number == "P-001"]
    assert [sku for _, sku in twins] == ["P-001", "P-001-2"], rows
    unpriced = upgraded.db.execute(
        "SELECT COUNT(*) FROM crm_productprice pp JOIN products_productvariant v ON v.id = pp.variant_id "
        "JOIN products_product p ON p.id = v.product_id WHERE p.title = 'Produkt Doppelnummer'")
    assert unpriced[0][0] == 0


def test_the_upgrade_lists_products_that_share_a_number(upgraded: Scenario):
    migrate = upgraded.upgrade_results[1]
    listed = [line for line in migrate.stdout.splitlines() if "Duplicate product number" in line]
    assert len(listed) == 2 and all("'P-001'" in line for line in listed), migrate.describe()


def test_every_position_has_the_variant_of_its_product(upgraded: Scenario):
    wrong = upgraded.db.execute(
        "SELECT pos.id FROM crm_position pos LEFT JOIN products_productvariant v ON v.id = pos.variant_id "
        "WHERE (pos.product_type_id IS NULL AND pos.variant_id IS NOT NULL) "
        "OR (pos.product_type_id IS NOT NULL AND (v.id IS NULL OR v.product_id <> pos.product_type_id))")
    assert not wrong, f"positions without the variant of their product: {wrong}"
    booked = upgraded.db.execute(
        "SELECT pos.variant_id FROM accounting_booking b "
        "JOIN crm_commercialdocumentposition c ON c.commercial_document_id = b.booking_reference_id "
        "JOIN crm_position pos ON pos.id = c.position_ptr_id "
        "WHERE b.entry_kind = 'document' AND pos.product_type_id IS NOT NULL")
    assert booked and all(variant for (variant,) in booked), f"positions of the booked invoice: {booked}"


# --------------------------------------------------------------------------------------------------------------
# AC-5: snapshot
# --------------------------------------------------------------------------------------------------------------

def test_ac5_snapshot_exists(upgraded: Scenario):
    locations = upgraded.db.snapshot_locations()
    assert len(locations) == 1, f"expected exactly one snapshot, found {locations}"


def test_ac5_snapshot_has_the_row_counts_of_the_1_14_database(upgraded: Scenario):
    snapshot_counts = upgraded.db.snapshot_table_counts()
    expected = {table: data["count"] for table, data in upgraded.manifest.tables.items()}
    differences = {t: (expected[t], snapshot_counts.get(t)) for t in expected if snapshot_counts.get(t) != expected[t]}
    assert not differences, f"snapshot differs from the 1.14 database (table: (before, snapshot)): {differences}"


def test_ac5_snapshot_contact_keys_equal_the_source_keys(upgraded: Scenario):
    assert upgraded.db.snapshot_contact_keys() == sorted(upgraded.manifest.data["contact_pks"])


def test_ac5_status_command_reports_the_snapshot(upgraded: Scenario):
    result = upgraded.manage("v1_snapshot_status")
    assert result.returncode == 0, result.describe()
    assert messages.status_none_message() not in result.output, result.describe()


# --------------------------------------------------------------------------------------------------------------
# AC-6: second run
# --------------------------------------------------------------------------------------------------------------

def test_ac6_second_run_changes_nothing(upgraded: Scenario):
    before = (upgraded.db.schema_fingerprint(), upgraded.db.migration_rows(), upgraded.db.data_fingerprint(),
              upgraded.db.snapshot_locations())
    confirmed = {messages.BACKUP_CONFIRMED_VARIABLE: messages.BACKUP_CONFIRMED_VALUE}
    sync = upgraded.manage("sync_split_migrations", **confirmed)
    migrate = upgraded.manage("migrate", "--noinput", **confirmed)
    assert sync.returncode == 0, sync.describe()
    assert migrate.returncode == 0, migrate.describe()
    assert upgraded.db.schema_fingerprint() == before[0], "the second run changed the schema"
    assert upgraded.db.migration_rows() == before[1], "the second run changed django_migrations"
    assert upgraded.db.snapshot_locations() == before[3], "the second run created another snapshot"
    after = upgraded.db.data_fingerprint()
    changed = sorted(t for t in before[2] if before[2][t] != after.get(t))
    assert not changed and set(after) == set(before[2]), f"the second run changed rows of: {changed}"
