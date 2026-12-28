# -*- coding: utf-8 -*-
"""Grappelli narrows its lookups to what the admin of the model offers the user,
but its autocomplete searches every field that a project configures, also one
that leads to a model the user may not view. Here such fields are left out.
"""
from __future__ import annotations

from typing import Any

from django.core.exceptions import FieldDoesNotExist
from django.db.models import Model, Q, QuerySet
from django.db.models.constants import LOOKUP_SEP
from grappelli.views.related import AutocompleteLookup, get_autocomplete_search_fields


def _may_search(user: Any, model: type[Model], path: str) -> bool:
    """Whether every model that the search field leads to is one ``user`` may view."""
    for part in path.lstrip('^=@').split(LOOKUP_SEP):
        try:
            field = model._meta.get_field(part)
        except FieldDoesNotExist:
            break
        if not field.is_relation:
            break
        model = field.related_model
        opts = model._meta
        if not user.has_perm(f'{opts.app_label}.view_{opts.model_name}'):
            return False
    return True


def _searched_queryset(view: Any, queryset: QuerySet) -> QuerySet:
    term = view.GET['term']
    adjust = getattr(view.model, 'autocomplete_term_adjust', None)
    if adjust is not None:
        term = adjust(term)
    fields = [
        field for field in get_autocomplete_search_fields(view.model) or ()
        if _may_search(view.request.user, view.model, field)
    ]
    if not fields:
        return view.model.objects.none()
    search = Q()
    for word in term.split():
        any_field = Q()
        for field in fields:
            any_field |= Q(**{field: word})
        search &= any_field
    return queryset.filter(search)


def restrict_autocomplete_search() -> None:
    AutocompleteLookup.get_searched_queryset = _searched_queryset
