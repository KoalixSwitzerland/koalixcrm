# -*- coding: utf-8 -*-
"""How the SKU of a variant that koalixcrm creates itself is formed. A pure
function, shared by the service and the data migration.

Justification: framework — zero-DB string helper; still needed with the microservice fleet deleted."""
from __future__ import annotations

from typing import Callable

#: Length of `ProductVariant.sku`.
SKU_MAX_LENGTH = 200


def free_sku(front: str, is_taken: Callable[[str], bool]) -> str:
    """``front``, or ``front-2``, ``front-3`` ... — the first one that is not
    taken, with ``front`` cut so that the result fits into the field."""
    candidate = front[:SKU_MAX_LENGTH]
    number = 1
    while is_taken(candidate):
        number += 1
        suffix = f'-{number}'
        candidate = front[:SKU_MAX_LENGTH - len(suffix)] + suffix
    return candidate


def sku_front(article_number: str | None, product_id: int) -> str:
    # Forms and REST cut outer blanks of what they are sent.
    return (article_number or '').strip() or f'PRODUCT-{product_id}'
