# -*- coding: utf-8 -*-
"""Forward / reverse logic for the legacy-to-Party backfill.

Kept as a standalone module (rather than inlined into the migration file) so
tests and management commands can call it directly — migration filenames
start with a digit and aren't valid Python module names for import.

Both functions accept Django's `apps` registry and a `schema_editor`. The
migration passes its historical `apps` + the schema editor; tests and
management commands pass `django.apps.apps` + `None`. Either works because
the code only uses `apps.get_model(...)`.

"""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Any

from django.conf import settings

if TYPE_CHECKING:
    from django.apps.registry import Apps
    from django.db.backends.base.schema import BaseDatabaseSchemaEditor

EPOCH = datetime.date(1970, 1, 1)


_LEADING_NUMBER_LOCALES = {"en", "en-us", "en-gb", "en-ca", "en-au"}


def _split_address_line_1(value: str | None) -> tuple[str | None, str | None]:
    """Split a legacy address_line_1 into (street, number).

    Mirrors the rule used by contacts.0014_address_split_step2_data so that
    backfilling from the legacy CSV/MTI rows produces the same shape as
    migrating an existing Address row.
    """
    if not value:
        return (value or None, None)
    code = (getattr(settings, "LANGUAGE_CODE", "") or "").lower()
    if code in _LEADING_NUMBER_LOCALES:
        tokens = value.split(" ", 1)
        if len(tokens) == 2 and tokens[0] and tokens[0][0].isdigit():
            return (tokens[1].strip() or None, tokens[0].strip() or None)
        return (value, None)
    tokens = value.rsplit(" ", 1)
    if len(tokens) == 2 and tokens[1] and tokens[1][0].isdigit():
        return (tokens[0].strip() or None, tokens[1].strip() or None)
    return (value, None)


_LEGACY_PURPOSE_MAP = {
    "H": "other",  # Private
    "O": "billing",  # Business
    "P": "other",  # Mobile Private — only meaningful for phone
    "B": "billing",  # Mobile Business — only meaningful for phone
}


def _map_purpose(legacy_code: str | None) -> str:
    if not legacy_code:
        return "other"
    return _LEGACY_PURPOSE_MAP.get(legacy_code, "other")


def _addr_key(row: Any) -> tuple[str, ...]:
    return (
        row.address_line_1 or "",
        row.address_line_2 or "",
        row.address_line_3 or "",
        row.address_line_4 or "",
        row.zip_code,
        row.town or "",
        row.state or "",
        row.country or "",
        row.subdivision_code or "",
    )


SUPPLIER_TABLE = "crm_supplier"
SUPPLIER_COLUMN_IN_STATE = "offersShipmentToCustomers"
SUPPLIER_COLUMN_IN_1_14 = "offers_shipment_to_customers"


def align_legacy_supplier_column(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    """Make `crm_supplier` carry the column name the migration state expects.

    `contacts.0001_initial` declares the column as `offersShipmentToCustomers`
    (what `crm.0001_initial` created). A 1.14.x database holds the snake_case
    name, because `crm.0058` renamed it, and `CreateModelIfNotExists` leaves an
    existing table as it is. Reading the legacy suppliers would then fail with
    "no such column". Renaming the column to the state's name fixes every
    database that still has the table (the table is dropped in 0009) and does
    nothing for databases created by `contacts.0001` itself.
    """
    if schema_editor is None:
        return
    connection = schema_editor.connection
    if SUPPLIER_TABLE not in connection.introspection.table_names():
        return
    with connection.cursor() as cursor:
        columns = {c.name for c in connection.introspection.get_table_description(cursor, SUPPLIER_TABLE)}
    if SUPPLIER_COLUMN_IN_1_14 in columns and SUPPLIER_COLUMN_IN_STATE not in columns:
        quote = schema_editor.quote_name
        schema_editor.execute(
            f"ALTER TABLE {quote(SUPPLIER_TABLE)} RENAME COLUMN {quote(SUPPLIER_COLUMN_IN_1_14)} "
            f"TO {quote(SUPPLIER_COLUMN_IN_STATE)}"
        )


def _address_values(Address: Any, pa: Any) -> dict[str, Any]:
    """Field values of a new Address, limited to the fields of `Address` at the registry's state.

    At the state of migration 0005 the model has `address_line_1..4`, and
    `0014_address_split_step2_data` turns them into street, number and the
    additional lines. Registries of a later state (after the split) have the
    split fields and receive the already split values.
    """
    common = {
        "zip_code": str(pa.zip_code) if pa.zip_code is not None else None,
        "town": pa.town,
        "state": pa.state,
        "country": pa.country,
        "subdivision_code": pa.subdivision_code,
    }
    field_names = {f.name for f in Address._meta.get_fields()}
    if "address_line_1" in field_names:
        lines = {
            "address_line_1": pa.address_line_1,
            "address_line_2": pa.address_line_2,
            "address_line_3": pa.address_line_3,
            "address_line_4": pa.address_line_4,
        }
    else:
        street, number = _split_address_line_1(pa.address_line_1)
        lines = {
            "street": street,
            "number": number,
            "additional_address_line_1": pa.address_line_2,
            "additional_address_line_2": pa.address_line_3,
            "additional_address_line_3": pa.address_line_4,
        }
    return {**lines, **common}


def forwards(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    LegacyContact = apps.get_model("contacts", "Contact")
    LegacyCustomer = apps.get_model("contacts", "Customer")
    LegacySupplier = apps.get_model("contacts", "Supplier")
    LegacyPerson = apps.get_model("contacts", "Person")
    LegacyContactPersonAssoc = apps.get_model("contacts", "ContactPersonAssociation")
    LegacyPostalAddr = apps.get_model("contacts", "PostalAddressForContact")
    LegacyEmailAddr = apps.get_model("contacts", "EmailAddressForContact")
    LegacyPhoneAddr = apps.get_model("contacts", "PhoneAddressForContact")
    LegacyCustomerGroup = apps.get_model("contacts", "CustomerGroup")

    Party = apps.get_model("contacts", "Party")
    Organization = apps.get_model("contacts", "Organization")
    PartyContact = apps.get_model("contacts", "PartyContact")
    PartyRole = apps.get_model("contacts", "PartyRole")
    OrganizationMembership = apps.get_model("contacts", "OrganizationMembership")
    Address = apps.get_model("contacts", "Address")
    AddressAssignment = apps.get_model("contacts", "AddressAssignment")
    PhoneNumber = apps.get_model("contacts", "PhoneNumber")
    PhoneAssignment = apps.get_model("contacts", "PhoneAssignment")
    PartyEmail = apps.get_model("contacts", "PartyEmail")
    EmailAssignment = apps.get_model("contacts", "EmailAssignment")
    PartyGroup = apps.get_model("contacts", "PartyGroup")
    PartyGroupMembership = apps.get_model("contacts", "PartyGroupMembership")

    contact_id_to_party_id = {}
    person_id_to_party_id = {}
    group_id_to_new_group_id = {}
    email_dedup = {}
    phone_dedup = {}
    address_dedup = {}

    # 1. Legacy Contact rows (org-like) -> Party + Organization. Django's MTI
    #    save creates both the parent and child rows atomically; creating the
    #    Party separately would cause a secondary UPDATE that blanks the
    #    parent's auto_now_add fields.
    for legacy_c in LegacyContact.objects.all():
        org = Organization.objects.create(
            display_name=legacy_c.name or f"Party {legacy_c.id}",
            legal_name=legacy_c.name,
        )
        contact_id_to_party_id[legacy_c.id] = org.pk

    # 2. Customer -> PartyRole(customer). `default_billing_cycle` is moved
    #    onto Party in a separate migration (#395 G3) — at this migration's
    #    schema state the field doesn't exist yet, so we can't set it here.
    #    See contacts/migrations/0008_backfill_party_billing_cycle for the
    #    population pass that runs after the column is added.
    for cust in LegacyCustomer.objects.all():
        party_id = contact_id_to_party_id.get(cust.pk)
        if not party_id:
            continue
        PartyRole.objects.create(
            party_id=party_id,
            role_type="customer",
            is_primary=True,
            valid_from=EPOCH,
        )

    # 3. Supplier -> PartyRole(supplier).
    for sup in LegacySupplier.objects.all():
        party_id = contact_id_to_party_id.get(sup.pk)
        if not party_id:
            continue
        PartyRole.objects.create(
            party_id=party_id,
            role_type="supplier",
            is_primary=True,
            valid_from=EPOCH,
        )

    # 4. Legacy Person rows -> Party + PartyContact. Promote Person.email /
    #    Person.phone into standalone + assignment rows.
    for p in LegacyPerson.objects.all():
        display = " ".join(x for x in [p.pre_name, p.name] if x) or f"Person {p.id}"
        contact = PartyContact.objects.create(
            display_name=display,
            prefix=p.prefix,
            given_name=p.pre_name,
            family_name=p.name,
        )
        person_id_to_party_id[p.id] = contact.pk
        party = contact  # alias for clarity in the blocks below

        if p.email:
            email_id = email_dedup.get(p.email)
            if email_id is None:
                email_id = PartyEmail.objects.create(email=p.email).id
                email_dedup[p.email] = email_id
            EmailAssignment.objects.create(
                party_id=party.id,
                email_id=email_id,
                purpose="primary",
                is_primary=True,
                valid_from=EPOCH,
            )

        if p.phone:
            phone_id = phone_dedup.get(p.phone)
            if phone_id is None:
                phone_id = PhoneNumber.objects.create(phone_e164=p.phone).id
                phone_dedup[p.phone] = phone_id
            PhoneAssignment.objects.create(
                party_id=party.id,
                phone_id=phone_id,
                purpose="primary",
                is_primary=True,
                valid_from=EPOCH,
            )

    # 5. ContactPersonAssociation -> OrganizationMembership.
    for assoc in LegacyContactPersonAssoc.objects.all():
        if not assoc.contact_id or not assoc.person_id:
            continue
        contact_party_id = person_id_to_party_id.get(assoc.person_id)
        org_party_id = contact_id_to_party_id.get(assoc.contact_id)
        if not contact_party_id or not org_party_id:
            continue
        try:
            title = assoc.person.role
        except Exception:  # noqa: BLE001 — historical model is defensive here
            title = None
        OrganizationMembership.objects.create(
            contact_id=contact_party_id,
            organization_id=org_party_id,
            title=title,
            is_primary=False,
            valid_from=EPOCH,
        )

    # 6. PostalAddressForContact -> Address (dedup) + AddressAssignment.
    for pa in LegacyPostalAddr.objects.all():
        key = _addr_key(pa)
        addr_id = address_dedup.get(key)
        if addr_id is None:
            addr_id = Address.objects.create(**_address_values(Address, pa)).id
            address_dedup[key] = addr_id
        party_id = contact_id_to_party_id.get(pa.person_id)
        if not party_id:
            continue
        AddressAssignment.objects.create(
            party_id=party_id,
            address_id=addr_id,
            purpose=_map_purpose(pa.purpose),
            is_primary=False,
            valid_from=EPOCH,
        )

    # 7. EmailAddressForContact -> PartyEmail (dedup) + EmailAssignment.
    for ea in LegacyEmailAddr.objects.all():
        if not ea.email:
            continue
        email_id = email_dedup.get(ea.email)
        if email_id is None:
            email_id = PartyEmail.objects.create(email=ea.email).id
            email_dedup[ea.email] = email_id
        party_id = contact_id_to_party_id.get(ea.person_id)
        if not party_id:
            continue
        EmailAssignment.objects.create(
            party_id=party_id,
            email_id=email_id,
            purpose=_map_purpose(ea.purpose),
            is_primary=False,
            valid_from=EPOCH,
        )

    # 8. PhoneAddressForContact -> PhoneNumber (dedup) + PhoneAssignment.
    for ph in LegacyPhoneAddr.objects.all():
        if not ph.phone:
            continue
        phone_id = phone_dedup.get(ph.phone)
        if phone_id is None:
            phone_id = PhoneNumber.objects.create(phone_e164=ph.phone).id
            phone_dedup[ph.phone] = phone_id
        party_id = contact_id_to_party_id.get(ph.person_id)
        if not party_id:
            continue
        PhoneAssignment.objects.create(
            party_id=party_id,
            phone_id=phone_id,
            purpose=_map_purpose(ph.purpose),
            is_primary=False,
            valid_from=EPOCH,
        )

    # 9. CustomerGroup -> PartyGroup(role_type_scope='customer').
    for cg in LegacyCustomerGroup.objects.all():
        pg = PartyGroup.objects.create(name=cg.name, role_type_scope="customer")
        group_id_to_new_group_id[cg.id] = pg.id

    # 10. Customer.is_member_of (M2M) -> PartyGroupMembership.
    for cust in LegacyCustomer.objects.all():
        party_id = contact_id_to_party_id.get(cust.pk)
        if not party_id:
            continue
        for cg in cust.is_member_of.all():
            pg_id = group_id_to_new_group_id.get(cg.id)
            if not pg_id:
                continue
            PartyGroupMembership.objects.create(party_id=party_id, party_group_id=pg_id)

    # Invariants (AssertionError rolls back the whole migration).
    legacy_contact_count = LegacyContact.objects.count()
    legacy_person_count = LegacyPerson.objects.count()
    assert Party.objects.count() == legacy_contact_count + legacy_person_count, (
        f"Party count: got {Party.objects.count()}, expected {legacy_contact_count + legacy_person_count}"
    )
    assert Organization.objects.count() == legacy_contact_count, (
        f"Organization count: got {Organization.objects.count()}, expected {legacy_contact_count}"
    )
    expected_customer_roles = LegacyCustomer.objects.count()
    assert PartyRole.objects.filter(role_type="customer").count() == expected_customer_roles, (
        "customer-role count mismatch"
    )
    expected_supplier_roles = LegacySupplier.objects.count()
    assert PartyRole.objects.filter(role_type="supplier").count() == expected_supplier_roles, (
        "supplier-role count mismatch"
    )


def reverse(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    """Truncate the new tables. Legacy tables are never touched."""
    for model_name in (
        "PartyGroupMembership",
        "PartyGroup",
        "EmailAssignment",
        "PartyEmail",
        "PhoneAssignment",
        "PhoneNumber",
        "AddressAssignment",
        "Address",
        "OrganizationRelationship",
        "OrganizationMembership",
        "PartyRole",
        "PartyIdentification",
        "PartyContact",
        "Organization",
        "Party",
    ):
        apps.get_model("contacts", model_name).objects.all().delete()


def build_legacy_contact_to_party_mapping(apps: Apps) -> dict[int, int]:
    """Reconstruct `legacy_contact_id -> new_party_id` without shadow columns.

    The backfill (PR #393) creates one Organization row per legacy Contact row,
    iterating both in primary-key order. This helper re-derives that mapping
    for follow-up FK-rewire migrations (PR #394) by zipping the two lists
    back together in the same order.

    Assumes the Organization table was empty before PR #393 ran — true for
    fresh migrations and for any deployment that applied PRs #392 and #393
    as a pair, which is the only supported path.
    """
    LegacyContact = apps.get_model("contacts", "Contact")
    Organization = apps.get_model("contacts", "Organization")

    mapping = {}
    legacy_ids = list(LegacyContact.objects.order_by("pk").values_list("pk", flat=True))
    party_ids = list(Organization.objects.order_by("pk").values_list("pk", flat=True))
    if len(legacy_ids) != len(party_ids):
        raise RuntimeError(
            f"Legacy Contact / Organization count mismatch: "
            f"{len(legacy_ids)} vs {len(party_ids)}. "
            f"Run `manage.py contacts_backfill_reconcile` to diagnose."
        )
    for legacy_id, party_id in zip(legacy_ids, party_ids):
        mapping[legacy_id] = party_id
    return mapping


def build_legacy_customer_group_to_party_group_mapping(apps: Apps) -> dict[int, int]:
    """Reconstruct `legacy_customer_group_id -> new_party_group_id`.

    Same approach as `build_legacy_contact_to_party_mapping`: the backfill
    (PR #393) creates one PartyGroup per legacy CustomerGroup in pk order,
    so zipping the two lists back together reproduces the mapping.
    """
    LegacyCustomerGroup = apps.get_model("contacts", "CustomerGroup")
    PartyGroup = apps.get_model("contacts", "PartyGroup")

    legacy_ids = list(LegacyCustomerGroup.objects.order_by("pk").values_list("pk", flat=True))
    new_ids = list(PartyGroup.objects.filter(role_type_scope="customer").order_by("pk").values_list("pk", flat=True))
    if len(legacy_ids) != len(new_ids):
        raise RuntimeError(
            f"Legacy CustomerGroup / PartyGroup count mismatch: "
            f"{len(legacy_ids)} vs {len(new_ids)}. "
            f"Run `manage.py contacts_backfill_reconcile` to diagnose."
        )
    return dict(zip(legacy_ids, new_ids))


def row_count_report(apps: Apps) -> list[tuple[str, int, int]]:
    """Compute a {label: (legacy_count, new_count, delta)} report.

    Shared between the `contacts_backfill_dryrun` and `contacts_backfill_reconcile`
    management commands. Computing `new_count` on the pre-migration state gives
    dryrun its expected-vs-zero view; computing it after the migration gives
    reconcile its expected-vs-actual view.
    """
    LegacyContact = apps.get_model("contacts", "Contact")
    LegacyCustomer = apps.get_model("contacts", "Customer")
    LegacySupplier = apps.get_model("contacts", "Supplier")
    LegacyPerson = apps.get_model("contacts", "Person")
    LegacyContactPersonAssoc = apps.get_model("contacts", "ContactPersonAssociation")
    LegacyPostalAddr = apps.get_model("contacts", "PostalAddressForContact")
    LegacyEmailAddr = apps.get_model("contacts", "EmailAddressForContact")
    LegacyPhoneAddr = apps.get_model("contacts", "PhoneAddressForContact")
    LegacyCustomerGroup = apps.get_model("contacts", "CustomerGroup")

    Party = apps.get_model("contacts", "Party")
    Organization = apps.get_model("contacts", "Organization")
    PartyContact = apps.get_model("contacts", "PartyContact")
    PartyRole = apps.get_model("contacts", "PartyRole")
    OrganizationMembership = apps.get_model("contacts", "OrganizationMembership")
    PartyGroup = apps.get_model("contacts", "PartyGroup")

    contact_n = LegacyContact.objects.count()
    person_n = LegacyPerson.objects.count()
    customer_n = LegacyCustomer.objects.count()
    supplier_n = LegacySupplier.objects.count()

    return [
        # label, expected_new_count, actual_new_count
        ("Party", contact_n + person_n, Party.objects.count()),
        ("Organization", contact_n, Organization.objects.count()),
        ("PartyContact", person_n, PartyContact.objects.count()),
        ("PartyRole(customer)", customer_n, PartyRole.objects.filter(role_type="customer").count()),
        ("PartyRole(supplier)", supplier_n, PartyRole.objects.filter(role_type="supplier").count()),
        ("OrganizationMembership", LegacyContactPersonAssoc.objects.count(), OrganizationMembership.objects.count()),
        (
            "AddressAssignment (from postal)",
            LegacyPostalAddr.objects.count(),
            apps.get_model("contacts", "AddressAssignment").objects.count(),
        ),
        (
            "EmailAssignment (from email-for-contact + person.email)",
            LegacyEmailAddr.objects.count() + LegacyPerson.objects.exclude(email="").count(),
            apps.get_model("contacts", "EmailAssignment").objects.count(),
        ),
        (
            "PhoneAssignment (from phone-for-contact + person.phone)",
            LegacyPhoneAddr.objects.count() + LegacyPerson.objects.exclude(phone="").count(),
            apps.get_model("contacts", "PhoneAssignment").objects.count(),
        ),
        ("PartyGroup", LegacyCustomerGroup.objects.count(), PartyGroup.objects.count()),
    ]
