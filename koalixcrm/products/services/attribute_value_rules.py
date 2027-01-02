# -*- coding: utf-8 -*-
"""A product has one value of an attribute, unless the attribute takes several.
For the values of a variant the database has a unique constraint. REST and the
admin call this.

Justification: transactional integrity — looks for another value under the row lock of the product, in the
transaction of the write; still needed with the microservice fleet deleted."""
from __future__ import annotations

from typing import TYPE_CHECKING, Iterable

from django.utils.translation import gettext as _

from koalixcrm.products.services.minimum_variant import lock_products

if TYPE_CHECKING:
    from koalixcrm.products.models.attribute_value_base import ProductAttributeValueBase

_KEY = ('product_id', 'variant_id', 'attribute_definition_id')


def second_value_message() -> str:
    return _('The product already has a value of this attribute.')


def value_errors(row: "ProductAttributeValueBase", ignored: Iterable[int] = ()) -> dict[str, str]:
    """Why ``row`` must not be written, by field. ``ignored`` are the ids of
    stored rows that the caller compares with itself.

    Locks the product first, so call it in the transaction that writes.
    """
    if row.variant_id is not None or None in (row.product_id, row.attribute_definition_id):
        return {}
    if row.attribute_definition.is_multivalued:
        return {}
    lock_products([row.product_id])
    rows = type(row)._base_manager
    key = {name: getattr(row, name) for name in _KEY}
    if row.pk is not None and rows.filter(pk=row.pk).values(*_KEY).first() == key:
        return {}
    others = rows.filter(product_id=row.product_id, variant__isnull=True,
                         attribute_definition_id=row.attribute_definition_id)
    if others.exclude(pk__in=[pk for pk in (row.pk, *ignored) if pk is not None]).exists():
        return {'attribute_definition': second_value_message()}
    return {}
