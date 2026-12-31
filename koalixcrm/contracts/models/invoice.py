# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import models, transaction
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext as _

from koalixcrm.contracts.models.commercial_document import CommercialDocument
from koalixcrm.contracts.models.commercial_document_position import (
    CommercialDocumentPosition,
)
from koalixcrm.core.const.status import *
from koalixcrm.core.exceptions import *
from koalixcrm.global_support_functions import limit_string_length

if TYPE_CHECKING:
    from django.http import HttpRequest

    from koalixcrm.accounting.models.account import Account


class Invoice(CommercialDocument):
    payable_until = models.DateField(verbose_name=_("To pay until"))
    payment_bank_reference = models.CharField(verbose_name=_("Payment Bank Reference"), max_length=100, blank=True,
                                              null=True)
    status = models.CharField(max_length=1, choices=INVOICESTATUS)

    def link_to_invoice(self) -> str:
        if self.id:
            return format_html("<a href='/admin/contract_object_management/invoice/{}' >{}</a>",
                               str(self.id),
                               limit_string_length(str(self.description), 30))
        else:
            return "Not present"
    link_to_invoice.short_description = _("Invoice")

    def create_from_reference(self, calling_model: models.Model) -> None:
        self.create_commercial_document(calling_model)
        self.status = 'C'
        cycle = self.required_billing_cycle()
        self.payable_until = date.today() + timedelta(days=cycle.time_to_payment_date)
        self.date_of_creation = date.today().__str__()
        self.template_set = self.contract.get_template_set(self)
        self.save()
        self.attach_commercial_document_positions(calling_model)
        self.attach_text_paragraphs()

    def register_invoice_in_accounting(self, request: HttpRequest) -> None:
        """Books the invoice total from the profit accounts of its products to the
        open interest account. Everything is checked before the first booking.

        Raises:
            AccountingPeriodNotFound, IncompleteInvoice, OpenInterestAccountMissing,
            InvoiceAlreadyRegistered, BookingNotPossible"""
        from koalixcrm import accounting  # local import: accounting is an optional plugin
        period = accounting.models.AccountingPeriod.get_current_valid_accounting_period(self.workspace)
        if not self.is_complete_with_price():
            raise IncompleteInvoice(_("Complete invoice and run price recalculation. Price may not be Zero"))
        with transaction.atomic():
            # Two requests at once would both pass the duplicate check.
            type(self)._base_manager.select_for_update().get(pk=self.pk)
            open_interest_account = self._open_interest_account()
            # A payment also refers to the invoice, but it does not go to open interest.
            if accounting.models.Booking._base_manager.filter(booking_reference=self, entry_kind="document").exists():
                raise InvoiceAlreadyRegistered("The invoice is already registered")
            if self.last_calculated_tax:
                raise BookingNotPossible(_("The invoice contains tax, and booking tax is not supported yet. "
                                           "Book this invoice by hand."))
            for profit_account, amount in self._amounts_per_profit_account().items():
                self._book(request, period, profit_account, open_interest_account, amount, "document")

    def register_payment_in_accounting(
        self, request: HttpRequest, amount: Decimal, payment_account: Account
    ) -> None:
        from koalixcrm import accounting  # local import: accounting is an optional plugin
        period = accounting.models.AccountingPeriod.get_current_valid_accounting_period(self.workspace)
        self._book(request, period, self._open_interest_account(), payment_account, amount, "payment")

    def _open_interest_account(self) -> Account:
        from koalixcrm import accounting  # local import: accounting is an optional plugin
        account = accounting.models.Account._base_manager.filter(
            workspace=self.workspace_id, is_open_interest_account=True).first()
        if account is None:
            raise OpenInterestAccountMissing(_("Please specify one open interest account in the accounting"))
        return account

    def _amounts_per_profit_account(self) -> dict[Account, Decimal]:
        amounts: dict[Account, Decimal] = {}
        for position in CommercialDocumentPosition.objects.filter(commercial_document=self.id):
            assignment = getattr(position.product_type, 'product_category_assignment', None)
            if assignment is None or assignment.workspace_id != self.workspace_id:
                amounts.clear()
                break
            account = assignment.category.profit_account
            amounts[account] = amounts.get(account, Decimal(0)) + (position.last_calculated_price or Decimal(0))
        if not amounts:
            raise BookingNotPossible(_("Every position needs a product with an accounting product category."))
        if len(amounts) == 1:
            # The total includes the discount and the rounding of the whole invoice.
            return dict.fromkeys(amounts, self.last_calculated_price)
        if sum(amounts.values()) != self.last_calculated_price:
            raise BookingNotPossible(_("The positions and the total of the invoice differ, so the amount per "
                                       "profit account is not defined. Book this invoice by hand."))
        return amounts

    def _book(self, request: HttpRequest, period: Any, from_account: Account, to_account: Account,
              amount: Decimal, entry_kind: str) -> None:
        from koalixcrm import accounting  # local import: accounting is an optional plugin
        accounting.models.Booking.objects.create(
            from_account=from_account,
            to_account=to_account,
            amount=amount,
            booking_reference=self,
            entry_kind=entry_kind,
            workspace_id=self.workspace_id,
            booking_date=timezone.now(),
            accounting_period=period,
            staff=request.user,
            last_modified_by=request.user,
        )

    def __str__(self) -> str:
        return _("Invoice") + ": " + str(self.id) + " " + _("from Contract") + ": " + str(self.contract.id)

    class Meta:
        app_label = "contract_object_management"
        db_table = "crm_invoice"
        verbose_name = _('Invoice')
        verbose_name_plural = _('Invoices')
