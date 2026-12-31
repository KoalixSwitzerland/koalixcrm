# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import TYPE_CHECKING

from django.apps import apps
from django.contrib import admin, messages
from django.utils.translation import gettext as _

from koalixcrm.contracts.admin.commercial_document_admin import OptionCommercialDocument
from koalixcrm.contracts.models.credit_note import CreditNote
from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.exceptions import BookingNotPossible

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from django.http import HttpRequest


class OptionCreditNote(OptionCommercialDocument):
    list_display = OptionCommercialDocument.list_display + (
        "issue_date",
        "status",
    )
    list_filter = OptionCommercialDocument.list_filter + ("status",)
    ordering = OptionCommercialDocument.ordering
    search_fields = OptionCommercialDocument.search_fields
    fieldsets = OptionCommercialDocument.fieldsets + (
        (_("Credit Note specific"), {"fields": ("corrects_invoice", "status", "issue_date", "reason")}),
    )

    @requires('accounting.add_booking')
    def register_credit_note_in_accounting(self, request: HttpRequest, queryset: QuerySet[CreditNote]) -> None:
        for credit_note in queryset:
            try:
                credit_note.register_credit_note_in_accounting(request)
            except BookingNotPossible as error:
                self.message_user(
                    request, f"Did not register Credit Note {credit_note.pk} in Accounting: {error}",
                    level=messages.ERROR)

    register_credit_note_in_accounting.short_description = _("Register Credit Note in Accounting")

    save_as = OptionCommercialDocument.save_as
    inlines = OptionCommercialDocument.inlines

    actions = ["create_pdf_async"]
    if apps.is_installed("koalixcrm.accounting"):
        actions = actions + ["register_credit_note_in_accounting"]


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
