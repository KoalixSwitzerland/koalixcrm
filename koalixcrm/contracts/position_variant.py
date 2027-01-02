# -*- coding: utf-8 -*-
"""Which variant a document position names: one variant of its product, none
without a product. Used by the REST serializer, the admin inline and the price
calculation.

Justification: transactional integrity — decides one field of the row that is being written, in the same request;
still needed with the microservice fleet deleted."""
from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _


def variant_for(
    product: Any,
    variant: Any,
    stored_product_id: int | None = None,
    stored_variant_id: int | None = None,
) -> Any:
    """The variant the position is written with.

    ``product`` and ``variant`` are what the position would have after the write,
    the ``stored_*`` values what it has now. A stored variant that is sent along
    with another product counts as not named.

    Raises ``ValidationError`` under ``variant``.
    """
    product_id = None if product is None else product.pk
    if variant is not None and product_id != stored_product_id and variant.pk == stored_variant_id:
        variant = None
    if product is None:
        if variant is not None:
            raise ValidationError({'variant': _('A position without a product has no variant.')})
        return None
    if variant is not None:
        if variant.product_id != product.pk or variant.workspace_id != product.workspace_id:
            raise ValidationError({'variant': _('This variant does not belong to the product of the position.')})
        return variant
    variants = list(product.variants.filter(workspace_id=product.workspace_id).order_by('pk')[:2])
    if not variants:
        raise ValidationError({'variant': _('The product has no variant. Add one to the product first.')})
    if len(variants) > 1:
        raise ValidationError({'variant': _('The product has several variants. Choose one of them.')})
    return variants[0]
