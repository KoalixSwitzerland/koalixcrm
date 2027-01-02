# -*- coding: utf-8 -*-
"""The price of one variant on a date, in a unit and a currency, for a party.

Precedence:

1. A price of an applicable price list. A list is applicable when it has a
   customer segment the party is a member of and no channel; all applicable
   lists together form this level. A list given by the caller is used instead.
2. A price without a price list, the standard price of the workspace.
3. The ``customer_group_transform`` factor, applied to the price of 1 or 2.

Only prices of the variant count. Within a level the lowest converted price
applies. Pure function, no side effects.

Justification: framework — deterministic ORM read over ProductPrice, resolved inline wherever a price must be frozen onto a document line; still needed with the microservice fleet deleted."""
from __future__ import annotations

import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db.models import Q
from django.utils.translation import gettext as _

from koalixcrm.products.models.price_list import PriceList
from koalixcrm.products.models.product import Product
from koalixcrm.products.models.product_price import ProductPrice

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from koalixcrm.contacts.models.party import Party
    from koalixcrm.core.models.currency import Currency
    from koalixcrm.core.models.unit import Unit
    from koalixcrm.products.models.product_variant import ProductVariant


class NoPriceFound(Product.NoPriceFound):
    def __init__(
        self,
        variant: "ProductVariant",
        date: datetime.date,
        party: "Party | None",
        currency: "Currency",
        price_list: "PriceList | None",
        unit: "Unit | None" = None,
    ) -> None:
        super().__init__(party, unit, date, currency, variant.product)
        self.variant = variant
        self.price_list = price_list

    def __str__(self) -> str:
        return _("There is no price for the variant %(variant)s of the product %(product)s "
                 "on %(date)s in %(currency)s and unit %(unit)s.") % {
            "variant": self.variant, "product": self.product, "date": self.date,
            "currency": self.currency, "unit": self.unit}


def _lowest_valid_price(
    prices: list[ProductPrice],
    date: datetime.date,
    unit: "Unit",
    party: "Party | None",
    currency: "Currency",
) -> Decimal | None:
    valid_prices = []
    for price in prices:
        currency_factor = price.get_currency_transform_factor(currency, price.variant.product_id)
        unit_factor = price.get_unit_transform_factor(unit, price.variant.product_id)
        group_factor = price.get_party_group_transform_factor(party, price.variant.product_id)
        if (
            price.is_date_in_range(date)
            and currency_factor != 0
            and unit_factor != 0
            and group_factor != 0
        ):
            valid_prices.append(price.price * group_factor * unit_factor * currency_factor)
    if not valid_prices:
        return None
    return min(valid_prices)


def applicable_price_lists(party: "Party | None", workspace_id: int) -> "QuerySet[PriceList]":
    """The price lists that apply to a document of ``party`` by themselves."""
    lists = PriceList.objects.filter(workspace_id=workspace_id)
    if party is None:
        return lists.none()
    return lists.filter(Q(channel__isnull=True) | Q(channel=""),
                        party_group__memberships__party=party).distinct()


def resolve_price(
    variant: "ProductVariant",
    date: datetime.date,
    unit: "Unit",
    party: "Party | None",
    currency: "Currency",
    price_list: "PriceList | None" = None,
) -> Decimal:
    """Resolve the applicable price for ``variant``. Raises ``NoPriceFound`` if
    no level yields a match."""
    prices = ProductPrice.objects.filter(variant=variant, workspace_id=variant.workspace_id)
    lists = [price_list] if price_list is not None else applicable_price_lists(party, variant.workspace_id)
    for level in (prices.filter(price_list__in=lists), prices.filter(price_list__isnull=True)):
        result = _lowest_valid_price(list(level.select_related("variant")), date, unit, party, currency)
        if result is not None:
            return result

    raise NoPriceFound(variant, date, party, currency, price_list, unit)
