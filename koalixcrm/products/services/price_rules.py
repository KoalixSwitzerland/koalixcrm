# -*- coding: utf-8 -*-
"""The prices that are refused when they are written: a negative one, an end
before the start, and an overlap with a price of the same variant, price list,
party group, unit and currency. A stored price that is not changed stays. REST
and the admin call this.

Justification: transactional integrity — checks the prices of one variant under its row lock, in the transaction
of the write; still needed with the microservice fleet deleted."""
from __future__ import annotations

import datetime
from typing import Any, Iterable

from django.db.models import F, Q
from django.utils.translation import gettext as _

from koalixcrm.products.models.product_variant import ProductVariant

#: Prices that agree in all of these must not be valid on the same day.
_SAME = ('variant_id', 'price_list_id', 'party_group_id', 'unit_id', 'currency_id')
_CHECKED = _SAME + ('price', 'valid_from', 'valid_until')


def lock_variants(variant_ids: Iterable[int]) -> None:
    """Locks the variant rows until the end of the transaction, in one order.

    By a write that changes nothing, which holds on SQLite as well.
    """
    for variant_id in sorted({pk for pk in variant_ids if pk is not None}):
        ProductVariant._base_manager.filter(pk=variant_id).update(sku=F('sku'))


def is_changed(price: Any) -> bool:
    """True for a new price and for one that differs from its stored row."""
    if price.pk is None:
        return True
    stored = type(price)._base_manager.filter(pk=price.pk).values(*_CHECKED).first()
    return stored is None or any(
        price._meta.get_field(name).to_python(getattr(price, name)) != stored[name] for name in _CHECKED)


def share_a_day(one: Any, other: Any) -> bool:
    """True when two prices of the same kind are valid on the same day."""
    if any(getattr(one, name) != getattr(other, name) for name in _SAME):
        return False
    first, last = datetime.date.min, datetime.date.max
    return ((one.valid_from or first) <= (other.valid_until or last)
            and (other.valid_from or first) <= (one.valid_until or last))


def overlap_message(other: Any) -> str:
    return _('A price with the same variant, price list, party group, unit and currency is already '
             'valid from %(start)s until %(end)s.') % {
        'start': other.valid_from or _('the beginning'), 'end': other.valid_until or _('no end')}


def price_errors(price: Any, ignored: Iterable[int] = ()) -> dict[str, str]:
    """Why ``price`` must not be written, by field. ``ignored`` are the ids of
    stored prices that the caller compares with itself.

    Locks the variant first, so call it in the transaction that writes.
    """
    lock_variants([price.variant_id])
    if not is_changed(price):
        return {}
    errors = {}
    if price.price is not None and price.price < 0:
        errors['price'] = _('A price cannot be negative.')
    if price.valid_from and price.valid_until and price.valid_until < price.valid_from:
        errors['valid_until'] = _('The end of the validity is before its start.')
        return errors
    # A price list or variant that is not saved yet has no stored prices.
    new_list = price.price_list_id is None and type(price).price_list.is_cached(price) and price.price_list
    if new_list or None in (price.variant_id, price.unit_id, price.currency_id):
        return errors
    others = type(price)._base_manager.filter(**{name: getattr(price, name) for name in _SAME})
    if price.workspace_id is not None:
        # Nothing is said about rows of another workspace.
        others = others.filter(workspace_id=price.workspace_id)
    others = others.exclude(pk__in=[pk for pk in (price.pk, *ignored) if pk is not None])
    if price.valid_until:
        others = others.filter(Q(valid_from__isnull=True) | Q(valid_from__lte=price.valid_until))
    if price.valid_from:
        others = others.filter(Q(valid_until__isnull=True) | Q(valid_until__gte=price.valid_from))
    other = others.order_by('pk').first()
    if other is not None:
        errors['valid_from'] = overlap_message(other)
    return errors
