# -*- coding: utf-8 -*-
"""Two fields that are fixed once stock depends on them: ``Product.base_uom``
(quantities are kept in it) and ``ProductVariant.tracking_mode``. The app that
keeps the stock registers what depends on them; the models and the REST
serializers ask here, under the lock of the variants that the postings take.

Justification: framework — registry of .exists() checks consulted inline by model and serializer validation, in the
transaction of the write; still needed with the microservice fleet deleted."""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from django.utils.translation import gettext as _

from koalixcrm.products.models.product_variant import ProductVariant
from koalixcrm.products.services.minimum_variant import lock_products
from koalixcrm.products.services.price_rules import lock_variants

if TYPE_CHECKING:
    from koalixcrm.products.models.product import Product

_BASE_UNIT_LOCKS: list[Callable[["Product"], bool]] = []
_TRACKING_MODE_LOCKS: list[Callable[[ProductVariant], bool]] = []


def register_base_unit_lock(provider: Callable[["Product"], bool]) -> None:
    _BASE_UNIT_LOCKS.append(provider)


def register_tracking_mode_lock(provider: Callable[[ProductVariant], bool]) -> None:
    _TRACKING_MODE_LOCKS.append(provider)


def lock_product_and_variants(product_id: int) -> None:
    """Takes the product and then all its variants. The first statement of the
    transaction, as SQLite needs it."""
    lock_products([product_id])
    lock_variants(ProductVariant._base_manager.filter(product_id=product_id).values_list('pk', flat=True))


def base_unit_error(product: "Product", stored_unit_id: int | None) -> str | None:
    """Why the base unit of ``product`` must not change from ``stored_unit_id``."""
    if stored_unit_id is None or stored_unit_id == product.base_uom_id:
        return None
    if any(provider(product) for provider in _BASE_UNIT_LOCKS):
        return _('The base unit cannot change: there are stock movements for this product.')
    return None


def tracking_mode_error(variant: ProductVariant, stored_mode: str | None, new_mode: str) -> str | None:
    """Why the tracking mode of ``variant`` must not change to ``new_mode``."""
    if stored_mode is None or stored_mode == new_mode:
        return None
    if any(provider(variant) for provider in _TRACKING_MODE_LOCKS):
        return _('The tracking mode cannot change: there is stock or a stock movement for this variant.')
    return None
