# -*- coding: utf-8 -*-
"""Prepares the variants for the unique SKU and GTIN of a workspace: every
product gets a variant, generated and duplicate SKUs are formed anew, GTINs
are stored with 14 digits, invalid and duplicate ones are emptied. Article
numbers stay as they are; products sharing one are listed in the output."""
from __future__ import annotations

from collections import Counter

from django.core.exceptions import ValidationError
from django.db import migrations

from koalixcrm.products.services.gtin import normalize_gtin
from koalixcrm.products.services.variant_sku import free_sku, sku_front

#: An earlier migration formed "<front>-DEFAULT", or cut the front to fit.
_OLD_SUFFIX = "-DEFAULT"
_OLD_FRONT_LENGTH = 192


def _is_generated(sku, number, product_id):
    front = number or f"PRODUCT-{product_id}"
    return sku in (f"{front}{_OLD_SUFFIX}", f"{front[:_OLD_FRONT_LENGTH]}{_OLD_SUFFIX}")


def _form_skus(Product, ProductVariant, workspace_id):
    """Returns the SKUs of each product as ``{product_id: [sku, ...]}``."""
    products = dict(
        Product._base_manager.filter(workspace_id=workspace_id).values_list("pk", "product_type_identifier"))
    rows = list(
        ProductVariant._base_manager.filter(workspace_id=workspace_id)
        .order_by("product_id", "pk").values_list("pk", "product_id", "sku", "product__product_type_identifier"))

    taken, skus, to_form = set(), {}, []
    for pk, product_id, sku, number in rows:
        if sku and sku not in taken and not _is_generated(sku, number, product_id):
            taken.add(sku)
            skus.setdefault(product_id, []).append(sku)
        else:
            to_form.append((product_id, pk, number))
    with_variant = {row[1] for row in rows}
    to_form += [(product_id, None, number) for product_id, number in products.items()
                if product_id not in with_variant]

    for product_id, pk, number in sorted(to_form, key=lambda item: (item[0], item[1] or 0)):
        sku = free_sku(sku_front(number, product_id), taken.__contains__)
        taken.add(sku)
        skus.setdefault(product_id, []).append(sku)
        if pk is None:
            ProductVariant._base_manager.create(workspace_id=workspace_id, product_id=product_id, sku=sku)
        else:
            ProductVariant._base_manager.filter(pk=pk).update(sku=sku)
    return skus


def _normalize_gtins(ProductVariant, workspace_id):
    taken = set()
    rows = (ProductVariant._base_manager.filter(workspace_id=workspace_id, gtin__isnull=False)
            .order_by("pk").values_list("pk", "product_id", "gtin"))
    for pk, product_id, stored in list(rows):
        try:
            gtin = normalize_gtin(stored)
        except ValidationError:
            gtin = None
        if gtin in taken:
            gtin = None
        if gtin is None and stored.strip():
            print(f"\n  GTIN emptied (invalid or used twice): workspace {workspace_id}, product {product_id}, "
                  f"variant {pk}, was {stored!r}")
        if gtin is not None:
            taken.add(gtin)
        if gtin != stored:
            ProductVariant._base_manager.filter(pk=pk).update(gtin=gtin)


def _list_duplicate_numbers(Product, workspace_id, skus):
    rows = list(
        Product._base_manager.filter(workspace_id=workspace_id, product_type_identifier__isnull=False)
        .exclude(product_type_identifier="").order_by("product_type_identifier", "pk")
        .values_list("pk", "product_type_identifier"))
    counts = Counter(number for _pk, number in rows)
    for product_id, number in rows:
        if counts[number] > 1:
            print(f"\n  Duplicate product number: workspace {workspace_id}, product {product_id}, "
                  f"number {number!r}, SKU {', '.join(repr(sku) for sku in skus.get(product_id, []))}")


def prepare_variants(apps, schema_editor):
    Product = apps.get_model("products", "Product")
    ProductVariant = apps.get_model("products", "ProductVariant")
    workspace_ids = set(Product._base_manager.values_list("workspace_id", flat=True))
    workspace_ids |= set(ProductVariant._base_manager.values_list("workspace_id", flat=True))
    for workspace_id in sorted(workspace_ids):
        skus = _form_skus(Product, ProductVariant, workspace_id)
        _normalize_gtins(ProductVariant, workspace_id)
        _list_duplicate_numbers(Product, workspace_id, skus)


class Migration(migrations.Migration):

    dependencies = [
        ("products", "0017_protect_referenced_rows"),
    ]

    operations = [
        migrations.RunPython(prepare_variants, migrations.RunPython.noop),
    ]
