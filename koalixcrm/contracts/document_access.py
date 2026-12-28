# -*- coding: utf-8 -*-
"""Which kinds of documents a user may read or change.

The rows hanging on a document (positions, text paragraphs, address
assignments, PDFs) have no rights of their own: a right on their model lets a
user reach the rows of the documents the user may read or change, and no other.
"""
from __future__ import annotations

from typing import Any

from django.db.models import Model, Q, QuerySet

from koalixcrm.contracts.models.commercial_document import CommercialDocument
from koalixcrm.contracts.models.credit_note import CreditNote
from koalixcrm.contracts.models.despatch_advice import DespatchAdvice
from koalixcrm.contracts.models.invoice import Invoice
from koalixcrm.contracts.models.payment_reminder import PaymentReminder
from koalixcrm.contracts.models.purchase_order import PurchaseOrder
from koalixcrm.contracts.models.quotation import Quotation
from koalixcrm.contracts.models.sales_order import SalesOrder
from koalixcrm.core.auth_backends import is_cached_service_account

DOCUMENT_MODELS = (Quotation, SalesOrder, DespatchAdvice, Invoice, CreditNote, PaymentReminder, PurchaseOrder)


def is_unrestricted(user: Any) -> bool:
    """Superusers, and the service account, whose rights do not derive from documents."""
    return user.is_superuser or is_cached_service_account(user)


def _has(user: Any, action: str, model: type[Model]) -> bool:
    return user.has_perm(f'{model._meta.app_label}.{action}_{model._meta.model_name}')


def documents_q(user: Any, action: str, prefix: str = '') -> Q:
    """The documents of the kinds ``user`` may ``action``. ``prefix`` leads from
    the filtered model to the document. A row without a concrete document
    matches nothing."""
    if is_unrestricted(user):
        return Q()
    condition = Q(pk__in=[])
    for model in DOCUMENT_MODELS:
        if _has(user, action, model):
            condition |= Q(**{f'{prefix}{model._meta.model_name}__isnull': False})
    return condition


def restrict_to_documents(queryset: QuerySet, user: Any, action: str, prefix: str) -> QuerySet:
    return queryset.filter(documents_q(user, action, prefix))


def may(user: Any, action: str, document: CommercialDocument | None) -> bool:
    """Whether ``user`` may ``action`` the concrete document behind ``document``."""
    if is_unrestricted(user):
        return True
    if document is None:
        return False
    return CommercialDocument._base_manager.filter(documents_q(user, action), pk=document.pk).exists()
