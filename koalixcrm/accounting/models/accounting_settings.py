# -*- coding: utf-8 -*-
from typing import Any

from django.contrib import admin
from django.db import models, transaction
from django.http import HttpRequest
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

    def save(self, *args: Any, **kwargs: Any) -> None:
        # The lock of the booking currency asks and writes in one transaction.
        with transaction.atomic():
            super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        # Django deletes without a savepoint; a refusal would break the surrounding transaction.
        with transaction.atomic():
            return super().delete(*args, **kwargs)

    def is_fixed(self) -> bool:
        """Whether a booked document, payment or refund holds the currency."""
        from koalixcrm.accounting.document_booking import has_booked_documents

        return self.pk is not None and has_booked_documents(self.workspace_id)

    def __str__(self) -> str:
        return _("Accounting settings") + ": " + str(self.booking_currency)


class OptionAccountingSettings(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ("id", "booking_currency")
    list_display_links = ("id", "booking_currency")
    fieldsets = ((_("Basics"), {"fields": ("booking_currency",)}),)

    def get_readonly_fields(self, request: HttpRequest, obj: AccountingSettings | None = None) -> tuple:
        return ("booking_currency",) if obj is not None and obj.is_fixed() else ()

    def has_delete_permission(self, request: HttpRequest, obj: AccountingSettings | None = None) -> bool:
        if obj is not None and obj.is_fixed():
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs: Any, request: HttpRequest) -> tuple:
        deleted, counts, rights_needed, protected = super().get_deleted_objects(objs, request)
        protected = [*protected, *(str(row) for row in objs if row.is_fixed())]
        return deleted, counts, rights_needed, protected
