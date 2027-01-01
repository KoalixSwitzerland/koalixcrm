# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.contrib import admin
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.utils.translation import gettext as _

from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel

if TYPE_CHECKING:
    from django.forms import ModelForm
    from django.http import HttpRequest


class Booking(WorkspaceScopedModel):
    #: What a booking with a document reference books. Set by the server only.
    DOCUMENT, PAYMENT, REFUND = "document", "payment", "refund"
    ENTRY_KINDS = ((DOCUMENT, _("Document")), (PAYMENT, _("Payment")), (REFUND, _("Refund")))

    id = models.BigAutoField(primary_key=True)
    from_account = models.ForeignKey(
        "Account", on_delete=models.PROTECT, verbose_name=_("From Account"), related_name="db_booking_fromaccount"
    )
    to_account = models.ForeignKey(
        "Account", on_delete=models.PROTECT, verbose_name=_("To Account"), related_name="db_booking_toaccount"
    )
    amount = models.DecimalField(max_digits=20, decimal_places=2, verbose_name=_("Amount"),
                                 validators=[MinValueValidator(Decimal("0.01"))])
    description = models.CharField(verbose_name=_("Description"), max_length=120, null=True, blank=True)
    booking_reference = models.ForeignKey(
        "contract_object_management.Invoice",
        on_delete=models.PROTECT,
        verbose_name=_("Booking Reference"),
        null=True,
        blank=True,
    )
    credit_note_reference = models.ForeignKey(
        "contract_object_management.CreditNote",
        on_delete=models.PROTECT,
        verbose_name=_("Credit Note Reference"),
        null=True,
        blank=True,
        editable=False,
    )
    entry_kind = models.CharField(
        max_length=10, choices=ENTRY_KINDS, blank=True, default="", editable=False, verbose_name=_("Entry kind")
    )
    tax = models.ForeignKey(
        "core.Tax",
        on_delete=models.PROTECT,
        verbose_name=_("Tax rate"),
        related_name="+",
        null=True,
        blank=True,
        editable=False,
    )
    booking_date = models.DateTimeField(verbose_name=_("Booking at"))
    accounting_period = models.ForeignKey(
        "AccountingPeriod", on_delete=models.PROTECT, verbose_name=_("AccountingPeriod")
    )
    staff = models.ForeignKey(
        "auth.User",
        on_delete=models.PROTECT,
        limit_choices_to={"is_staff": True},
        blank=True,
        verbose_name=_("Reference Staff"),
        related_name="db_booking_refstaff",
    )
    date_of_creation = models.DateTimeField(verbose_name=_("Created at"), auto_now=True)
    last_modification = models.DateTimeField(verbose_name=_("Last modified"), auto_now_add=True)
    last_modified_by = models.ForeignKey(
        "auth.User",
        on_delete=models.PROTECT,
        limit_choices_to={"is_staff": True},
        blank=True,
        verbose_name=_("Last modified by"),
        related_name="db_booking_lstmodified",
    )

    def save(self, *args: Any, **kwargs: Any) -> None:
        # The lock of bookings of documents asks and writes in one transaction.
        with transaction.atomic():
            super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        # Django deletes without a savepoint; a refusal would break the surrounding transaction.
        with transaction.atomic():
            return super().delete(*args, **kwargs)

    def is_of_a_document(self) -> bool:
        return self.booking_reference_id is not None or self.credit_note_reference_id is not None

    def booking_date_only(self) -> date:
        return self.booking_date.date()

    booking_date_only.short_description = _("Date")

    def __str__(self) -> str:
        return f"{self.from_account} {self.to_account} {self.amount}"

    class Meta:
        app_label = "accounting"
        verbose_name = _("Booking")
        verbose_name_plural = _("Bookings")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(booking_reference__isnull=True) | models.Q(credit_note_reference__isnull=True),
                name="accounting_booking_one_document",
            ),
        ]


class OptionBooking(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ("from_account", "to_account", "amount", "tax", "booking_date_only", "staff")
    list_select_related = ("from_account", "to_account", "tax", "staff")
    fieldsets = (
        (
            _("Basic"),
            {
                "fields": (
                    "from_account",
                    "to_account",
                    "amount",
                    "booking_date",
                    "staff",
                    "description",
                    "booking_reference",
                    "credit_note_reference",
                    "entry_kind",
                    "tax",
                    "accounting_period",
                )
            },
        ),
    )
    # Only the booking of a document, a payment or a refund sets the reference.
    readonly_fields = ("booking_reference", "credit_note_reference", "entry_kind", "tax")
    save_as = True

    def has_change_permission(self, request: HttpRequest, obj: Booking | None = None) -> bool:
        if obj is not None and obj.is_of_a_document():
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Booking | None = None) -> bool:
        if obj is not None and obj.is_of_a_document():
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs: Any, request: HttpRequest) -> tuple:
        deleted, counts, rights_needed, protected = super().get_deleted_objects(objs, request)
        protected = [*protected, *(str(booking) for booking in objs if booking.is_of_a_document())]
        return deleted, counts, rights_needed, protected

    def save_model(self, request: HttpRequest, obj: Booking, form: ModelForm, change: bool) -> None:
        if change:
            obj.last_modified_by = request.user
        else:
            obj.last_modified_by = request.user
            obj.staff = request.user
        super().save_model(request, obj, form, change)


class InlineBookings(admin.TabularInline):
    """The bookings of a period, to look at."""

    model = Booking
    extra = 0
    classes = ["collapse"]
    fieldsets = (
        (
            "Basics",
            {
                "fields": (
                    "from_account",
                    "to_account",
                    "description",
                    "amount",
                    "booking_date",
                    "staff",
                    "booking_reference",
                    "credit_note_reference",
                    "entry_kind",
                    "tax",
                )
            },
        ),
    )
    readonly_fields = ("credit_note_reference", "entry_kind", "tax")
    allow_add = False

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False
