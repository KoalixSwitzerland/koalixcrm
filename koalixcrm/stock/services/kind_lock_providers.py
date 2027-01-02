# -*- coding: utf-8 -*-
"""Stage 4/6 lock-set membership providers (ADR-0019 kind-Unveränderlichkeit):
registers the existence of a `OnHandRecord`, `StockMovement`, `Batch`,
`SerialUnit` or `ProductionOrder` row for a `Product` (reached transitively via
`variant__product`/`product`) as a lock-set member via
`ProductKindPolicy.register_lock_provider`.

Justification: framework — registers .exists()-based lock-set providers at StockConfig.ready(); direct ORM access is forbidden to any microservice by ADR-0002 §1.3; still needed with the microservice fleet deleted.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from koalixcrm.products.services.field_locks import register_base_unit_lock, register_tracking_mode_lock
from koalixcrm.products.services.product_kind_policy import register_lock_provider

if TYPE_CHECKING:
    from koalixcrm.products.models.product import Product
    from koalixcrm.products.models.product_variant import ProductVariant

_REGISTERED = False


def _has_stock_fact(product: "Product") -> bool:
    from koalixcrm.stock.models.batch import Batch
    from koalixcrm.stock.models.on_hand_record import OnHandRecord
    from koalixcrm.stock.models.serial_unit import SerialUnit
    from koalixcrm.stock.models.stock_movement import StockMovement

    return (
        OnHandRecord.objects.filter(variant__product=product).exists()
        or Batch.objects.filter(variant__product=product).exists()
        or SerialUnit.objects.filter(variant__product=product).exists()
        or StockMovement.objects.filter(variant__product=product).exists()
    )


def _has_production_order(product: "Product") -> bool:
    from koalixcrm.stock.models.production_order import ProductionOrder

    return ProductionOrder.objects.filter(product=product).exists()


def _has_movement(product: "Product") -> bool:
    from koalixcrm.stock.models.stock_movement import StockMovement

    return StockMovement._base_manager.filter(variant__product=product).exists()


def _variant_is_in_stock(variant: "ProductVariant") -> bool:
    from koalixcrm.stock.models.on_hand_record import OnHandRecord
    from koalixcrm.stock.models.stock_movement import StockMovement

    return (OnHandRecord._base_manager.filter(variant=variant).exists()
            or StockMovement._base_manager.filter(variant=variant).exists())


def register_stock_lock_providers() -> None:
    """Idempotent registration entry point, called from `StockConfig.ready()`."""
    global _REGISTERED
    if _REGISTERED:
        return
    register_lock_provider(_has_stock_fact)
    register_lock_provider(_has_production_order)
    register_base_unit_lock(_has_movement)
    register_tracking_mode_lock(_variant_is_in_stock)
    _REGISTERED = True
