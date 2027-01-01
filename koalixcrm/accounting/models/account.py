# -*- coding: utf-8 -*-
from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from koalixcrm.accounting.const.accountTypeChoices import *
from koalixcrm.accounting.exceptions import AccountingPeriodNotFound
from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from koalixcrm.accounting.models.accounting_period import AccountingPeriod


class Account(WorkspaceScopedModel):
    id = models.BigAutoField(primary_key=True)
    account_number = models.IntegerField(verbose_name=_("Account Number"))
    title = models.CharField(verbose_name=_("Account Title"), max_length=50)
    account_type = models.CharField(verbose_name=_("Account Type"), max_length=1, choices=ACCOUNTTYPECHOICES)
    description = models.TextField(verbose_name=_("Description"), null=True, blank=True)
    is_open_reliabilities_account = models.BooleanField(verbose_name=_("Is The Open Liabilities Account"))
    is_open_interest_account = models.BooleanField(verbose_name=_("Is The Open Interests Account"))
    is_product_inventory_activa = models.BooleanField(verbose_name=_("Is a Product Inventory Account"))
    is_a_customer_payment_account = models.BooleanField(verbose_name=_("Is a Customer Payment Account"))

    def sum_of_all_bookings(self) -> Decimal:
        calculated_sum: Decimal = self.all_bookings(from_account=False) - self.all_bookings(from_account=True)
        if self.account_type == "E" or self.account_type == "L":
            calculated_sum = -calculated_sum
        return calculated_sum

    sum_of_all_bookings.short_description = _("Value")

    def sum_of_all_bookings_within_accounting_period(self, accounting_period: AccountingPeriod) -> Decimal:
        calculated_sum: Decimal = self.all_bookings_within_accounting_period(
            from_account=False, accounting_period=accounting_period
        ) - self.all_bookings_within_accounting_period(from_account=True, accounting_period=accounting_period)
        if self.account_type == "E" or self.account_type == "L":
            calculated_sum = -calculated_sum
        return calculated_sum

    def sum_of_all_bookings_before_accounting_period(self, current_accounting_period: AccountingPeriod) -> Decimal:
        try:
            accounting_periods = current_accounting_period.get_all_prior_accounting_periods()
        except AccountingPeriodNotFound:
            return Decimal(0)
        sum_of_all_bookings: Decimal = Decimal(0)
        for accounting_period in accounting_periods:
            sum_of_all_bookings += self.all_bookings_within_accounting_period(
                from_account=False, accounting_period=accounting_period
            ) - self.all_bookings_within_accounting_period(from_account=True, accounting_period=accounting_period)
        if self.account_type == "E" or self.account_type == "L":
            sum_of_all_bookings = -sum_of_all_bookings
        return sum_of_all_bookings

    def sum_of_all_bookings_through_now(self, current_accounting_period: AccountingPeriod) -> Decimal:
        within_accounting_period = self.sum_of_all_bookings_within_accounting_period(current_accounting_period)
        before_accounting_period = self.sum_of_all_bookings_before_accounting_period(current_accounting_period)
        return within_accounting_period + before_accounting_period

    def all_bookings(self, from_account: bool) -> Decimal:
        return self._sum(self._bookings(from_account))

    def all_bookings_within_accounting_period(
        self, from_account: bool, accounting_period: AccountingPeriod
    ) -> Decimal:
        return self._sum(self._bookings(from_account).filter(accounting_period=accounting_period.pk))

    def _bookings(self, from_account: bool) -> QuerySet:
        from koalixcrm.accounting.models import Booking

        side = "from_account" if from_account else "to_account"
        # By the workspace of the account, whatever the request is scoped to.
        return Booking._base_manager.filter(workspace=self.workspace_id, **{side: self.pk})

    @staticmethod
    def _sum(bookings: QuerySet) -> Decimal:
        return sum((booking.amount for booking in bookings), Decimal(0))

    def clean(self) -> None:
        super().clean()
        errors: list[str] = []
        if self.is_open_reliabilities_account:
            if self.account_type != "L":
                errors.append(_("The open liabilities account must be a liabities account"))
            elif Account._base_manager.filter(
                    workspace=self.workspace_id, is_open_reliabilities_account=True).exclude(pk=self.pk).exists():
                errors.append(_("There may only be one open liablities account in the system"))
        if self.is_open_interest_account and self.account_type != "A":
            errors.append(_("The open interests account must be an asset account"))
        if self.is_a_customer_payment_account and self.account_type != "A":
            errors.append(_("A customer payment account must be an asset account"))
        if self.is_product_inventory_activa and self.account_type != "A":
            errors.append(_("A product inventory account must be an asset account"))
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return str(self.account_number) + " " + self.title

    class Meta:
        app_label = "accounting"
        verbose_name = _("Account")
        verbose_name_plural = _("Account")
        ordering = ["account_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace"],
                condition=models.Q(is_open_interest_account=True),
                name="accounting_one_open_interest_account",
                violation_error_message=gettext_lazy("There may only be one open intrests account in the system"),
            ),
        ]


class OptionAccount(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ("account_number", "account_type", "title", "sum_of_all_bookings")
    list_display_links = ("account_number", "account_type", "title", "sum_of_all_bookings")
    fieldsets = (
        (
            _("Basic"),
            {
                "fields": (
                    "account_number",
                    "account_type",
                    "title",
                    "description",
                    "is_open_reliabilities_account",
                    "is_open_interest_account",
                    "is_product_inventory_activa",
                    "is_a_customer_payment_account",
                )
            },
        ),
    )
    save_as = True
