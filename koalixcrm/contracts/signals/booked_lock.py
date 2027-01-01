# -*- coding: utf-8 -*-
"""Refuses changes to booked documents, on every way through the ORM."""
from __future__ import annotations

from typing import Any

from django.db.models.signals import pre_delete, pre_save
from django.dispatch import receiver
from django.utils.translation import gettext as _

from koalixcrm.contracts.booked import claim_and_ask
from koalixcrm.contracts.models.commercial_document import CommercialDocument
from koalixcrm.contracts.models.commercial_document_position import CommercialDocumentPosition, Position
from koalixcrm.contracts.models.credit_note import CreditNote
from koalixcrm.core.exceptions import RecordLocked

#: What stays as it was booked.
LOCKED_FIELDS = {
    CommercialDocument: ('discount', 'currency', 'last_calculated_price', 'last_calculated_tax'),
    CreditNote: ('issue_date', 'corrects_invoice'),
}


@receiver(pre_save, dispatch_uid='koalixcrm.lock_booked_position')
@receiver(pre_delete, dispatch_uid='koalixcrm.lock_booked_position_delete')
def lock_positions_of_booked_documents(sender: type, instance: Any, raw: bool = False, **kwargs: Any) -> None:
    if raw or not isinstance(instance, Position):
        return
    # Where the position goes to first: a write comes before any read where it can.
    target = getattr(instance, 'commercial_document_id', None)
    _refuse_if_booked(target)
    if instance.pk is not None:
        for document_id in CommercialDocumentPosition._base_manager.filter(pk=instance.pk).values_list(
                'commercial_document_id', flat=True):
            if document_id != target:
                _refuse_if_booked(document_id)


def _refuse_if_booked(document_id: int | None) -> None:
    if document_id is not None and claim_and_ask(document_id):
        raise RecordLocked(_('Document %(id)s is booked; its positions cannot be changed.') % {'id': document_id})


@receiver(pre_save, dispatch_uid='koalixcrm.lock_booked_document')
def lock_booked_documents(
    sender: type, instance: Any, raw: bool = False, update_fields: Any = None, **kwargs: Any
) -> None:
    if raw or not isinstance(instance, CommercialDocument) or instance.pk is None:
        return
    if not claim_and_ask(instance.pk):
        return
    changed = []
    for model, names in LOCKED_FIELDS.items():
        if not isinstance(instance, model):
            continue
        fields = [model._meta.get_field(name) for name in names]
        if update_fields is not None:
            fields = [f for f in fields if f.name in update_fields or f.attname in update_fields]
        stored = model._base_manager.filter(pk=instance.pk).values(*[f.attname for f in fields]).first() or {}
        changed += [str(f.verbose_name).strip() for f in fields
                    if f.attname in stored and f.to_python(getattr(instance, f.attname)) != stored[f.attname]]
    if changed:
        raise RecordLocked(_('Document %(id)s is booked; this cannot be changed: %(fields)s.')
                           % {'id': instance.pk, 'fields': ', '.join(changed)})
