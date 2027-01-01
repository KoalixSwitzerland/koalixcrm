# -*- coding: utf-8 -*-
"""What the books no longer change, on every way through the ORM."""
from __future__ import annotations

from typing import Any

from django.db.models import F
from django.db.models.signals import pre_delete, pre_save
from django.dispatch import receiver
from django.utils.translation import gettext as _

from koalixcrm.accounting.document_booking import has_booked_documents, tax_is_booked
from koalixcrm.accounting.models import AccountingSettings, Booking
from koalixcrm.core.exceptions import RecordLocked
from koalixcrm.core.models.tax import Tax


@receiver(pre_save, sender=Booking)
@receiver(pre_delete, sender=Booking)
def lock_bookings_of_documents(sender: type, instance: Booking, raw: bool = False, **kwargs: Any) -> None:
    if raw or instance.pk is None:
        return
    stored = Booking._base_manager.filter(pk=instance.pk).values_list(
        "booking_reference", "credit_note_reference").first()
    if stored and any(stored):
        raise RecordLocked(_("A booking of a document cannot be changed or deleted."))


@receiver(pre_save, sender=AccountingSettings)
@receiver(pre_delete, sender=AccountingSettings)
def lock_booking_currency(
    sender: type, instance: AccountingSettings, signal: Any, raw: bool = False, **kwargs: Any
) -> None:
    if raw or instance.pk is None:
        return
    rows = AccountingSettings._base_manager.filter(pk=instance.pk)
    # Written first, so that no booking comes between the question and the change.
    rows.update(booking_currency=F("booking_currency"))
    stored = rows.values_list("workspace", "booking_currency").first()
    if stored is None:
        return
    unchanged = stored == (instance.workspace_id, instance.booking_currency_id)
    if (signal is pre_delete or not unchanged) and has_booked_documents(stored[0]):
        raise RecordLocked(_("The booking currency cannot be changed once a document, a payment or a refund "
                             "is booked."))


@receiver(pre_save, sender=Tax)
def lock_booked_tax_rates(sender: type, instance: Tax, raw: bool = False, **kwargs: Any) -> None:
    """A new rate is a new row. Deleting is refused by the bookings themselves."""
    if raw or instance.pk is None:
        return
    rows = Tax._base_manager.filter(pk=instance.pk)
    # Written first, so that no booking comes between the question and the change.
    rows.update(tax_rate=F("tax_rate"))
    stored = rows.first()
    if stored is None:
        return
    changed = any(
        field.to_python(getattr(instance, field.attname)) != getattr(stored, field.attname)
        for field in Tax._meta.concrete_fields)
    if changed and tax_is_booked(stored):
        raise RecordLocked(_("The tax rate %(tax)s is booked and no longer changes. Create a new tax rate.")
                           % {"tax": stored})
