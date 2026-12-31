# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import TYPE_CHECKING

from django.contrib import admin
from django.utils.translation import gettext as _

from koalixcrm.contracts.admin.commercial_document_admin import OptionCommercialDocument
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.plugin import *

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from django.http import HttpRequest, HttpResponse, HttpResponseRedirect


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
