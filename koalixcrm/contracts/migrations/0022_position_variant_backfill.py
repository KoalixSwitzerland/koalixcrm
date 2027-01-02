# -*- coding: utf-8 -*-
"""Every position with a product gets the variant of that product, the one with
the smallest id. Written by ``QuerySet.update``: booked documents get it too,
and no amount is calculated anew."""
from __future__ import annotations

from django.db import migrations
from django.db.models import Min


def set_variants(apps, schema_editor):
    Position = apps.get_model("contract_object_management", "Position")
    ProductVariant = apps.get_model("products", "ProductVariant")
    open_rows = Position._base_manager.filter(product_type__isnull=False, variant__isnull=True)
    first = (ProductVariant._base_manager.filter(product_id__in=open_rows.values("product_type_id"))
             .values("product_id").annotate(variant_id=Min("pk")).order_by("product_id"))
    for row in list(first):
        open_rows.filter(product_type_id=row["product_id"]).update(variant_id=row["variant_id"])


class Migration(migrations.Migration):

    dependencies = [
        ("contract_object_management", "0021_position_variant"),
        # Every product has a variant after this one.
        ("products", "0018_variant_identifiers"),
    ]

    operations = [
        migrations.RunPython(set_variants, migrations.RunPython.noop),
    ]
