# -*- coding: utf-8 -*-
"""Is a document booked?

A booked document no longer changes. What "booked" means is known to whoever
books documents; that app registers the answer here. Without a registration
no document is booked.
"""
from __future__ import annotations

from typing import Any, Callable

from django.apps import apps
from django.db.models import F

_answers: list[Callable[[int], bool]] = []


def register_booked_answer(answer: Callable[[int], bool]) -> None:
    """``answer`` gets the id of a document and says whether it is booked."""
    if answer not in _answers:
        _answers.append(answer)


def is_booked(document: Any) -> bool:
    return any(answer(document.pk) for answer in _answers)


def claim(document_id: int) -> None:
    """Takes the row of a document by writing it, without changing a value, so
    that nobody else books or changes the document until the transaction ends.
    It works on PostgreSQL and on SQLite."""
    documents = apps.get_model('contract_object_management', 'CommercialDocument')
    documents._base_manager.filter(pk=document_id).update(description=F('description'))


def claim_and_ask(document_id: int) -> bool:
    """:func:`is_booked` for a writer: the answer holds until the transaction ends."""
    if not _answers:
        return False
    claim(document_id)
    return any(answer(document_id) for answer in _answers)
