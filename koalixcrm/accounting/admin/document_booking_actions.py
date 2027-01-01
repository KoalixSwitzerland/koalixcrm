# -*- coding: utf-8 -*-
"""The booking actions the accounting app adds to the admins of invoices and credit notes."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Callable

from django import forms
from django.contrib import messages
from django.contrib.admin import helpers
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from koalixcrm.accounting import document_booking
from koalixcrm.contracts.admin.credit_note_admin import OptionCreditNote
from koalixcrm.contracts.admin.invoice_admin import OptionInvoice
from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.exceptions import BookingNotPossible


class MoneyForm(forms.Form):
    payment_amount = forms.DecimalField(min_value=Decimal("0.01"), max_digits=20, decimal_places=2)
    payment_account = forms.ModelChoiceField(queryset=None)

    def __init__(self, *args: Any, workspace_id: int, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["payment_account"].queryset = document_booking.payment_accounts(workspace_id)


def _book_each(model_admin: Any, request: Any, documents: Any, what: str, book: Callable) -> bool:
    """Books every document and reports those that cannot be booked."""
    all_booked = True
    for document in documents:
        try:
            book(document)
        except BookingNotPossible as error:
            all_booked = False
            model_admin.message_user(
                request, _("Did not register %(what)s %(id)s in Accounting: %(reason)s")
                % {"what": what, "id": document.pk, "reason": error}, level=messages.ERROR)
    return all_booked


def _ask_and_book(model_admin: Any, request: Any, queryset: Any, action: str, what: str, book: Callable) -> Any:
    """The two steps of a payment or refund: the form, then the booking."""
    if queryset.count() != 1:
        model_admin.message_user(request, _("Select one %(what)s at a time.") % {"what": what}, level=messages.ERROR)
        return None
    workspace_id = queryset.get().workspace_id
    form = MoneyForm(workspace_id=workspace_id)
    if request.POST.get("post"):
        if "cancel" in request.POST:
            model_admin.message_user(request, _("Canceled the registration in the accounting"), level=messages.ERROR)
            return None
        form = MoneyForm(request.POST, workspace_id=workspace_id)
        if form.is_valid():
            amount, account = form.cleaned_data["payment_amount"], form.cleaned_data["payment_account"]
            if _book_each(model_admin, request, queryset, what,
                          lambda document: book(document, amount, account, request.user)):
                model_admin.message_user(request, _("Successfully registered in the Accounting"))
            return HttpResponseRedirect(request.get_full_path())
    context = {"action_checkbox_name": helpers.ACTION_CHECKBOX_NAME, "queryset": queryset, "form": form,
               "action": action}
    return render(request, "accounting/admin/register_money.html", context)


@requires("accounting.add_booking")
def register_invoice_in_accounting(model_admin: Any, request: Any, queryset: Any) -> None:
    if _book_each(model_admin, request, queryset, _("Invoice"),
                  lambda invoice: document_booking.book_invoice(invoice, request.user)):
        model_admin.message_user(request, _("Successfully registered Invoice in the Accounting"))


@requires("accounting.add_booking")
def register_payment_in_accounting(model_admin: Any, request: Any, queryset: Any) -> Any:
    return _ask_and_book(model_admin, request, queryset, "register_payment_in_accounting", _("Invoice"),
                         document_booking.register_payment)


@requires("accounting.add_booking", "contract_object_management.change_creditnote")
def register_credit_note_in_accounting(model_admin: Any, request: Any, queryset: Any) -> None:
    if _book_each(model_admin, request, queryset, _("Credit Note"),
                  lambda credit_note: document_booking.book_credit_note(credit_note, request.user)):
        model_admin.message_user(request, _("Successfully registered Credit Note in the Accounting"))


@requires("accounting.add_booking")
def register_refund_in_accounting(model_admin: Any, request: Any, queryset: Any) -> Any:
    return _ask_and_book(model_admin, request, queryset, "register_refund_in_accounting", _("Credit Note"),
                         document_booking.register_refund)


register_invoice_in_accounting.short_description = gettext_lazy("Register Invoice in Accounting")
register_payment_in_accounting.short_description = gettext_lazy("Register Payment in Accounting")
register_credit_note_in_accounting.short_description = gettext_lazy("Register Credit Note in Accounting")
register_refund_in_accounting.short_description = gettext_lazy("Register Refund in Accounting")


def add_booking_actions() -> None:
    """Added to the classes, so that it does not matter whether they are registered yet."""
    for admin_class, actions in (
        (OptionInvoice, (register_invoice_in_accounting, register_payment_in_accounting)),
        (OptionCreditNote, (register_credit_note_in_accounting, register_refund_in_accounting)),
    ):
        admin_class.actions = [*admin_class.actions, *(a for a in actions if a not in admin_class.actions)]
