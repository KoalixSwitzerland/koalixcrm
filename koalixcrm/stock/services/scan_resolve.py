# -*- coding: utf-8 -*-
"""ADR-0016: `POST /api/v1/scan/resolve` resolution logic. Two-stage:
GS1 AI parsing first (`services/gs1_parser.py`), then free-text exact
match. GS1 always wins over free text; free text is only attempted when no
GS1 AI prefix was recognized at all.

Every identifier type, the GTIN included, is resolved inside the workspace of
the request (ADR-0016 §Workspace-Scoping).

Justification: framework — GS1/free-text resolution invoked synchronously inline by the scan-resolve GET endpoint within a single request/response cycle, using workspace-scoped ORM queries; still needed with the microservice fleet deleted."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ValidationError

from koalixcrm.products.services.gtin import normalize_gtin
from koalixcrm.stock.services import gs1_parser

if TYPE_CHECKING:
    from koalixcrm.core.models.workspace import Workspace


class ScanNotFound(Exception):
    pass


class ScanMultipleMatches(Exception):
    def __init__(self, candidates: list[dict]):
        super().__init__("Multiple candidates matched.")
        self.candidates = candidates


@dataclass(frozen=True)
class ScanMatch:
    kind: str
    id: Any
    matched_field: str
    instance: Any = field(repr=False, default=None)

    def as_dict(self) -> dict:
        return {"kind": self.kind, "id": self.id, "matched_field": self.matched_field}


def _resolve_gs1(code: str, *, workspace: "Workspace") -> ScanMatch | None:
    from koalixcrm.products.models.product_variant import ProductVariant
    from koalixcrm.stock.models.handling_unit import HandlingUnit
    from koalixcrm.stock.models.location import Location
    from koalixcrm.stock.models.serial_unit import SerialUnit

    parsed = gs1_parser.parse(code)
    if not parsed.matched:
        return None

    if parsed.is_sgtin:
        unit = SerialUnit.objects.filter(workspace=workspace, global_uid=parsed.serial).first()
        if unit is not None:
            return ScanMatch("serial_unit", unit.pk, "global_uid", unit)
        return None

    if parsed.giai:
        unit = SerialUnit.objects.filter(workspace=workspace, global_uid=parsed.giai).first()
        if unit is not None:
            return ScanMatch("serial_unit", unit.pk, "global_uid", unit)
        return None

    if parsed.sscc:
        handling_unit = HandlingUnit.objects.filter(workspace=workspace, sscc=parsed.sscc).first()
        if handling_unit is not None:
            return ScanMatch("handling_unit", handling_unit.pk, "sscc", handling_unit)
        return None

    if parsed.gln:
        location = Location.objects.filter(workspace=workspace, external_ref=parsed.gln).first()
        if location is not None:
            return ScanMatch("location", location.pk, "external_ref", location)
        return None

    if parsed.gtin:
        variant = ProductVariant.objects.filter(workspace=workspace, gtin=parsed.gtin).first()
        if variant is not None:
            return ScanMatch("product_variant", variant.pk, "gtin", variant)
        return None

    return None


def _resolve_free_text(code: str, *, workspace: "Workspace") -> list[ScanMatch]:
    """Every record of the four steps that carries ``code``."""
    from koalixcrm.products.models.product_variant import ProductVariant
    from koalixcrm.stock.models.location import Location
    from koalixcrm.stock.models.serial_unit import SerialUnit

    try:
        # A GTIN is stored with 14 digits, whatever spelling is scanned.
        gtin = normalize_gtin(code)
    except ValidationError:
        gtin = None
    steps = (
        ("location", Location, "external_ref", code),
        ("serial_unit", SerialUnit, "global_uid", code),
        ("product_variant", ProductVariant, "sku", code),
        ("product_variant", ProductVariant, "gtin", gtin),
    )
    matches: dict[tuple, ScanMatch] = {}
    for kind, model, name, value in steps:
        if not value:
            continue
        for row in model.objects.filter(workspace=workspace, **{name: value}).order_by("pk"):
            # A record hit twice counts once, under the field of the first step.
            matches.setdefault((kind, row.pk), ScanMatch(kind, row.pk, name, row))
    return list(matches.values())


def resolve(code: str, *, workspace: "Workspace") -> ScanMatch:
    gs1_match = _resolve_gs1(code, workspace=workspace)
    if gs1_match is not None:
        return gs1_match

    parsed = gs1_parser.parse(code)
    if parsed.matched:
        # A GS1 AI prefix was recognized but resolved to nothing: per
        # ADR-0016, stage 2 (free text) is not started in that case.
        raise ScanNotFound()

    free_text_matches = _resolve_free_text(code, workspace=workspace)
    if not free_text_matches:
        raise ScanNotFound()
    if len(free_text_matches) > 1:
        raise ScanMultipleMatches([match.as_dict() for match in free_text_matches])
    return free_text_matches[0]
