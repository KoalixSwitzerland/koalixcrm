# -*- coding: utf-8 -*-
"""All products of a family have the same kind. REST and the admin call this.

Justification: transactional integrity — compares a product with the others of its family under the row lock of
the family, in the transaction of the write; still needed with the microservice fleet deleted."""
from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import F
from django.utils.translation import gettext as _

from koalixcrm.products.models.product_family import ProductFamily

if TYPE_CHECKING:
    from koalixcrm.products.models.product import Product


def family_errors(product: "Product") -> dict[str, str]:
    """Why ``product`` must not be in its family with its kind, by field. A
    product whose family and kind are not changed stays.

    Locks the family first, so call it in the transaction that writes.
    """
    family_id = product.product_family_id
    if family_id is None:
        return {}
    products = type(product)._base_manager
    stored = None if product.pk is None else products.filter(pk=product.pk).values('kind', 'product_family_id').first()
    if stored == {'kind': product.kind, 'product_family_id': family_id}:
        return {}
    # A write that changes nothing holds on SQLite as well.
    ProductFamily._base_manager.filter(pk=family_id).update(name=F('name'))
    others = products.filter(product_family_id=family_id, workspace_id=product.workspace_id).exclude(pk=product.pk)
    if not others.exclude(kind=product.kind).exists():
        return {}
    moved = stored is None or stored['product_family_id'] != family_id
    return {'product_family' if moved else 'kind': _('The other products of the family have another kind.')}
