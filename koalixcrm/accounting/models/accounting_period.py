# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib import admin, messages
from django.db import models
from django.db.models import QuerySet
from django.utils.translation import gettext as _

from koalixcrm.accounting.exceptions import AccountingPeriodNotFound
from koalixcrm.accounting.models.account import Account
from koalixcrm.accounting.models.booking import InlineBookings
from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel
from koalixcrm.core.pdf_export_messages import pdf_export_queued_message
from koalixcrm.core.report_access import report_permissions

if TYPE_CHECKING:
    from django.http import HttpRequest

    from koalixcrm.core.models.workspace import Workspace


class AccountingPeriod(WorkspaceScopedModel):
    """Accounting period represents the equivalent of the business logic element of a fiscal year
    the accounting period is referred in the booking and is used as a supporting object to generate
    balance sheets and profit/loss statements"""

    id = models.BigAutoField(primary_key=True)
    title = models.CharField(max_length=200, verbose_name=_("Title"))  # For example "Year 2009", "1st Quarter 2009"
    begin = models.DateField(verbose_name=_("Begin"))
    end = models.DateField(verbose_name=_("End"))
    template_set_balance_sheet = models.ForeignKey(
        "djangoUserExtension.DocumentTemplate",
        on_delete=models.PROTECT,
        verbose_name=_("Referred template for balance sheet"),
        related_name="db_balancesheet_template_set",
        null=True,
        blank=True,
    )
    template_profit_loss_statement = models.ForeignKey(
        "djangoUserExtension.DocumentTemplate",
        on_delete=models.PROTECT,
        verbose_name=_("Referred template for profit, loss statement"),
        related_name="db_profit_loss_statement_template_set",
        null=True,
        blank=True,
    )

    def overall_earnings(self) -> Decimal:
        return sum((account.sum_of_all_bookings_within_accounting_period(self)
                    for account in self._accounts_of_type("E")), Decimal(0))

    def overall_spendings(self) -> Decimal:
        return sum((account.sum_of_all_bookings_within_accounting_period(self)
                    for account in self._accounts_of_type("S")), Decimal(0))

    def overall_assets(self) -> Decimal:
        return sum((account.sum_of_all_bookings_through_now(self)
                    for account in self._accounts_of_type("A")), Decimal(0))

    def overall_liabilities(self) -> Decimal:
        return sum((account.sum_of_all_bookings_through_now(self)
                    for account in self._accounts_of_type("L")), Decimal(0))

    def _accounts_of_type(self, account_type: str) -> QuerySet[Account]:
        return Account._base_manager.filter(workspace=self.workspace_id, account_type=account_type)

    @staticmethod
    def get_current_valid_accounting_period(workspace: Workspace) -> AccountingPeriod:
        """The accounting period of ``workspace`` that covers today.

        Raises:
          AccountingPeriodNotFound when there is none"""
        period = AccountingPeriod._base_manager.filter(
            workspace=workspace, begin__lte=date.today(), end__gte=date.today()).order_by("pk").first()
        if period is None:
            raise AccountingPeriodNotFound("The accounting period was not found")
        return period

    def get_all_prior_accounting_periods(self) -> list[AccountingPeriod]:
        """The periods of the same workspace that end before this one begins.

        Raises:
          AccountingPeriodNotFound when there is none"""
        accounting_periods = list(AccountingPeriod._base_manager.filter(
            workspace=self.workspace_id, end__lt=self.begin))
        if not accounting_periods:
            raise AccountingPeriodNotFound("Accounting Period does not exist")
        return accounting_periods

    def __str__(self) -> str:
        return self.title

        # TODO: def createNewAccountingPeriod() Neues Geschäftsjahr erstellen

    class Meta:
        app_label = "accounting"
        verbose_name = _("Accounting Period")
        verbose_name_plural = _("Accounting Periods")


class AccountingPeriodForm(forms.ModelForm):
    """AccountingPeriodForm is used to overwrite the clean method of the
    original form and to add an additional check to the model"""

    class Meta:
        model = AccountingPeriod
        fields = "__all__"

    def clean(self) -> dict[str, Any]:
        super().clean()
        errors: list[str] = []
        try:
            if self.cleaned_data["begin"] > self.cleaned_data["end"]:
                errors.append(_("The begin date cannot be later than the end date."))
        except KeyError:
            errors.append(_("The begin and the end date may not be empty"))
        if errors:
            raise forms.ValidationError(errors)
        return self.cleaned_data


class OptionAccountingPeriod(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ("title", "begin", "end", "template_set_balance_sheet", "template_profit_loss_statement")
    list_display_links = ("title", "begin", "end", "template_set_balance_sheet", "template_profit_loss_statement")
    fieldsets = (
        (
            _("Basics"),
            {"fields": ("title", "begin", "end", "template_set_balance_sheet", "template_profit_loss_statement")},
        ),
    )
    inlines = [
        InlineBookings,
    ]
    save_as = True

    form = AccountingPeriodForm

    def save_formset(self, request: HttpRequest, form: Any, formset: Any, change: bool) -> None:
        instances = formset.save(commit=False)
        for instance in instances:
            if change:
                instance.last_modified_by = request.user
            else:
                instance.last_modified_by = request.user
                instance.staff = request.user
            instance.save()

    def _enqueue_async_pdf(
        self,
        request: HttpRequest,
        queryset: QuerySet[AccountingPeriod],
        template_attr: str,
        label: str,
    ) -> None:
        """Enqueue a PDFExportProcess per selected period for the given report
        (balance sheet or profit/loss statement). The Java pdf-export-service
        picks the message up from SQS and renders the PDF asynchronously —
        watch the PDF Export Processes admin for status / result URL.
        """
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess

        queued = 0
        # No `or Workspace.objects.first()` fallback: attributing an export to
        # whichever tenant happens to sort first is a wrong answer, not a
        # lenient one (REQ-0028 AC-10).
        workspace = getattr(request, "active_workspace", None)
        if workspace is None:
            self.message_user(
                request,
                _("No active workspace — switch to a workspace before exporting."),
                level=messages.ERROR,
            )
            return
        for obj in queryset:
            template = getattr(obj, template_attr)
            if not template:
                self.message_user(
                    request,
                    _("Template missing for %(label)s on %(period)s") % {"label": label, "period": obj},
                    level=messages.ERROR,
                )
                continue
            PDFExportProcess.objects.create(
                workspace=workspace,
                source_model=obj.__class__.__name__,
                source_id=obj.id,
                template_set=template,
                triggered_by=request.user,
            )
            queued += 1
        if queued:
            self.message_user(
                request,
                pdf_export_queued_message(queued, label),
                level=messages.SUCCESS,
            )

    @requires(lambda admin_: report_permissions(admin_.model))
    def create_pdf_of_balance_sheet(self, request: HttpRequest, queryset: QuerySet[AccountingPeriod]) -> None:
        self._enqueue_async_pdf(request, queryset, "template_set_balance_sheet", _("Balance Sheet"))

    create_pdf_of_balance_sheet.short_description = _("Create PDF of Balance Sheet")

    @requires(lambda admin_: report_permissions(admin_.model))
    def create_pdf_of_profit_loss_statement(self, request: HttpRequest, queryset: QuerySet[AccountingPeriod]) -> None:
        self._enqueue_async_pdf(request, queryset, "template_profit_loss_statement", _("Profit/Loss Statement"))

    create_pdf_of_profit_loss_statement.short_description = _("Create PDF of Profit Loss Statement Sheet")

    actions = ["create_pdf_of_balance_sheet", "create_pdf_of_profit_loss_statement"]
