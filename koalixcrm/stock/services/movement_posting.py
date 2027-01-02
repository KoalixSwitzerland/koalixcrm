# -*- coding: utf-8 -*-
"""ADR-0011: the *only* authorized write path for `StockMovement` +
synchronous `OnHandRecord`/`StockBalance` projection updates. Every
quantity movement (`qty is not None`) is posted, in one DB transaction,
alongside its physical/aggregate effects — except `business_step =
inventorying` (Amendment 2026-05-04, OQ-0017), which is a verification-only
event that never mutates a balance; a discrepancy is posted as a *second*,
separate `adjustment` StockMovement (`post_inventory_count`).

The booking rules:

- A quantity is greater than zero; `source_location` loses it,
  `destination_location` gains it. The business step decides only about
  ownership (`rental_out`, `rental_return`) and quarantine (`accepting`).
- Quantities are kept in the base unit of the product (`qty_base`), converted
  once when the movement is posted.
- A movement with `compensates` reverses another one: it mirrors its fields
  and its effect is the negated effect of the original.
- `movement_effects` is the one place that says what a movement does, for the
  posting and for the rebuild from the log.
- The first database access of a posting locks the variant row, so postings of
  one variant run one after the other (all postings on SQLite). A process that
  posts for several variants locks all of them first (`lock_variants`).

ADR-0013 owner segregation: `OnHandRecord` always reflects physical
presence regardless of ownership, but `StockBalance` (the ATP-relevant
aggregate) is only mutated for `owner_type = OWN` rows — rental
(`RENTAL`) and foreign-owned (`CUSTOMER_CONSIGNMENT`/`CUSTOMER_OWNED`)
stock must not inflate the tenant's own ATP (ADR-0013 "geht nicht in ATP
ein").

Deferred to a later stage (see Stage 5 report): all four non-on-hand ATP
segments — `qty_booked`, `qty_reserved_for_document`, `qty_ordered` and
`qty_in_transit` — are currently unimplemented placeholders that no code
path mutates. `qty_ordered`/`qty_in_transit` need purchase-order/shipping
documents (dedicated ADR pending); `qty_booked`/`qty_reserved_for_document`
await a decision on whether reservation transitions mutate the balance
directly or emit log events (`StockReservation` rows themselves are fully
maintained by `services/reservation_lifecycle.py`).

Justification: transactional integrity — the sole authorized StockMovement write path; every posting updates OnHandRecord/StockBalance synchronously in one DB transaction (ADR-0011); still needed with the microservice fleet deleted. (Tier-2 GRANTED by architect.)
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.translation import gettext as _

from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.services.price_rules import lock_variants
from koalixcrm.products.services.uom_conversion import NoConversionFound, to_base_quantity
from koalixcrm.shared.workspace_guard import FOREIGN_REFERENCE_MESSAGE, foreign_references
from koalixcrm.stock.models.choices import BusinessStep, OwnerType

if TYPE_CHECKING:
    from django.contrib.auth.models import User
    from django.db.models import Model

    from koalixcrm.core.models.workspace import Workspace
    from koalixcrm.stock.models.batch import Batch
    from koalixcrm.stock.models.handling_unit import HandlingUnit
    from koalixcrm.stock.models.location import Location
    from koalixcrm.stock.models.movement_reason_code import MovementReasonCode
    from koalixcrm.stock.models.serial_unit import SerialUnit
    from koalixcrm.stock.models.stock_movement import StockMovement

_ZERO = Decimal("0")
#: The first value that no quantity column holds.
_TOO_LARGE = Decimal("1e14")


@dataclass(frozen=True)
class StockEffect:
    """What a movement does to one stock key: `qty` on hand (and, for own
    stock, in the balance) and `quarantine` in the balance."""

    location_id: int
    owner_type: str
    owner_party_id: int | None
    qty: Decimal
    quarantine: Decimal = _ZERO

    @property
    def counts_toward_balance(self) -> bool:
        return self.owner_type == OwnerType.OWN

    def negated(self) -> "StockEffect":
        return replace(self, qty=-self.qty, quarantine=-self.quarantine)


def movement_effects(movement: "StockMovement") -> list[StockEffect]:
    """The effects of ``movement``, for posting it and for rebuilding the stock
    from the log. Writes nothing."""
    if movement.compensates_id is not None:
        # Not derived from the fields of the reversal: they say nothing about a
        # change of ownership or a released quarantine.
        return [effect.negated() for effect in movement_effects(movement.compensates)]
    if movement.qty_base is None or movement.business_step == BusinessStep.INVENTORYING:
        return []

    qty = movement.qty_base
    source_id, destination_id = movement.source_location_id, movement.destination_location_id
    at_source = at_destination = (movement.owner_type, movement.owner_party_id)
    if movement.business_step == BusinessStep.RENTAL_OUT:
        at_source = (OwnerType.OWN, None)
    elif movement.business_step == BusinessStep.RENTAL_RETURN:
        at_source = (OwnerType.RENTAL, movement.owner_party_id)
        at_destination = (OwnerType.OWN, None)

    effects = []
    if source_id is not None:
        effects.append(StockEffect(source_id, *at_source, qty=-qty))
    if destination_id is not None:
        effects.append(StockEffect(destination_id, *at_destination, qty=qty))
    if (movement.business_step == BusinessStep.ACCEPTING and source_id == destination_id
            and movement.owner_type == OwnerType.OWN):
        effects.append(StockEffect(source_id, *at_source, qty=_ZERO, quarantine=-qty))
    return effects


def _refuse(field: str, message: str) -> None:
    raise ValidationError({field: [message]})


def _apply_on_hand(movement: "StockMovement", effect: StockEffect, blamed: str) -> None:
    from koalixcrm.stock.models.on_hand_record import OnHandRecord

    key = {
        "workspace": movement.workspace, "variant": movement.variant, "location_id": effect.location_id,
        "batch": movement.batch, "serial_unit": movement.serial_unit, "owner_type": effect.owner_type,
        "owner_party_id": effect.owner_party_id,
    }
    if effect.qty < _ZERO:
        record = OnHandRecord._base_manager.filter(**key).first()
    else:
        if movement.serial_unit_id is not None and OnHandRecord._base_manager.filter(
                serial_unit_id=movement.serial_unit_id).exists():
            _refuse("serial_unit", _("This serial unit is in stock already."))
        record = OnHandRecord._base_manager.filter(**key).first() or OnHandRecord(
            **key, qty_on_hand=_ZERO, uom=movement.variant.product.base_uom)
    new_qty = (record.qty_on_hand if record is not None else _ZERO) + effect.qty
    if new_qty < _ZERO:
        _refuse(blamed, _("Movement would drive OnHandRecord qty_on_hand negative at location %(loc)s.")
                % {"loc": effect.location_id})
    if movement.serial_unit_id is not None and new_qty == _ZERO:
        record.delete()
        return
    record.qty_on_hand = new_qty
    record.full_clean()
    record.save()


def _apply_balance(movement: "StockMovement", effect: StockEffect, blamed: str) -> None:
    if not effect.counts_toward_balance:
        return
    from koalixcrm.stock.models.stock_balance import StockBalance

    balance, _created = StockBalance._base_manager.get_or_create(
        workspace=movement.workspace,
        variant=movement.variant,
        location_id=effect.location_id,
        defaults={"uom": movement.variant.product.base_uom},
    )
    balance.qty_on_hand += effect.qty
    balance.qty_quarantine += effect.quarantine
    for name in ("qty_on_hand", "qty_quarantine"):
        if getattr(balance, name) < _ZERO:
            _refuse(blamed, _("Movement would drive StockBalance %(name)s negative at location %(loc)s.")
                    % {"name": name, "loc": effect.location_id})
    balance.full_clean()
    balance.save()


def _apply(movement: "StockMovement") -> None:
    blamed = "compensates" if movement.compensates_id is not None else "qty"
    # Disposals before additions.
    for effect in sorted(movement_effects(movement), key=lambda item: item.qty > _ZERO):
        if effect.qty:
            _apply_on_hand(movement, effect, blamed)
        _apply_balance(movement, effect, blamed)


def _mirrored(original: "StockMovement", given: dict[str, Any]) -> dict[str, Any]:
    """The fields of the reversal of ``original``. The caller may leave them
    out; another value is refused on its field."""
    from koalixcrm.stock.models.stock_movement import StockMovement

    if StockMovement._base_manager.filter(compensates=original).exists():
        _refuse("compensates", _("This movement is reversed already."))
    mirrored = {name: getattr(original, name) for name in (
        "event_type", "variant", "product", "batch", "serial_unit", "handling_unit", "owner_type",
        "owner_party", "qty", "uom", "unit_cost", "cost_currency")}
    mirrored.update(
        business_step=BusinessStep.ADJUSTMENT, source_location=original.destination_location,
        destination_location=original.source_location, disposition=None)
    errors = {
        name: [_("A reversal takes this over from the reversed movement; leave it out.")]
        for name, value in given.items()
        if name in mirrored and value not in (None, "") and value != mirrored[name]
    }
    if errors:
        raise ValidationError(errors)
    for name in ("aggregation_group", "parent_serial_unit", "parent_batch"):
        mirrored[name] = given.get(name) or getattr(original, name)
    return {**given, **mirrored, "qty_base": original.qty_base}


def _check_document(values: dict[str, Any], workspace: "Workspace") -> None:
    """A document reference has both fields or none, and names a record of the workspace."""
    from koalixcrm.stock.models.stock_movement import StockMovement

    document_type, document_id = values["document_type"], values["document_id"]
    if (document_type is None) != (document_id is None):
        _refuse("document_id" if document_id is None else "document_type",
                _("A document reference needs the document type and the document id."))
    reference = {"document_type": document_type, "document_id": document_id}
    if foreign_references(StockMovement, reference, workspace):
        _refuse("document_id", FOREIGN_REFERENCE_MESSAGE)


def _check_costs(values: dict[str, Any]) -> None:
    unit_cost, currency = values["unit_cost"], values["cost_currency"]
    if unit_cost is not None and unit_cost < _ZERO:
        _refuse("unit_cost", _("A cost cannot be negative."))
    if (unit_cost is None) != (currency is None):
        _refuse("unit_cost" if unit_cost is None else "cost_currency",
                _("A cost needs both the amount and the currency."))


def _quantity_in_base_unit(variant: ProductVariant, qty: Decimal, uom) -> Decimal:
    try:
        qty_base = to_base_quantity(variant.product, qty, uom)
    except NoConversionFound:
        _refuse("uom", _("There is no conversion from %(unit)s into the base unit of this product.")
                % {"unit": uom})
    if qty_base >= _TOO_LARGE:
        _refuse("qty", _("The quantity is too large."))
    return qty_base


def _check_quantity(values: dict[str, Any]) -> None:
    """Completes the unit of a new movement and converts its quantity."""
    values["qty_base"] = None
    if values["qty"] is None:
        return
    qty = values["qty"] = Decimal(str(values["qty"]))
    if qty <= _ZERO:
        _refuse("qty", _("The quantity of a movement is greater than zero."))
    if values["source_location"] is None and values["destination_location"] is None:
        _refuse("source_location",
                _("A quantity movement requires source_location and/or destination_location."))
    values["uom"] = values["uom"] or values["variant"].product.base_uom
    values["qty_base"] = _quantity_in_base_unit(values["variant"], qty, values["uom"])
    if values["qty_base"] == _ZERO:
        _refuse("qty", _("The quantity is zero in the base unit of the product."))


def _complete(values: dict[str, Any], workspace: "Workspace") -> dict[str, Any]:
    """The fields of the row to write, checked. Called under the lock."""
    _check_document(values, workspace)
    original = values["compensates"]
    if original is not None:
        values = _mirrored(type(original)._base_manager.get(pk=original.pk), values)
    missing = [name for name in ("event_type", "business_step", "variant") if not values[name]]
    if missing:
        raise ValidationError({name: [_("This field is required.")] for name in missing})
    # Read again: unit, product and tracking mode as they are under the lock.
    values["variant"] = ProductVariant._base_manager.select_related("product__base_uom").get(
        pk=values["variant"].pk)
    if values["product"] is None:
        values["product"] = values["variant"].product
    elif values["product"].pk != values["variant"].product_id:
        _refuse("product", _("This is not the product of the variant."))
    values["owner_type"] = values["owner_type"] or OwnerType.OWN
    values["disposition"] = values["disposition"] or None
    _check_costs(values)
    if original is None:
        _check_quantity(values)
    if values["serial_unit"] is not None and values["qty_base"] not in (None, Decimal("1")):
        _refuse("qty", _("A movement of a serial unit moves exactly one base unit."))
    return values


def post_movement(
    *,
    workspace: "Workspace",
    occurred_at,
    event_type: str | None = None,
    business_step: str | None = None,
    variant: "ProductVariant | None" = None,
    product=None,
    source_location: "Location | None" = None,
    destination_location: "Location | None" = None,
    batch: "Batch | None" = None,
    serial_unit: "SerialUnit | None" = None,
    handling_unit: "HandlingUnit | None" = None,
    parent_serial_unit: "SerialUnit | None" = None,
    parent_batch: "Batch | None" = None,
    aggregation_group=None,
    qty: Decimal | None = None,
    uom=None,
    unit_cost: Decimal | None = None,
    cost_currency=None,
    reason_code: "MovementReasonCode | None" = None,
    document: "Model | None" = None,
    document_type=None,
    document_id: int | None = None,
    owner_type: str | None = None,
    owner_party=None,
    disposition: str | None = None,
    idempotency_key: uuid.UUID | None = None,
    compensates: "StockMovement | None" = None,
    created_by: "User | None" = None,
) -> "StockMovement":
    """Post one `StockMovement` and, in the same DB transaction, apply its
    `OnHandRecord`/`StockBalance` effects (ADR-0011). Idempotent on
    `idempotency_key`: a retried request with the same key returns the
    already-posted row instead of creating a duplicate. The generic
    document reference can be passed either as a model instance
    (`document=`) or as an already-resolved `(document_type, document_id)`
    pair (e.g. from an admin form).

    `event_type`, `business_step` and `variant` are required unless
    `compensates` names the movement to reverse, which supplies them. Raises
    `ValidationError` under the field that is at fault."""
    from django.contrib.contenttypes.models import ContentType

    from koalixcrm.stock.models.stock_movement import StockMovement

    idempotency_key = idempotency_key or uuid.uuid4()
    values = {
        "event_type": event_type, "business_step": business_step, "variant": variant, "product": product,
        "source_location": source_location, "destination_location": destination_location, "batch": batch,
        "serial_unit": serial_unit, "handling_unit": handling_unit, "parent_serial_unit": parent_serial_unit,
        "parent_batch": parent_batch, "aggregation_group": aggregation_group, "qty": qty, "uom": uom,
        "unit_cost": unit_cost, "cost_currency": cost_currency, "reason_code": reason_code,
        "document_type": document_type, "document_id": document_id, "owner_type": owner_type,
        "owner_party": owner_party, "disposition": disposition, "compensates": compensates,
    }
    # Needs no query, so it may come before the lock.
    instances = {name: value for name, value in values.items() if name not in ("document_type", "document_id")}
    foreign = foreign_references(StockMovement, instances, workspace)
    if foreign:
        raise ValidationError({name: FOREIGN_REFERENCE_MESSAGE for name in foreign})
    variant_ids = [getattr(variant, "pk", None), getattr(compensates, "variant_id", None)]
    posted = StockMovement._base_manager.filter(workspace=workspace, idempotency_key=idempotency_key)

    try:
        with transaction.atomic():
            lock_variants(variant_ids)
            existing = posted.first()
            if existing is not None:
                return existing
            if document is not None:
                values["document_type"] = ContentType.objects.get_for_model(document)
                values["document_id"] = document.pk
            movement = StockMovement(
                workspace=workspace, occurred_at=occurred_at, idempotency_key=idempotency_key,
                created_by=created_by, **_complete(values, workspace))
            movement.full_clean()
            movement.save()
            _apply(movement)
    except (IntegrityError, ValidationError):
        # The same key, sent for another variant at the same time.
        existing = posted.first()
        if existing is None:
            raise
        return existing
    return movement


def post_inventory_count(
    *,
    workspace: "Workspace",
    variant: "ProductVariant",
    location: "Location",
    counted_qty: Decimal,
    occurred_at,
    uom=None,
    owner_type: str = OwnerType.OWN,
    owner_party=None,
    batch: "Batch | None" = None,
    serial_unit: "SerialUnit | None" = None,
    created_by: "User | None" = None,
    reason_code_discrepancy: "MovementReasonCode | None" = None,
) -> tuple["StockMovement", "StockMovement | None"]:
    """UC-0008/UC-0009 ad-hoc cycle count. Always posts the `inventorying`
    verification event (no balance mutation, Amendment OQ-0017). If
    `counted_qty` differs from the current `OnHandRecord.qty_on_hand`, also
    posts a second, separate `adjustment` movement carrying the delta
    (the only record of the two that mutates OnHandRecord/StockBalance)."""
    from koalixcrm.stock.models.choices import EventType
    from koalixcrm.stock.models.on_hand_record import OnHandRecord

    key = {
        "variant": variant, "batch": batch, "serial_unit": serial_unit, "owner_type": owner_type,
        "owner_party": owner_party,
    }
    with transaction.atomic():
        lock_variants([variant.pk])
        # In the base unit, as the stock is kept.
        stocked = ProductVariant._base_manager.select_related("product__base_uom").get(pk=variant.pk)
        base_unit = stocked.product.base_uom
        if counted_qty < _ZERO:
            _refuse("counted_qty", _("A counted quantity cannot be negative."))
        counted = _quantity_in_base_unit(stocked, Decimal(str(counted_qty)), uom or base_unit)

        inventorying_movement = post_movement(
            workspace=workspace,
            event_type=EventType.OBJECT_EVENT,
            business_step=BusinessStep.INVENTORYING,
            occurred_at=occurred_at,
            destination_location=location,
            uom=uom or base_unit,
            created_by=created_by,
            **key,
        )

        current = OnHandRecord.objects.filter(workspace=workspace, location=location, **key).first()
        delta = counted - (current.qty_on_hand if current is not None else _ZERO)
        if delta == _ZERO:
            return inventorying_movement, None

        adjustment_movement = post_movement(
            workspace=workspace,
            event_type=EventType.OBJECT_EVENT,
            business_step=BusinessStep.ADJUSTMENT,
            occurred_at=occurred_at,
            # A shortage leaves the location, a surplus arrives at it.
            destination_location=location if delta > _ZERO else None,
            source_location=location if delta < _ZERO else None,
            qty=abs(delta),
            uom=base_unit,
            reason_code=reason_code_discrepancy,
            created_by=created_by,
            **key,
        )
    return inventorying_movement, adjustment_movement


def rebuild_from_log(*, workspace: "Workspace") -> dict:
    """REQ-0019 AC-3: recompute `OnHandRecord`/`StockBalance` totals purely
    from the immutable `StockMovement` log (`movement_effects`, as in the
    posting) and compare against the stored aggregates. Returns a report dict;
    never writes anything (read-only consistency check).

    `quarantine_changes` holds what the log took out of quarantine per balance
    key. It is not compared: nothing posts into quarantine yet."""
    from koalixcrm.stock.models.on_hand_record import OnHandRecord
    from koalixcrm.stock.models.stock_balance import StockBalance
    from koalixcrm.stock.models.stock_movement import StockMovement

    on_hand_totals: dict[tuple, Decimal] = {}
    balance_totals: dict[tuple, Decimal] = {}
    quarantine_changes: dict[tuple, Decimal] = {}

    movements = StockMovement.objects.filter(workspace=workspace).select_related("compensates")
    for movement in movements.order_by("recorded_at", "id"):
        for effect in movement_effects(movement):
            bkey = (movement.variant_id, effect.location_id)
            if effect.quarantine:
                quarantine_changes[bkey] = quarantine_changes.get(bkey, _ZERO) + effect.quarantine
            if not effect.qty:
                continue
            key = (movement.variant_id, effect.location_id, movement.batch_id,
                   movement.serial_unit_id, effect.owner_type, effect.owner_party_id)
            on_hand_totals[key] = on_hand_totals.get(key, _ZERO) + effect.qty
            if effect.counts_toward_balance:
                balance_totals[bkey] = balance_totals.get(bkey, _ZERO) + effect.qty

    on_hand_mismatches = []
    seen_keys = set()
    for record in OnHandRecord.objects.filter(workspace=workspace):
        key = (record.variant_id, record.location_id, record.batch_id,
               record.serial_unit_id, record.owner_type, record.owner_party_id)
        seen_keys.add(key)
        expected = on_hand_totals.get(key, Decimal("0"))
        if expected != record.qty_on_hand:
            on_hand_mismatches.append({
                "key": key, "stored": record.qty_on_hand, "expected": expected,
            })
    for key, expected in on_hand_totals.items():
        if key not in seen_keys and expected != Decimal("0"):
            on_hand_mismatches.append({"key": key, "stored": Decimal("0"), "expected": expected})

    balance_mismatches = []
    seen_bkeys = set()
    for balance in StockBalance.objects.filter(workspace=workspace):
        bkey = (balance.variant_id, balance.location_id)
        seen_bkeys.add(bkey)
        expected = balance_totals.get(bkey, Decimal("0"))
        if expected != balance.qty_on_hand:
            balance_mismatches.append({
                "key": bkey, "stored": balance.qty_on_hand, "expected": expected,
            })
    for bkey, expected in balance_totals.items():
        if bkey not in seen_bkeys and expected != Decimal("0"):
            balance_mismatches.append({"key": bkey, "stored": Decimal("0"), "expected": expected})

    return {
        "consistent": not on_hand_mismatches and not balance_mismatches,
        "on_hand_mismatches": on_hand_mismatches,
        "balance_mismatches": balance_mismatches,
        "quarantine_changes": {key: change for key, change in quarantine_changes.items() if change},
    }
