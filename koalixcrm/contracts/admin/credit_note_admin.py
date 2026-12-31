# -*- coding: utf-8 -*-
from __future__ import annotations

from django.contrib import admin
from django.utils.translation import gettext as _

from koalixcrm.contracts.admin.commercial_document_admin import OptionCommercialDocument
from koalixcrm.contracts.models.credit_note import CreditNote


class OptionCreditNote(OptionCommercialDocument):
    list_display = OptionCommercialDocument.list_display + (
        "issue_date",
        "status",
    )
    list_filter = OptionCommercialDocument.list_filter + ("status",)
    ordering = OptionCommercialDocument.ordering
    search_fields = OptionCommercialDocument.search_fields
    locked_fields = OptionCommercialDocument.locked_fields + ("corrects_invoice", "issue_date")
    fieldsets = OptionCommercialDocument.fieldsets + (
        (_("Credit Note specific"), {"fields": ("corrects_invoice", "status", "issue_date", "reason")}),
    )

    save_as = OptionCommercialDocument.save_as
    inlines = OptionCommercialDocument.inlines

    actions = ["create_pdf_async"]

class InlineCreditNote(admin.TabularInline):
    model = CreditNote
    classes = ["collapse"]
    show_change_link = True
    can_delete = True
    extra = 1
    readonly_fields = (
        "link_to_credit_note",
        "contract",
        "party",
        "issue_date",
        "status",
        "last_pricing_date",
        "last_calculated_price",
        "last_calculated_tax",
    )
    fieldsets = (
        (
            _("Credit Note"),
            {
                "fields": (
                    "link_to_credit_note",
                    "contract",
                    "party",
                    "issue_date",
                    "status",
                    "last_pricing_date",
                    "last_calculated_price",
                    "last_calculated_tax",
                )
            },
        ),
    )

    allow_add = False
