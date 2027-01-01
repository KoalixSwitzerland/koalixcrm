# -*- coding: utf-8 -*-
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.db import models
from django.utils.translation import gettext as _


class Currency(models.Model):
    id = models.BigAutoField(primary_key=True)
    description = models.CharField(verbose_name=_("Description"),
                                   max_length=100)
    short_name = models.CharField(verbose_name=_("Displayed Name After Prices"),
                                  max_length=3)
    rounding = models.DecimalField(max_digits=5,
                                   decimal_places=2,
                                   verbose_name=_("Rounding"),
                                   blank=True,
                                   null=True)

    def get_rounding(self) -> Decimal:
        """Returns either the stored rounding value for a currency or a default rounding value of 0.05

        Args: no arguments

        Returns: Decimal value

        Raises: should not return exceptions"""
        if self.rounding is None:
            return Decimal('0.05')
        else:
            return self.rounding

    def round(self, value: Decimal) -> Decimal:
        """Rounds the input value to the rounding resolution which is defined in the variable "rounding",
        half a step away from zero

        Args: Decimal value value

        Returns: Decimal value

        Raises: should not return exceptions"""
        step = self.get_rounding()
        return (value / step).quantize(Decimal('1'), rounding=ROUND_HALF_UP) * step

    def __str__(self) -> str:
        return self.short_name

    class Meta:
        app_label = "core"
        db_table = "crm_currency"
        verbose_name = _('Currency')
        verbose_name_plural = _('Currency')
