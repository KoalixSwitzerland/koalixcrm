# -*- coding: utf-8 -*-
"""`ProductVariant` — the sellable SKU (ADR-0003, ADR-0021).

ADR-0021 Korrektur 2 / 3-Ebenen-Topologie: `ProductVariant` carries a FK to
`Product` (not to `ProductFamily`). Every `Product` has >= 1
`ProductVariant`. All trade- and logistics-specific identifiers and
physical properties live here per the ADR-0021 keying table: `sku`,
`gtin`, `mpn`, `weight_kg`, `dimensions_*`.

`axis_values` is a placeholder JSON store for variant-axis attribute
values (e.g. color x size) until ADR-0004's typed EAV value tables (Option
A, nullable `variant_id`) are implemented; it is not itself an EAV table.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext as _

from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel
from koalixcrm.products.models.choices import TrackingMode
from koalixcrm.products.services.gtin import normalize_gtin
from koalixcrm.products.services.product_kind_policy import check_tracking_mode


class ProductVariant(WorkspaceScopedModel):
    id = models.BigAutoField(primary_key=True)
    product = models.ForeignKey("Product",
                                on_delete=models.CASCADE,
                                verbose_name=_("Product"),
                                related_name="variants")
    sku = models.CharField(verbose_name=_("SKU"), max_length=200)
    gtin = models.CharField(verbose_name=_("GTIN"), max_length=14, null=True, blank=True)
    mpn = models.CharField(verbose_name=_("Manufacturer Part Number"), max_length=200, null=True, blank=True)
    weight_kg = models.DecimalField(verbose_name=_("Weight (kg)"),
                                    max_digits=12,
                                    decimal_places=4,
                                    null=True,
                                    blank=True,
                                    validators=[MinValueValidator(0)])
    dimensions_length_m = models.DecimalField(verbose_name=_("Length (m)"),
                                              max_digits=12,
                                              decimal_places=4,
                                              null=True,
                                              blank=True,
                                              validators=[MinValueValidator(0)])
    dimensions_width_m = models.DecimalField(verbose_name=_("Width (m)"),
                                             max_digits=12,
                                             decimal_places=4,
                                             null=True,
                                             blank=True,
                                             validators=[MinValueValidator(0)])
    dimensions_height_m = models.DecimalField(verbose_name=_("Height (m)"),
                                              max_digits=12,
                                              decimal_places=4,
                                              null=True,
                                              blank=True,
                                              validators=[MinValueValidator(0)])
    axis_values = models.JSONField(verbose_name=_("Variant Axis Values"), default=dict, blank=True)
    tracking_mode = models.CharField(verbose_name=_("Tracking Mode"),
                                     max_length=16,
                                     choices=TrackingMode.choices,
                                     default=TrackingMode.NONE,
                                     help_text=_("ADR-0009/ADR-0012/ADR-0021: NONE, BATCH "
                                                 "(requires stock.Batch) or SERIAL (requires "
                                                 "stock.SerialUnit)."))
    last_modification = models.DateTimeField(verbose_name=_("Last modified"), auto_now=True)
    date_of_creation = models.DateTimeField(verbose_name=_("Created at"), auto_now_add=True)

    def clean(self) -> None:
        super().clean()
        errors = {}
        if self._is_moved_to_another_product():
            errors["product"] = _("The product of a variant cannot be changed.")
        try:
            self.gtin = normalize_gtin(self.gtin)
        except ValidationError as error:
            errors["gtin"] = error.messages
        try:
            # A service is not tracked.
            check_tracking_mode(self.product.kind, self.tracking_mode)
        except ValidationError as error:
            errors["tracking_mode"] = error.messages
        if self.pk is not None and "tracking_mode" not in errors:
            message = self._tracking_mode_error()
            if message:
                errors["tracking_mode"] = message
        # Checked here, too, so that the message is shown at the field.
        for name in ("sku", "gtin"):
            if name not in errors and self._is_taken(name):
                errors[name] = _("This value is already in use.")
        if errors:
            raise ValidationError(errors)

    def _tracking_mode_error(self) -> str | None:
        # Imported here: the lock helpers use this model.
        from koalixcrm.products.services.field_locks import tracking_mode_error

        stored = type(self)._base_manager.filter(pk=self.pk).values_list("tracking_mode", flat=True).first()
        return tracking_mode_error(self, stored, self.tracking_mode)

    def _is_moved_to_another_product(self) -> bool:
        if self.pk is None:
            return False
        return type(self)._base_manager.filter(pk=self.pk).exclude(product_id=self.product_id).exists()

    def _is_taken(self, name: str) -> bool:
        value = getattr(self, name)
        if not value or self.workspace_id is None:
            return False
        rows = type(self)._base_manager.filter(workspace_id=self.workspace_id, **{name: value})
        return rows.exclude(pk=self.pk).exists()

    def __str__(self) -> str:
        return self.sku

    class Meta:
        app_label = "products"
        db_table = "products_productvariant"
        verbose_name = _("Product Variant")
        verbose_name_plural = _("Product Variants")
        ordering = ["sku"]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "sku"], name="productvariant_unique_sku"),
            models.UniqueConstraint(fields=["workspace", "gtin"], name="productvariant_unique_gtin"),
        ]
