# -*- coding: utf-8 -*-
"""`Product` — the canonical catalog object (ADR-0003, ADR-0021).

Amendment 2026-06-27 renamed the former `ProductType` model (title, internal
number, unit, tax) to `Product`; the previous, semantically empty `Product`
identifier hull was removed in the same migration (0007) — its
identification role is carried by `ProductVariant` from here on
(ADR-0021 Korrektur 2).

Field keying per ADR-0021's authoritative table: `sku`, `gtin`, `mpn`,
`weight_kg`, `dimensions_*` live on `ProductVariant`, not here. `kind`,
`brand`, classification, `ServiceProfile`, `BillOfMaterials` and
`ProductPassport` anchor on `Product`.
"""
from __future__ import annotations

import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext as _

from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel
from koalixcrm.products.models.choices import KitMode, ProductKind, ProductLifecycleStatus
from koalixcrm.products.services.product_lifecycle import validate_lifecycle_transition
from koalixcrm.products.services.product_kind_policy import validate_kind_change

if TYPE_CHECKING:
    from koalixcrm.contacts.models.party import Party
    from koalixcrm.core.models.currency import Currency
    from koalixcrm.core.models.unit import Unit


class Product(WorkspaceScopedModel):
    id = models.BigAutoField(primary_key=True)
    description = models.TextField(verbose_name=_("Description"),
                                   null=True,
                                   blank=True)
    title = models.CharField(verbose_name=_("Title"),
                             max_length=200)
    product_type_identifier = models.CharField(verbose_name=_("Product Number"),
                                               max_length=200,
                                               null=True,
                                               blank=True)
    kind = models.CharField(verbose_name=_("Kind"),
                            max_length=32,
                            choices=ProductKind.choices)
    lifecycle_status = models.CharField(verbose_name=_("Lifecycle Status"),
                                        max_length=32,
                                        choices=ProductLifecycleStatus.choices,
                                        default=ProductLifecycleStatus.DRAFT)
    base_uom = models.ForeignKey("core.Unit", on_delete=models.PROTECT, verbose_name=_("Base Unit of Measure"))
    tax_class = models.ForeignKey("core.Tax",
                                  on_delete=models.PROTECT,
                                  verbose_name=_("Tax Class"),
                                  blank=False,
                                  null=False)
    brand = models.CharField(verbose_name=_("Brand"),
                             max_length=200,
                             null=True,
                             blank=True)
    manufacturer_party = models.ForeignKey("contacts.Party",
                                           on_delete=models.SET_NULL,
                                           verbose_name=_("Manufacturer"),
                                           related_name="manufactured_products",
                                           null=True,
                                           blank=True)
    country_of_origin = models.CharField(verbose_name=_("Country of Origin"),
                                         max_length=2,
                                         null=True,
                                         blank=True,
                                         help_text=_("ISO 3166-1 alpha-2 country code."))
    product_family = models.ForeignKey("ProductFamily",
                                       on_delete=models.PROTECT,
                                       verbose_name=_("Product Family"),
                                       related_name="products",
                                       null=True,
                                       blank=True)
    kit_mode = models.CharField(verbose_name=_("Kit Mode"),
                                max_length=16,
                                choices=KitMode.choices,
                                default=KitMode.EXPLODE_ON_PICK,
                                help_text=_("ADR-0014: only evaluated by the application layer "
                                            "for kind = KIT."))
    last_modification = models.DateTimeField(verbose_name=_("Last modified"),
                                             auto_now=True)
    last_modified_by = models.ForeignKey('auth.User',
                                         on_delete=models.SET_NULL,
                                         limit_choices_to={'is_staff': True},
                                         verbose_name=_("Last modified by"),
                                         null=True,
                                         blank=True)
    date_of_creation = models.DateTimeField(verbose_name=_("Created at"),
                                            auto_now_add=True)

    def clean(self) -> None:
        super().clean()
        self.product_type_identifier = self.product_type_identifier or None
        stored = None
        if self.pk is not None:
            stored = (
                Product._base_manager.filter(pk=self.pk)
                .values("lifecycle_status", "kind", "product_type_identifier", "base_uom_id")
                .first()
            )
        stored = stored or {}
        errors = {}
        try:
            validate_lifecycle_transition(stored.get("lifecycle_status"), self.lifecycle_status)
        except ValidationError as error:
            errors["lifecycle_status"] = error.messages
        try:
            # The kind is fixed once data depends on it.
            validate_kind_change(self, stored.get("kind"), self.kind)
        except ValidationError as error:
            errors["kind"] = error.messages
        # Imported here: the lock helpers use the models of this package.
        from koalixcrm.products.services.field_locks import base_unit_error

        message = base_unit_error(self, stored.get("base_uom_id"))
        if message:
            errors["base_uom"] = message
        from koalixcrm.products.services.family_rules import family_errors

        for name, message in family_errors(self).items():
            errors.setdefault(name, message)
        # An unchanged number stays, also when another product carries it.
        number = self.product_type_identifier
        if number != stored.get("product_type_identifier") and self.is_article_number_taken(self.workspace_id, number):
            errors["product_type_identifier"] = _("Another product already has this product number.")
        if errors:
            raise ValidationError(errors)

    def is_article_number_taken(self, workspace_id: int | None, number: str | None) -> bool:
        """True when another product of the workspace has ``number``."""
        if not number or workspace_id is None:
            return False
        rows = Product._base_manager.filter(workspace_id=workspace_id, product_type_identifier=number)
        return rows.exclude(pk=self.pk).exists()

    def get_tax_rate(self) -> Decimal:
        return self.tax_class.get_tax_rate()

    def __str__(self) -> str:
        return str(self.product_type_identifier) + ' ' + self.title.__str__()

    class Meta:
        app_label = "products"
        db_table = "products_product"
        verbose_name = _('Product')
        verbose_name_plural = _('Products')

    class NoPriceFound(Exception):
        def __init__(
            self,
            party: Party | None,
            unit: Unit,
            date: datetime.date,
            currency: Currency,
            product: Product,
        ) -> None:
            self.party = party
            self.unit = unit
            self.date = date
            self.product = product
            self.currency = currency

        def __str__(self) -> str:
            return _("There is no Price for this product") + ": " + self.product.__str__() + _(
                "that matches the date") + ": " + self.date.__str__() + " ," + _(
                "party") + ": " + self.party.__str__() + " ," + _(
                "currency") + ": " + self.currency.__str__() + _(" and unit") + ":" + self.unit.__str__()
