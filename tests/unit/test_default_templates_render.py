# -*- coding: utf-8 -*-
"""The shipped default XSL templates render the XML of the PDF export service.

Every template under ``projectsettings/static/default_templates/{de,en}`` is run
through an XSLT 1.0 processor (libxslt, like the PDF service's Xalan/Saxon-free
FOP chain: no XSLT 2.0 features) on a document that has the structure the
service writes (XmlAggregator and its builders, fixtures in
``tests/fixtures/pdf_export_xml``). The result must be an XSL-FO tree with at
least one page sequence and must carry the key values of the input.
"""
from __future__ import annotations

import copy
from pathlib import Path

import pytest
from lxml import etree

REPO = Path(__file__).resolve().parents[2]
TEMPLATE_ROOT = REPO / "projectsettings" / "static" / "default_templates"
FIXTURES = REPO / "tests" / "fixtures" / "pdf_export_xml"
FO = "http://www.w3.org/1999/XSL/Format"

TEMPLATES = sorted(
    p for lang in ("de", "en") for p in (TEMPLATE_ROOT / lang).glob("*.xsl")
)

# Values of commercial_document_invoice.xml every commercial template shows.
COMMON_DOCUMENT_VALUES = [
    "KUN-42",            # party/@id
    "PRO-12",            # contract
    "EXT-REF-77",        # external_reference
    "ACME SA",           # party/display_name
    "Bahnhofstrasse 12",  # address_line_1 of the billing address
    "c/o Muster AG",     # address_line_2
    "Postfach 7",        # address_line_3
    "Eingang B",         # address_line_4
    "CH-8001 Zuerich",   # country-zip town
    "Muster AG, Technoparkstrasse 1, CH-8005 Zuerich",  # document_meta/addresser
    "www.muster.example",  # document_meta/page_footer_middle
    "Beat Muster",       # user_extension/user
    "+41447654321",      # user_extension/phone_address
    "b.muster@example.com",
    "31.01.2025",        # date_of_creation
    "Sehr geehrte Damen und Herren",  # text paragraph BS
    "Wir erlauben uns folgende Positionen zu verrechnen.",  # AS
    "Vielen Dank fuer Ihren Auftrag.",  # AT
    "Beratungsstunden",  # position description
    "10,00 h",           # quantity and unit
    "Lizenz",            # product/title
    "Produktbeschreibung der Lizenz",
    "1.200,00",          # last_calculated_price (subtotal)
    "1.297,20",          # price + tax (total)
    "97,20",             # tax
]

# template stem -> (document type, document number text, extra values)
COMMERCIAL = {
    "invoice": ("Invoice", "REC-17", ["15.02.2025"]),
    "quotation": ("Quotation", "REC-17", []),
    "purchaseorder": ("PurchaseOrder", "REC-17", []),
    "salesorder": ("Quotation", "AUF-17", []),
    "despatchadvice": ("DespatchAdvice", "LIF-17", []),
}

ACCOUNTING = {
    "balancesheet": (
        "accounting_balancesheet.xml",
        ["Muster AG", "Jahr 2025", "31.12.2025", "1000", "Kasse", "1,234.50", "Bankguthaben", "5,000.00",
         "Kreditoren", "2,500.00", "3,734.50", "6,234.50"],
    ),
    "profitlossstatement": (
        "accounting_profitlossstatement.xml",
        ["Muster AG", "Jahr 2025", "01.01.2025 – 31.12.2025", "3000", "Dienstleistungsertrag", "9,000.00",
         "Materialaufwand", "1,500.00", "7,500.00"],
    ),
}

REPORTS = {
    "project_report": (
        "project_report.xml",
        ["Q1 2025", "Website Relaunch", "Design Entwurf", "Skizzen der Startseite"],
    ),
    "work_report": (
        "work_report.xml",
        ["b.muster", "2025-01-01", "2025-01-31", "Website Relaunch", "January"],
    ),
}


def _load(path: Path):
    return etree.parse(str(path))


def _transform(template: Path, xml_doc) -> etree._XSLTResultTree:
    transform = etree.XSLT(_load(template))
    result = transform(xml_doc)
    errors = [e for e in transform.error_log if e.level_name in ("ERROR", "FATAL")]
    assert not errors, f"{template}: {errors}"
    return result


def _text_of(result) -> str:
    return " ".join("".join(result.getroot().itertext()).split())


def _assert_fo_document(result, template: Path) -> None:
    root = result.getroot()
    assert root is not None, f"{template}: empty result"
    assert root.tag == f"{{{FO}}}root", f"{template}: root is {root.tag}"
    assert root.findall(f"{{{FO}}}page-sequence"), f"{template}: no fo:page-sequence"
    # Text straight below a page sequence or the root is invalid XSL-FO (it is what
    # a left-over <xsl:apply-templates/> copies in).
    for parent in (root, *root.findall(f"{{{FO}}}page-sequence")):
        stray = (parent.text or "").strip() or any(
            (child.tail or "").strip() for child in parent
        )
        assert not stray, f"{template}: text directly below {parent.tag}"


def _commercial_xml(doc_type: str):
    doc = _load(FIXTURES / "commercial_document_invoice.xml")
    root = doc.getroot()
    node = root.find("commercial_document")
    node.set("type", doc_type)
    extra = node.find("extra")
    if doc_type != "Invoice":
        for child in list(extra):
            extra.remove(child)
        if doc_type == "Quotation":
            etree.SubElement(extra, "valid_until").text = "2025-02-28"
        elif doc_type == "DespatchAdvice":
            etree.SubElement(extra, "tracking_reference").text = "TRK-9"
        etree.SubElement(extra, "status").text = "S"
    return doc


def _template_id(path: Path) -> str:
    return f"{path.parent.name}/{path.stem}"


def test_every_default_template_has_a_test_input():
    covered = set(COMMERCIAL) | set(ACCOUNTING) | set(REPORTS)
    assert {p.stem for p in TEMPLATES} <= covered
    assert len(TEMPLATES) == 16


@pytest.mark.parametrize("template", TEMPLATES, ids=_template_id)
def test_template_is_written_for_the_v2_xml(template):
    text = template.read_text(encoding="utf-8")
    assert "django-objects" not in text
    assert "MIGRATION_TODO" not in text
    assert "filebrowser_directory" not in text
    assert "<xsl:apply-templates/>" not in text


@pytest.mark.parametrize(
    "template", [t for t in TEMPLATES if t.stem in COMMERCIAL], ids=_template_id
)
def test_commercial_document_template_renders_the_document(template):
    doc_type, number, extra_values = COMMERCIAL[template.stem]
    result = _transform(template, _commercial_xml(doc_type))
    _assert_fo_document(result, template)
    text = _text_of(result)
    for expected in [*COMMON_DOCUMENT_VALUES, number, *extra_values]:
        assert expected in text, f"{template}: {expected!r} missing"
    # the billing address wins over the shipping address
    assert "Lagerweg 3" not in text
    # logo from document_meta
    srcs = [g.get("src") for g in result.getroot().iter(f"{{{FO}}}external-graphic")]
    assert "logo" in srcs
    # positions sorted by position_number
    assert text.index("Beratungsstunden") < text.index("Zweite Position")


@pytest.mark.parametrize(
    "template", [t for t in TEMPLATES if t.stem in COMMERCIAL], ids=_template_id
)
def test_commercial_document_template_renders_a_person_without_billing_address(template):
    doc_type = COMMERCIAL[template.stem][0]
    doc = _commercial_xml(doc_type)
    party = doc.getroot().find("commercial_document/party")
    party.set("type", "contact")
    org = party.find("organization")
    contact = etree.Element("contact")
    etree.SubElement(contact, "prefix").text = "Frau"
    etree.SubElement(contact, "given_name").text = "Erika"
    etree.SubElement(contact, "family_name").text = "Beispiel"
    party.replace(org, contact)
    party.find("display_name").text = "Erika Beispiel"
    for addr in party.findall("postal_address"):
        if addr.get("purpose") == "billing":
            party.remove(addr)
    # only the primary address is left over: it has to be used
    party.find("postal_address").set("is_primary", "true")
    result = _transform(template, doc)
    _assert_fo_document(result, template)
    text = _text_of(result)
    assert "Erika Beispiel" in text
    assert "Lagerweg 3" in text
    assert "CH-8002 Lagerstadt" in text


@pytest.mark.parametrize(
    "template", [t for t in TEMPLATES if t.stem in COMMERCIAL], ids=_template_id
)
def test_commercial_document_template_renders_a_minimal_document(template):
    doc_type = COMMERCIAL[template.stem][0]
    root = etree.Element("koalixcrm-export")
    node = etree.SubElement(root, "commercial_document", type=doc_type, id="1")
    etree.SubElement(node, "description").text = "Nur Beschreibung"
    result = _transform(template, etree.ElementTree(copy.deepcopy(root)))
    _assert_fo_document(result, template)
    assert "Nur Beschreibung" in _text_of(result)


@pytest.mark.parametrize(
    "template", [t for t in TEMPLATES if t.stem in ACCOUNTING], ids=_template_id
)
def test_accounting_template_renders_the_report(template):
    fixture, expected_values = ACCOUNTING[template.stem]
    result = _transform(template, _load(FIXTURES / fixture))
    _assert_fo_document(result, template)
    # FOP refuses a table body that holds rows and cells side by side.
    assert all(row.tag == f"{{{FO}}}table-row" for body in result.getroot().iter(f"{{{FO}}}table-body") for row in body)
    text = _text_of(result)
    if template.parent.name == "de":
        text = text.replace("’", ",")
    for expected in expected_values:
        assert expected in text, f"{template}: {expected!r} missing"


@pytest.mark.parametrize(
    "template", [t for t in TEMPLATES if t.stem in REPORTS], ids=_template_id
)
def test_report_template_renders_the_report(template):
    fixture, expected_values = REPORTS[template.stem]
    result = _transform(template, _load(FIXTURES / fixture))
    _assert_fo_document(result, template)
    text = _text_of(result)
    for expected in expected_values:
        assert expected in text, f"{template}: {expected!r} missing"


@pytest.mark.parametrize("app", ["core", "accounting"])
def test_templates_of_the_app_static_directory_equal_the_installed_ones(app):
    """`collectstatic` copies the static files of the apps over projectsettings/static
    (STATIC_ROOT, where the install command reads from): the copies must not drift."""
    app_root = REPO / "koalixcrm" / app / "static" / "default_templates"
    copies = sorted(app_root.glob("*/*.xsl"))
    assert copies
    for copy_path in copies:
        installed = TEMPLATE_ROOT / copy_path.relative_to(app_root)
        assert installed.read_bytes() == copy_path.read_bytes(), copy_path
