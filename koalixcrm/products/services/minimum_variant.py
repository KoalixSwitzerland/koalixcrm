# -*- coding: utf-8 -*-
"""Every product has at least one variant: REST and the admin call this when
they create a product and before they delete a variant.

Justification: transactional integrity — creates and counts the variants of one product under its row lock, in the
transaction of the request; still needed with the microservice fleet deleted."""
from __future__ import annotations

from typing import TYPE_CHECKING, Iterable

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils.translation import gettext as _

from koalixcrm.products.models.product import Product
from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.services.variant_sku import free_sku, sku_front

if TYPE_CHECKING:
    from django.db.models import QuerySet

#: A parallel write may take the SKU between the search and the insert.
_ATTEMPTS = 5


def last_variant_message() -> str:
    return _('The only variant of a product cannot be deleted.')


def lock_products(product_ids: Iterable[int]) -> None:
    """Locks the product rows until the end of the transaction, in one order.

    By a write that changes nothing, which holds on SQLite as well; it has to be
    the first statement of the transaction there.
    """
    for product_id in sorted(set(product_ids)):
        Product._base_manager.filter(pk=product_id).update(kind=F('kind'))


def has_variant(product_id: int) -> bool:
    return ProductVariant._base_manager.filter(product_id=product_id).exists()


def ensure_variant(product: Product) -> ProductVariant | None:
    """Creates the variant of a product that has none and returns it."""
    with transaction.atomic():
        lock_products([product.pk])
        if has_variant(product.pk):
            return None
        taken = ProductVariant._base_manager.filter(workspace_id=product.workspace_id)
        front = sku_front(product.product_type_identifier, product.pk)
        for attempt in range(1, _ATTEMPTS + 1):
            sku = free_sku(front, lambda candidate: taken.filter(sku=candidate).exists())
            try:
                with transaction.atomic():
                    return ProductVariant._base_manager.create(
                        workspace_id=product.workspace_id, product=product, sku=sku)
            except IntegrityError:
                if attempt == _ATTEMPTS:
                    raise
    return None


def products_left_without_variant(variants: 'QuerySet[ProductVariant]') -> list[int]:
    """Ids of the products that would have no variant once ``variants`` are deleted."""
    rows = list(variants.values_list('pk', 'product_id'))
    product_ids = {product_id for _pk, product_id in rows}
    remaining = ProductVariant._base_manager.filter(product_id__in=product_ids).exclude(
        pk__in=[pk for pk, _product_id in rows])
    return sorted(product_ids - set(remaining.values_list('product_id', flat=True)))
