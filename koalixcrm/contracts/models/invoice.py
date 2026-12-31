# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date, timedelta

from django.db import models
from django.utils.html import format_html
from django.utils.translation import gettext as _

from koalixcrm.contracts.models.commercial_document import CommercialDocument
from koalixcrm.core.const.status import *
from koalixcrm.core.exceptions import *
from koalixcrm.global_support_functions import limit_string_length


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

    def __str__(self) -> str:
        return _("Invoice") + ": " + str(self.id) + " " + _("from Contract") + ": " + str(self.contract.id)

    class Meta:
        app_label = "contract_object_management"
        db_table = "crm_invoice"
        verbose_name = _('Invoice')
        verbose_name_plural = _('Invoices')
