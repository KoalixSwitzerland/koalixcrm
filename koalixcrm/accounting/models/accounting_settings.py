# -*- coding: utf-8 -*-
from django.contrib import admin
from django.db import models
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel


class AccountingSettings(WorkspaceScopedModel):
    """What a workspace decides about its books. At most one row per workspace."""

    id = models.BigAutoField(primary_key=True)
    booking_currency = models.ForeignKey(
        "core.Currency",
        on_delete=models.PROTECT,
        verbose_name=_("Booking Currency"),
        related_name="+",
        help_text=gettext_lazy("Cannot be changed once a document, a payment or a refund is booked."),
    )

    class Meta:
        app_label = "accounting"
        verbose_name = _("Accounting settings")
        verbose_name_plural = _("Accounting settings")
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace"],
                name="accounting_one_settings_per_workspace",
                violation_error_message=gettext_lazy("This workspace already has its accounting settings."),
            ),
        ]

    def __str__(self) -> str:
        return _("Accounting settings") + ": " + str(self.booking_currency)


class OptionAccountingSettings(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ("id", "booking_currency")
    list_display_links = ("id", "booking_currency")
    fieldsets = ((_("Basics"), {"fields": ("booking_currency",)}),)
