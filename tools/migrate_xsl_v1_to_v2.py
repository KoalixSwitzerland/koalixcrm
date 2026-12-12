#!/usr/bin/env python3
"""Mechanical rewrite of pre-v2.0.0 XSL templates to the v2.0 XML shape.

Covers the XPath-string rewrite rules of docs/migration-v1.14.0-to-v2.0.0.md
(section "XSLT template migration"): rules 1-4, 6, 8-13 and the paths of
rules 5 and 7. Only the name of a person addressee (pre_name / name of the
address, rule 5) stays a marker `_MIGRATION_TODO_...` for a manual rewrite.
Templates for accounting, project and work reports use other XML and are
not covered.

The files are rewritten in place; use --dry-run to see the diff first.

Usage:
    python tools/migrate_xsl_v1_to_v2.py FILE...
    python tools/migrate_xsl_v1_to_v2.py --all
"""
from __future__ import annotations

import argparse
import difflib
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# The v1 templates live outside the repo (the tree that held them also held
# customer data). Set KOALIXCRM_LEGACY_TEMPLATE_DIR to include them in --all;
# without it, only the in-repo default templates are rewritten.
_legacy = os.environ.get("KOALIXCRM_LEGACY_TEMPLATE_DIR")
DEFAULT_ROOTS = [
    *([Path(_legacy)] if _legacy else []),
    REPO / "projectsettings/static/default_templates/de",
    REPO / "projectsettings/static/default_templates/en",
]

# Each rule: (compiled regex, replacement (string or callable), name).
RULES: list[tuple[re.Pattern, object, str]] = []


def _add(pattern: str, repl: object, name: str, flags: int = 0) -> None:
    RULES.append((re.compile(pattern, flags), repl, name))


_DOC_MODELS = (
    r"(?:crm|contract_object_management)\."
    r"(salesdocument|invoice|quote|quotation|creditnote|paymentreminder|despatchadvice|purchaseorder)"
)

# Fields of one document kind live below commercial_document/extra (rule 3).
# `status` of every kind too. Everything else of the sales document is a
# direct child of commercial_document (rule 2).
_EXTRA_FIELDS = {
    "payable_until", "payment_bank_reference", "status", "iteration_number",
    "valid_until", "corrects_invoice", "issue_date", "reason",
    "tracking_reference", "delivery_date",
}
# Names that changed on the way: the v2 element carries the new name.
_DOC_FIELD_RENAMES = {"party_reference": "external_reference"}


def _document_field(m: re.Match) -> str:
    model, name = m.group(1), m.group(2)
    if model == "invoice" and name == "invoice":
        # shipped en/invoice.xsl: field name typo for the due date
        name = "payable_until"
    if model != "salesdocument" or name in _EXTRA_FIELDS:
        return f"commercial_document/extra/{name}"
    return f"commercial_document/{_DOC_FIELD_RENAMES.get(name, name)}"


# Address fields of the 1.14 postal address -> address_line_N of the PDF
# service XML. `number` is part of address_line_1 (street and number).
_ADDRESS_RENAMES = {
    "street": "address_line_1",
    "additional_address_line_1": "address_line_2",
    "additional_address_line_2": "address_line_3",
    "additional_address_line_3": "address_line_4",
    "number": "_MIGRATION_TODO_number_is_part_of_address_line_1",
}


def _postal_field(m: re.Match) -> str:
    name = _ADDRESS_RENAMES.get(m.group(1), m.group(1))
    return f"commercial_document/party/postal_address[@purpose='billing' or @is_primary='true'][1]/{name}"


# Rule 8: template chrome comes from document_meta.
_DOCUMENT_META = {
    ("templateset", "addresser"): "document_meta/addresser",
    ("documenttemplate", "pagefooterleft"): "document_meta/page_footer_left",
    ("documenttemplate", "pagefootermiddle"): "document_meta/page_footer_middle",
    ("documenttemplate", "bankingaccountref"): "document_meta/banking_account_reference",
}


def _template_chrome(m: re.Match) -> str:
    key = (m.group(1), m.group(2))
    return _DOCUMENT_META.get(key, f"_MIGRATION_TODO_{m.group(1)}_{m.group(2)}")


_ADDRESSEE_BLOCK = """\
<xsl:variable name="party_addresses" select="commercial_document/party/postal_address"/>
<xsl:variable name="billing" select="$party_addresses[@purpose='billing']"/>
<xsl:variable name="primary" select="$party_addresses[@is_primary='true']"/>
<xsl:variable name="addr"
              select="$billing[1] | $primary[not($billing)][1]
                      | $party_addresses[not($billing) and not($primary)][1]"/>
<xsl:choose>
    <xsl:when test="$addr">
        <xsl:if test="commercial_document/party/contact">
            <fo:block font-size="9pt"
                      font-family="BitstreamVeraSans"
                      text-align="left">
                <xsl:value-of select="commercial_document/party/contact/given_name"/><xsl:text> </xsl:text>
                <xsl:value-of select="commercial_document/party/contact/family_name"/>
            </fo:block>
        </xsl:if>
        <xsl:if test="$addr/address_line_1">
            <fo:block font-size="9pt"
                      font-family="BitstreamVeraSans"
                      text-align="left">
                <xsl:value-of select="$addr/address_line_1"/>
            </fo:block>
        </xsl:if>
        <xsl:if test="$addr/address_line_2">
            <fo:block font-size="9pt"
                      font-family="BitstreamVeraSans"
                      text-align="left">
                <xsl:value-of select="$addr/address_line_2"/>
            </fo:block>
        </xsl:if>
        <xsl:if test="$addr/address_line_3">
            <fo:block font-size="9pt"
                      font-family="BitstreamVeraSans"
                      text-align="left">
                <xsl:value-of select="$addr/address_line_3"/>
            </fo:block>
        </xsl:if>
        <xsl:if test="$addr/address_line_4">
            <fo:block font-size="9pt"
                      font-family="BitstreamVeraSans"
                      text-align="left">
                <xsl:value-of select="$addr/address_line_4"/>
            </fo:block>
        </xsl:if>
        <fo:block font-size="9pt"
                  font-family="BitstreamVeraSans"
                  text-align="left">
            <xsl:value-of select="$addr/country"/><xsl:text>-</xsl:text><xsl:value-of select="$addr/zip_code"/>
            <xsl:text> </xsl:text>
            <xsl:value-of select="$addr/town"/>
        </fo:block>
    </xsl:when>
</xsl:choose>"""


def _addressee(m: re.Match) -> str:
    indent = m.group(1)
    return "\n".join(
        (indent + line) if line else line for line in _ADDRESSEE_BLOCK.splitlines()
    )


def _logo(m: re.Match) -> str:
    indent = m.group(1)
    return (
        f'{indent}<xsl:if test="document_meta/logo_filename">\n'
        f'{indent}    {m.group(2)}\n'
        f'{indent}        <xsl:attribute name="src"><xsl:value-of select="document_meta/logo_filename"/></xsl:attribute>\n'
        f'{indent}    {m.group(3)}\n'
        f'{indent}</xsl:if>'
    )


# --- structural rules (run first, they need the 1.14 text as it is) ---------

# Rule 13: `X/None` tests -> absence / empty test.
_add(r"""test="([^"]*?)/None\"""", "test=\"not(\\1) or string(\\1)=''\"", "none-test")

# Rule 8: logo -> document_meta/logo_filename.
_add(
    r"""(?m)^([ \t]*)(<fo:external-graphic[^>]*>)\s*"""
    r"""<xsl:attribute name="src">\s*file:///<xsl:value-of select="filebrowser_directory"/>/"""
    r"""<xsl:value-of\s+select="[^"]*documenttemplate[^"]*'logo'[^"]*"/>\s*</xsl:attribute>\s*"""
    r"""(</fo:external-graphic>)""",
    _logo,
    "logo",
)

# Rule 5/6: addressee block (name of a person + address lines).
_add(
    r"""(?m)^([ \t]*)<xsl:choose>\s*<xsl:when\s+test="object\[@model='crm\.postaladdressforcontact'\]"""
    r"""/field\[@name='purpose'\]">.*?</xsl:when>\s*</xsl:choose>(?=\s*</fo:table-cell>)""",
    _addressee,
    "addressee-block",
    re.DOTALL,
)

# The built-in rule would copy the text of the whole document into the page.
_add(r"""[ \t]*<xsl:apply-templates/>[ \t]*\n(?=\s*</fo:page-sequence>)""", "", "apply-templates")

# --- path rules --------------------------------------------------------------

# Rule 1 - root template match.
_add(
    r"""(<xsl:template\s+match=")django-objects(")""",
    r"""\1koalixcrm-export\2""",
    "root-match",
)

# Rules 11/12 - lookups relative to a position (before the absolute rules).
_add(
    r"""\.\./object\[@model=['"]crm\.product['"]\s+and\s+@pk=\$[a-zA-Z_0-9]+\]/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    r"""product_type/\1""",
    "product-lookup",
)
_add(
    r"""\.\./object\[@model=['"]crm\.unit['"]\s+and\s+@pk=\$[a-zA-Z_0-9]+\]/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    r"""unit/\1""",
    "unit-lookup",
)
_add(
    r"""\.\./object\[@model=['"]crm\.currency['"]\]/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    r"""../../currency/\1""",
    "currency-relative",
)
# Variables that held the pk of the product / unit of a position.
_add(r"""select="field\[@name=['"]product['"]\]\"""", 'select="product_type/@id"', "product-pk-variable")
_add(r"""select="field\[@name=['"]unit['"]\]\"""", 'select="unit/@id"', "unit-pk-variable")

# Rules 2/3 - sales document and document-kind fields.
_add(
    r"""object\[@model=['"]""" + _DOC_MODELS + r"""['"]\]/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    _document_field,
    "document-field",
)
_add(
    r"""object\[@model=['"]""" + _DOC_MODELS + r"""['"]\]/@pk""",
    r"""commercial_document/@id""",
    "document-pk",
)
_add(
    r"""object\[@model=['"]""" + _DOC_MODELS + r"""['"]\]""",
    r"""commercial_document""",
    "document-element",
)

# Rule 4 - currency.
_add(
    r"""object\[@model=['"]crm\.currency['"]\]/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    r"""commercial_document/currency/\1""",
    "currency-field",
)
_add(
    r"""object\[@model=['"]crm\.currency['"]\]/@pk""",
    r"""commercial_document/currency/@id""",
    "currency-pk",
)
_add(
    r"""object\[@model=['"]crm\.currency['"]\]""",
    r"""commercial_document/currency""",
    "currency-element",
)

# Rule 5 - contact -> party.
_add(
    r"""object\[@model=['"]crm\.contact['"]\]/@pk""",
    r"""commercial_document/party/@id""",
    "contact-pk",
)
_add(
    r"""object\[@model=['"]crm\.contact['"]\]/field\[@name=['"]name['"]\]""",
    r"""commercial_document/party/display_name""",
    "contact-name",
)
_add(
    r"""object\[@model=['"]crm\.contact['"]\]""",
    r"""commercial_document/party""",
    "contact-element",
)

# Rule 6 - postal address. The name of the addressee needs the party-name
# snippet of the guide (rule 5): marked.
_add(
    r"""object\[@model=['"]crm\.postaladdress['"]\]/field\[@name=['"](pre_name|name)['"]\]""",
    r"""commercial_document/party/_MIGRATION_TODO_addressee_\1""",
    "postal-addressee-todo",
)
_add(
    r"""object\[@model=['"]crm\.postaladdress['"]\]/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    _postal_field,
    "postal-field",
)
_add(
    r"""object\[@model=['"]crm\.postaladdressforcontact['"]\]/field\[@name=['"]purpose['"]\]""",
    r"""commercial_document/party/postal_address/@purpose""",
    "postal-purpose",
)

# Rule 6/7 - phone and e-mail: translated to the party. The phone of the
# issuing user (rule 7) is `user_extension/phone_address[1]`: change it by
# hand where the template prints the issuer's phone.
_add(
    r"""object\[@model=['"]crm\.phoneaddress['"]\]/field\[@name=['"]phone['"]\]""",
    r"""commercial_document/party/phone_number[1]""",
    "phone",
)
_add(
    r"""object\[@model=['"]crm\.emailaddress['"]\]/field\[@name=['"]email['"]\]""",
    r"""commercial_document/party/email_address[1]""",
    "email",
)

# Rule 7 - user / user-extension.
_add(
    r"""object\[@model=['"]auth\.user['"]\]/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    r"""user_extension/user/\1""",
    "user-field",
)
_add(
    r"""object\[@model=['"]auth\.user['"]\]/@pk""",
    r"""user_extension/user/@id""",
    "user-pk",
)
_add(
    r"""object\[@model=['"]djangoUserExtension\.userextension['"]\]/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    r"""user_extension/\1""",
    "userextension-field",
)

# Rule 8 - template header and footer (document_meta).
_add(
    r"""object\[@model=['"]djangoUserExtension\.(documenttemplate|templateset)['"]\]"""
    r"""/field\[@name=['"]([a-z_0-9]+)['"]\]""",
    _template_chrome,
    "document-meta",
)

# Rule 9 - text paragraphs.
_add(
    r"""object\[@model=['"]crm\.textparagraphinsalesdocument['"]\]""",
    r"""commercial_document/text_paragraphs/text_paragraph""",
    "textparagraph-loop",
)
_add(r"""field\[@name=['"]purpose['"]\]""", r"""@purpose""", "textparagraph-purpose")
_add(r"""field\[@name=['"]text_paragraph['"]\]""", r""".""", "textparagraph-text")

# Rule 10 - positions.
_add(
    r"""object\[@model=['"]crm\.position['"]\]""",
    r"""commercial_document/items/position""",
    "position-element",
)
# Position sort key typo: select="field[@name=position_number]" (unquoted).
_add(
    r'<xsl:sort\s+select="field\[@name=position_number\]"',
    r'<xsl:sort select="position_number"',
    "position-sort-fix",
)
# Any remaining `field[@name='X']` is a field of the current position.
_add(
    r"""field\[@name=['"]([a-z_0-9]+)['"]\]""",
    r"""\1""",
    "bare-field",
)


def rewrite(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for pattern, repl, name in RULES:
        new_text, n = pattern.subn(repl, text)
        if n:
            counts[name] = counts.get(name, 0) + n
        text = new_text
    return text, counts


def process_file(path: Path, write: bool) -> dict[str, int]:
    original = path.read_text(encoding="utf-8")
    new, counts = rewrite(original)
    if not counts:
        return counts
    if write:
        path.write_text(new, encoding="utf-8")
    else:
        diff = difflib.unified_diff(
            original.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=str(path),
            tofile=str(path) + " (migrated)",
            n=1,
        )
        sys.stdout.writelines(diff)
    return counts


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="process every XSL under the known roots")
    ap.add_argument("--dry-run", action="store_true", help="print a diff instead of writing")
    ap.add_argument("files", nargs="*", type=Path)
    args = ap.parse_args(argv)

    files: list[Path] = list(args.files)
    if args.all:
        for root in DEFAULT_ROOTS:
            files.extend(sorted(root.glob("*.xsl")))
    if not files:
        ap.error("pass --all or one or more .xsl files")

    totals: dict[str, int] = {}
    for f in files:
        if not f.exists():
            print(f"skip (missing): {f}", file=sys.stderr)
            continue
        counts = process_file(f, write=not args.dry_run)
        label = f.relative_to(REPO) if f.is_absolute() and REPO in f.parents else f
        summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "no changes"
        print(f"{label}: {summary}")
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v

    print("\nTOTALS:")
    for k, v in sorted(totals.items()):
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
