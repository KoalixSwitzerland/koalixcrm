# -*- coding: utf-8 -*-
from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import models, transaction
from django.utils.translation import gettext as _

from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel


class Tax(WorkspaceScopedModel):
    """Tax rate of a workspace. A new rate is a new row: once a booking refers
    to a row, it no longer changes. Historically carried FKs to `accounting.Account`;
    those linkages have been relocated to `accounting.TaxAccountAssignment`
    (CR-2c) so the model is usable in deployments that do not install
    `koalixcrm.accounting`."""

    id = models.BigAutoField(primary_key=True)
    tax_rate = models.DecimalField(max_digits=5,
                                   decimal_places=2,
                                   verbose_name=_("Taxrate in Percentage"))
    name = models.CharField(verbose_name=_("Taxname"),
                            max_length=100)

    def save(self, *args: Any, **kwargs: Any) -> None:
        # The lock of booked tax rates asks and writes in one transaction.
        with transaction.atomic():
            super().save(*args, **kwargs)

    def get_tax_rate(self) -> Decimal:
        return self.tax_rate

    def __str__(self) -> str:
        return self.name

    class Meta:
        app_label = "core"
        db_table = "crm_tax"
        verbose_name = _('Tax')
        verbose_name_plural = _('Taxes')
