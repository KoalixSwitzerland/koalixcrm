# -*- coding: utf-8 -*-
from __future__ import annotations

from decimal import Decimal

from django.db import models
from django.utils.translation import gettext as _


class Tax(models.Model):
    """Tax rate record. Historically carried FKs to `accounting.Account`;
    those linkages have been relocated to `accounting.TaxAccountAssignment`
    (CR-2c) so the model is usable in deployments that do not install
    `koalixcrm.accounting`."""

    id = models.BigAutoField(primary_key=True)
    tax_rate = models.DecimalField(max_digits=5,
                                   decimal_places=2,
                                   verbose_name=_("Taxrate in Percentage"))
    name = models.CharField(verbose_name=_("Taxname"),
                            max_length=100)

    def get_tax_rate(self) -> Decimal:
        return self.tax_rate

    def __str__(self) -> str:
        return self.name

    class Meta:
        app_label = "core"
        db_table = "crm_tax"
        verbose_name = _('Tax')
        verbose_name_plural = _('Taxes')
