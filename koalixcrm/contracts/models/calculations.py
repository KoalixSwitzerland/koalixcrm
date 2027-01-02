# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from koalixcrm.contracts.booked import claim_and_ask
from koalixcrm.contracts.models.commercial_document_position import (
    CommercialDocumentPosition,
)
from koalixcrm.contracts.position_variant import variant_for
from koalixcrm.core.exceptions import RecordLocked

if TYPE_CHECKING:
    from koalixcrm.contracts.models.commercial_document import CommercialDocument
    from koalixcrm.core.models.currency import Currency


class Calculations:

    @staticmethod
    def position_net(position: CommercialDocumentPosition) -> Decimal:
        """Unit price times quantity, less the discount of the position."""
        net = position.position_price_per_unit * position.quantity
        if isinstance(position.discount, Decimal):
            net *= 1 - position.discount / 100
        return net

    @staticmethod
    def less_discount(document: CommercialDocument, price: Decimal, tax: Decimal) -> tuple[Decimal, Decimal]:
        """The sums over the positions of a document, less its discount."""
        if document.discount is None:
            return price, tax
        remaining = 1 - Decimal(document.discount) / 100
        return price * remaining, tax * remaining

    @staticmethod
    @transaction.atomic
    def calculate_document_price(document: CommercialDocument, pricing_date: date) -> int:
        """Performs a price recalculation on contact documents.
        The calculated price is stored in the last_calculated_price and last_calculated_tax.
        The date when the price was calculated is stored in last_pricing_date

        Args:
            document: possible document classes must be derived from Contract
            pricing_date: must be a python date object

        Returns:
            1 (Boolean) when passed
            or raises exception

        Raises:
            Can trow Product.NoPriceFound when Product Price was overwritten but the price was not set
            Can trow Position.NoPriceFound when Position Price has no value but overwrite price is set """

        if claim_and_ask(document.pk):
            raise RecordLocked(_("Document %(id)s is booked; its prices are not recalculated.") % {"id": document.pk})
        price: Decimal = Decimal(0)
        tax: Decimal = Decimal(0)
        positions = CommercialDocumentPosition.objects.filter(commercial_document=document.id)
        party_for_price_calculation = document.party
        if positions.exists():
            for position in positions:
                price += Calculations.calculate_position_price(position,
                                                               pricing_date,
                                                               party_for_price_calculation,
                                                               document.currency)
                tax += Calculations.calculate_position_tax(position, document.currency)
            price, tax = Calculations.less_discount(document, price, tax)
            price, tax = document.currency.round(price), document.currency.round(tax)
        document.last_calculated_price = price
        document.last_calculated_tax = tax
        document.last_pricing_date = pricing_date
        document.save()
        return 1

    @staticmethod
    def calculate_position_price(
        position: CommercialDocumentPosition,
        pricing_date: date,
        party: Any,
        currency: Currency,
    ) -> Decimal:
        """Compute the position price. Requires either (a) a product type with a
        price for the variant of the position, or (b) `overwrite_product_price=True`
        with `position_price_per_unit` set. The second shape is also used when the
        `products` app is not installed."""

        if position.product_type_id is None or position.overwrite_product_price:
            if position.position_price_per_unit is None:
                raise CommercialDocumentPosition.NoPriceFound
        else:
            # The products app is optional.
            from koalixcrm.products.services.price_resolution import resolve_price

            try:
                # A position written without a variant gets the only one there is.
                position.variant = variant_for(position.product_type, position.variant,
                                               position.product_type_id, position.variant_id)
            except ValidationError as error:
                raise CommercialDocumentPosition.NoPriceFound(
                    _("Position %(number)s: %(reason)s") % {
                        "number": position.position_number, "reason": " ".join(error.messages)}) from error
            position.position_price_per_unit = resolve_price(
                position.variant, pricing_date, position.unit, party, currency
            )
        position.last_calculated_price = Calculations.position_net(position)
        position.last_pricing_date = pricing_date
        position.save()
        return position.last_calculated_price

    @staticmethod
    def calculate_position_tax(position: CommercialDocumentPosition, currency: Currency) -> Decimal:
        """Compute position tax. Tax rate source order:
        1. `position.product_type.get_tax_rate()` if a product type is linked.
        2. `position.position_tax_rate` as position-local fallback.
        3. Zero otherwise."""
        position.calculated_tax_class = None
        if position.product_type_id is not None:
            position.calculated_tax_class = position.product_type.tax_class
            tax_rate = position.product_type.get_tax_rate()
        elif position.position_tax_rate is not None:
            tax_rate = position.position_tax_rate
        else:
            tax_rate = Decimal(0)
        position.last_calculated_tax = Calculations.position_net(position) * Decimal(tax_rate) / 100
        position.save()
        return position.last_calculated_tax
