# -*- coding: utf-8 -*-
from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django import forms
from django.apps import apps
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.template.context_processors import csrf
from django.utils.translation import gettext as _

from koalixcrm.contracts.admin.commercial_document_admin import OptionCommercialDocument
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.exceptions import (
    AccountingPeriodNotFound,
    BookingNotPossible,
    IncompleteInvoice,
    InvoiceAlreadyRegistered,
    OpenInterestAccountMissing,
)
from koalixcrm.plugin import *

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from django.http import HttpRequest, HttpResponse


BOOKING_ERRORS = (
    AccountingPeriodNotFound,
    BookingNotPossible,
    IncompleteInvoice,
    InvoiceAlreadyRegistered,
    OpenInterestAccountMissing,
)


def _activa_account_queryset(workspace_id: int) -> Any:
    """The accounting.Account rows of type 'A' (activa) of a workspace.

    Returns an empty queryset when the accounting app is not installed, so
    the PaymentForm stays constructible in a WFS deployment."""
    if not apps.is_installed("koalixcrm.accounting"):
        return ()
    account_model = apps.get_model("accounting", "Account")
    # A payment moves the amount out of the open interest account, not into it.
    return account_model.objects.filter(
        workspace=workspace_id, account_type="A", is_open_interest_account=False)


def _book_each(model_admin: Any, request: Any, documents: Any, what: str, book: Any) -> bool:
    """Books every document and reports those that cannot be booked."""
    all_booked = True
    for document in documents:
        try:
            book(document)
        except BOOKING_ERRORS as error:
            all_booked = False
            model_admin.message_user(
                request, f"Did not register {what} {document.pk} in Accounting: {error}", level=messages.ERROR)
    return all_booked


class OptionInvoice(OptionCommercialDocument):
    list_display = OptionCommercialDocument.list_display + (
        "payable_until",
        "status",
    )
    list_filter = OptionCommercialDocument.list_filter + ("status",)
    ordering = OptionCommercialDocument.ordering
    search_fields = OptionCommercialDocument.search_fields
    fieldsets = OptionCommercialDocument.fieldsets + (
        (_("Invoice specific"), {"fields": ("payable_until", "status", "payment_bank_reference")}),
    )

    class PaymentForm(forms.Form):
        payment_amount = forms.DecimalField(min_value=Decimal("0.01"), max_digits=20, decimal_places=2)
        payment_account = forms.ModelChoiceField(queryset=None)

        def __init__(self, *args: Any, workspace_id: int, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.fields["payment_account"].queryset = _activa_account_queryset(workspace_id)

    @requires('accounting.add_booking')
    def register_invoice_in_accounting(self, request: HttpRequest, queryset: QuerySet[Invoice]) -> None:
        if _book_each(self, request, queryset, "Invoice",
                      lambda invoice: invoice.register_invoice_in_accounting(request)):
            self.message_user(request, _("Successfully registered Invoice in the Accounting"))

    register_invoice_in_accounting.short_description = _("Register Invoice in Accounting")

    @requires('accounting.add_booking')
    def register_payment_in_accounting(
        self, request: HttpRequest, queryset: QuerySet[Invoice]
    ) -> HttpResponse | HttpResponseRedirect | None:
        if queryset.count() != 1:
            self.message_user(request, _("Register the payment of one invoice at a time."), level=messages.ERROR)
            return None
        workspace_id = queryset.get().workspace_id
        form = self.PaymentForm(workspace_id=workspace_id)
        if request.POST.get("post"):
            if "cancel" in request.POST:
                self.message_user(
                    request, _("Canceled registration of payment in the accounting"), level=messages.ERROR
                )
                return None
            form = self.PaymentForm(request.POST, workspace_id=workspace_id)
            if form.is_valid():
                payment_amount = form.cleaned_data["payment_amount"]
                payment_account = form.cleaned_data["payment_account"]
                if _book_each(self, request, queryset, "Payment of Invoice",
                              lambda invoice: invoice.register_payment_in_accounting(
                                  request, payment_amount, payment_account)):
                    self.message_user(request, _("Successfully registered Payment in the Accounting"))
                return HttpResponseRedirect(request.get_full_path())
        c = {"action_checkbox_name": helpers.ACTION_CHECKBOX_NAME, "queryset": queryset, "form": form}
        c.update(csrf(request))
        return render(request, "crm/admin/register_payment.html", c)

    register_payment_in_accounting.short_description = _("Register Payment in Accounting")

    @requires('contract_object_management.add_creditnote')
    def create_credit_note_from_invoice(
        self, request: HttpRequest, queryset: QuerySet[Invoice]
    ) -> HttpResponse | HttpResponseRedirect | None:
        import koalixcrm.contracts.models.credit_note
        from koalixcrm.contracts.views.newdocument import CreateNewDocumentView

        for obj in queryset:
            response = CreateNewDocumentView.create_new_document(
                self,
                request,
                obj,
                koalixcrm.contracts.models.credit_note.CreditNote,
                ("/admin/contract_object_management/" + obj.__class__.__name__.lower() + "/"),
            )
            return response

    create_credit_note_from_invoice.short_description = _("Create Credit Note from Invoice")

    save_as = OptionCommercialDocument.save_as
    inlines = OptionCommercialDocument.inlines

    actions = [
        "create_sales_order",
        "create_quotation",
        "create_invoice",
        "create_despatch_advice",
        "create_purchase_order",
        "create_payment_reminder",
        "create_pdf_async",
        "create_credit_note_from_invoice",
    ]
    if apps.is_installed("koalixcrm.accounting"):
        actions = actions + ["register_invoice_in_accounting", "register_payment_in_accounting"]

    pluginProcessor = PluginProcessor()
    actions.extend(pluginProcessor.getPluginAdditions("invoiceActions"))
    inlines.extend(pluginProcessor.getPluginAdditions("invoiceInlines"))


class InlineInvoice(admin.TabularInline):
    model = Invoice
    classes = ["collapse"]
    show_change_link = True
    can_delete = True
    extra = 1
    readonly_fields = (
        "link_to_invoice",
        "contract",
        "party",
        "payable_until",
        "status",
        "last_pricing_date",
        "last_calculated_price",
        "last_calculated_tax",
    )
    fieldsets = (
        (
            _("Invoice"),
            {
                "fields": (
                    "link_to_invoice",
                    "contract",
                    "party",
                    "payable_until",
                    "status",
                    "last_pricing_date",
                    "last_calculated_price",
                    "last_calculated_tax",
                )
            },
        ),
    )

    allow_add = False
