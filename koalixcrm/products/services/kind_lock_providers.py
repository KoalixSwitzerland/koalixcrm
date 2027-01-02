# -*- coding: utf-8 -*-
"""Stage 3 lock-set membership providers (ADR-0019 kind-Unveränderlichkeit):
registers `BillOfMaterials` and `ServiceProfile` existence and a set
`kit_mode` as lock-set members via `ProductKindPolicy.register_lock_provider`. `ProductionOrder`
and the stock-fact lock-set members (`StockMovement`/`SerialUnit`/`Batch`/
`OnHandRecord`) are later stages' responsibility.

Justification: framework — registers .exists()-based lock-set providers at ProductsConfig.ready(); direct ORM access is forbidden to any microservice by ADR-0002 §1.3; still needed with the microservice fleet deleted."""
from __future__ import annotations

from typing import TYPE_CHECKING

from koalixcrm.products.services.product_kind_policy import register_lock_provider

if TYPE_CHECKING:
    from koalixcrm.products.models.product import Product

_REGISTERED = False


def _has_bill_of_materials(product: "Product") -> bool:
    from koalixcrm.products.models.bill_of_materials import BillOfMaterials

    return BillOfMaterials.objects.filter(product=product).exists()


def _has_service_profile(product: "Product") -> bool:
    from koalixcrm.products.models.service_profile import ServiceProfile

    return ServiceProfile.objects.filter(product=product).exists()


def _has_kit_mode(product: "Product") -> bool:
    from koalixcrm.products.models.choices import KitMode
    from koalixcrm.products.models.product import Product

    # The stored value: a change of kind and kit mode in one write is refused.
    return Product._base_manager.filter(pk=product.pk).exclude(kit_mode=KitMode.EXPLODE_ON_PICK).exists()


def register_stage3_lock_providers() -> None:
    """Idempotent registration entry point, called from `ProductsConfig.ready()`."""
    global _REGISTERED
    if _REGISTERED:
        return
    register_lock_provider(_has_bill_of_materials)
    register_lock_provider(_has_service_profile)
    register_lock_provider(_has_kit_mode)
    _REGISTERED = True
