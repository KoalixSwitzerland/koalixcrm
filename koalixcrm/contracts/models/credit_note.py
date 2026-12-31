# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from django.db import models
from django.utils.html import format_html
from django.utils.translation import gettext as _

from koalixcrm.contracts.models.commercial_document import CommercialDocument
from koalixcrm.core.const.status import *
from koalixcrm.core.exceptions import *
from koalixcrm.global_support_functions import limit_string_length

if TYPE_CHECKING:
    from django.http import HttpRequest


class CreditNote(CommercialDocument):
    corrects_invoice = models.ForeignKey(
        "Invoice",
        on_delete=models.PROTECT,
        verbose_name=_("Corrects Invoice"),
        null=True,
        blank=True,
    )
    status = models.CharField(max_length=1, choices=CREDITNOTESTATUS)
    issue_date = models.DateField(verbose_name=_("Issue Date"))
    reason = models.CharField(
        verbose_name=_("Reason"),
        max_length=200,
        blank=True,
        default="",
    )

    def link_to_credit_note(self) -> str:
        if self.id:
            return format_html(
                "<a href='/admin/contract_object_management/creditnote/{}' >{}</a>",
                str(self.id),
                limit_string_length(str(self.description), 30),
            )
        else:
            return "Not present"

    link_to_credit_note.short_description = _("Credit Note")

    def create_from_reference(self, calling_model: models.Model) -> None:
        from koalixcrm.contracts.models.invoice import Invoice

        self.create_commercial_document(calling_model)
        self.status = 'C'
        self.issue_date = date.today()
        if isinstance(calling_model, Invoice):
            self.corrects_invoice = calling_model
        template_set = self.contract.default_template_set
        self.template_set = template_set.credit_note_template if template_set else None
        self.save()
        self.attach_commercial_document_positions(calling_model)
        self.attach_text_paragraphs()

    def register_credit_note_in_accounting(self, request: HttpRequest) -> None:
        """A booking can only refer to an invoice, so a booked credit note could not
        be recognised again and nothing would keep it from being booked twice."""
        raise BookingNotPossible(_("A credit note cannot be booked automatically yet, because a booking can "
                                   "only refer to an invoice. Book it by hand."))

    def __str__(self) -> str:
        return (
            _("Credit Note")
            + ": "
            + str(self.id)
            + " "
            + _("from Contract")
            + ": "
            + str(self.contract.id)
        )

    class Meta:
        app_label = "contract_object_management"
        db_table = "crm_creditnote"
        verbose_name = _('Credit Note')
        verbose_name_plural = _('Credit Notes')
