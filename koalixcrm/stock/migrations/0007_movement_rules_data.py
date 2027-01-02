# -*- coding: utf-8 -*-
"""Brings existing stock rows to the movement rules: a quantity greater than
zero whose direction is given by the locations, its unit and base quantity,
reversals that mirror the reversed movement, on-hand and balance rows in the
base unit and one on-hand row per stock key. Stops, and changes nothing, when
a serial unit is recorded in several places."""
from django.db import migrations
from django.db.models import Count, Sum

_OWNERSHIP_STEPS = ("rental_out", "rental_return")
_MIRRORED = ("variant_id", "batch_id", "serial_unit_id", "handling_unit_id", "owner_type", "owner_party_id",
             "qty_base")
_KEY = ("workspace_id", "variant_id", "location_id", "batch_id", "serial_unit_id", "owner_type",
        "owner_party_id")


def _check_serial_units(OnHandRecord):
    rows = OnHandRecord._base_manager.filter(serial_unit__isnull=False)
    rows.filter(qty_on_hand=0).delete()
    several = set(rows.values("serial_unit_id").annotate(count=Count("pk")).filter(count__gt=1)
                  .values_list("serial_unit_id", flat=True))
    several |= set(rows.exclude(qty_on_hand=1).values_list("serial_unit_id", flat=True))
    if not several:
        return
    listed = "".join(
        f"\n  workspace {workspace_id}, serial unit {serial_id} ({global_uid!r}): on-hand record {pk}, "
        f"location {location_id}, quantity {quantity}"
        for pk, workspace_id, serial_id, global_uid, location_id, quantity in rows
        .filter(serial_unit_id__in=several).order_by("serial_unit_id", "pk").values_list(
            "pk", "workspace_id", "serial_unit_id", "serial_unit__global_uid", "location_id", "qty_on_hand"))
    raise RuntimeError(
        "A serial unit is in one place, once. Correct these on-hand records, then migrate again:" + listed)


def _normalize_movements(StockMovement):
    rows = StockMovement._base_manager.filter(qty__isnull=False).values(
        "pk", "qty", "uom_id", "business_step", "source_location_id", "destination_location_id",
        "product__base_uom_id")
    for row in rows.order_by("pk").iterator():
        qty = row["qty"]
        if qty == 0:
            StockMovement._base_manager.filter(pk=row["pk"]).update(qty=None, qty_base=None)
            continue
        source, destination = row["source_location_id"], row["destination_location_id"]
        if row["business_step"] == "adjustment":
            # The sign gave the direction; one location was booked.
            location = destination if destination is not None else source
            source, destination = (None, location) if qty > 0 else (location, None)
        elif qty < 0:
            source, destination = destination, source
        StockMovement._base_manager.filter(pk=row["pk"]).update(
            qty=abs(qty), qty_base=abs(qty), uom_id=row["uom_id"] or row["product__base_uom_id"],
            source_location_id=source, destination_location_id=destination)


def _is_mirror(movement, original):
    if any(movement[name] != original[name] for name in _MIRRORED):
        return False
    for row in (movement, original):
        # Their effect does not follow from the locations alone.
        if row["business_step"] in _OWNERSHIP_STEPS or (
                row["business_step"] == "accepting"
                and row["source_location_id"] == row["destination_location_id"]):
            return False
    return movement["qty_base"] is None or (
        movement["source_location_id"] == original["destination_location_id"]
        and movement["destination_location_id"] == original["source_location_id"])


def _keep_mirroring_reversals(StockMovement):
    """A reversal now has the negated effect of the reversed movement. A row
    that was booked otherwise keeps its own effect and loses the reference."""
    columns = ("pk", "workspace_id", "compensates_id", "business_step", "source_location_id",
               "destination_location_id") + _MIRRORED
    reversed_already = set()
    rows = StockMovement._base_manager.filter(compensates__isnull=False).order_by("pk").values(*columns)
    for movement in list(rows):
        original = StockMovement._base_manager.values(*columns).get(pk=movement["compensates_id"])
        if movement["compensates_id"] not in reversed_already and _is_mirror(movement, original):
            reversed_already.add(movement["compensates_id"])
            continue
        StockMovement._base_manager.filter(pk=movement["pk"]).update(compensates=None)
        print(f"\n  Reversal reference removed (not the mirror of the movement, or the second one): "
              f"workspace {movement['workspace_id']}, movement {movement['pk']}, "
              f"referred to movement {movement['compensates_id']}")


def _use_base_unit(model):
    rows = model._base_manager.values_list("pk", "workspace_id", "uom_id", "variant__product__base_uom_id")
    for pk, workspace_id, unit_id, base_unit_id in list(rows):
        if unit_id != base_unit_id:
            model._base_manager.filter(pk=pk).update(uom_id=base_unit_id)
            print(f"\n  Unit set to the base unit of the product, quantity unchanged: workspace {workspace_id}, "
                  f"{model._meta.model_name} {pk}")


def _merge_on_hand(OnHandRecord):
    duplicates = (OnHandRecord._base_manager.values(*_KEY).order_by()
                  .annotate(count=Count("pk"), total=Sum("qty_on_hand")).filter(count__gt=1))
    for group in list(duplicates):
        rows = list(OnHandRecord._base_manager.filter(**{name: group[name] for name in _KEY}).order_by("pk"))
        kept = rows[0]
        handling_unit_id = next((row.handling_unit_id for row in rows if row.handling_unit_id), None)
        OnHandRecord._base_manager.filter(pk=kept.pk).update(
            qty_on_hand=group["total"], handling_unit_id=handling_unit_id)
        OnHandRecord._base_manager.filter(pk__in=[row.pk for row in rows[1:]]).delete()
        print(f"\n  On-hand records of one stock key merged: workspace {kept.workspace_id}, kept {kept.pk}, "
              f"removed {', '.join(str(row.pk) for row in rows[1:])}")


def apply_movement_rules(apps, schema_editor):
    StockMovement = apps.get_model("stock", "StockMovement")
    OnHandRecord = apps.get_model("stock", "OnHandRecord")
    _check_serial_units(OnHandRecord)
    _normalize_movements(StockMovement)
    _keep_mirroring_reversals(StockMovement)
    _use_base_unit(OnHandRecord)
    _use_base_unit(apps.get_model("stock", "StockBalance"))
    _merge_on_hand(OnHandRecord)


class Migration(migrations.Migration):

    dependencies = [
        ("stock", "0006_movement_rules"),
    ]

    operations = [
        migrations.RunPython(apply_movement_rules, migrations.RunPython.noop),
    ]
