# -*- coding: utf-8 -*-
"""
REST answers to a refused delete or change: 409 instead of a server error.

Only the kinds and numbers of the blocking rows are reported. The rows can
belong to another workspace, so none of their values may be in the answer.
"""
from __future__ import annotations

from collections import Counter

from django.db.models import ProtectedError
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.views import APIView

from koalixcrm.core.exceptions import RecordLocked


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'The request conflicts with the state of the object.'
    default_code = 'conflict'


class ProtectedRowConflict(Conflict):
    def __init__(self, error: ProtectedError) -> None:
        rows = {(type(row), row.pk) for row in error.protected_objects}
        blocking = Counter(model for model, _pk in rows)
        # Set directly: the base class would turn the counts into strings.
        self.detail = {
            'detail': _('The object cannot be deleted because other objects depend on it.'),
            'blocking': [
                {'type': model._meta.label_lower, 'name': str(model._meta.verbose_name_plural), 'count': count}
                for model, count in sorted(blocking.items(), key=lambda item: item[0]._meta.label_lower)
            ],
        }


_installed = False


def answer_protected_delete_with_conflict() -> None:
    """Installed on ``APIView`` rather than configured as ``EXCEPTION_HANDLER``,
    so that it also holds for projects with their own settings."""
    global _installed
    if _installed:
        return
    _installed = True

    previous_handle_exception = APIView.handle_exception

    def handle_exception(self, exc):
        if isinstance(exc, ProtectedError):
            exc = ProtectedRowConflict(exc)
        elif isinstance(exc, RecordLocked):
            exc = Conflict(str(exc))
        return previous_handle_exception(self, exc)

    APIView.handle_exception = handle_exception


def _is_completed(process) -> bool:
    """The one rule for stock processes: once completed, the movement log
    refers to them and they are not deleted."""
    return process.status == 'COMPLETED'


class CompletedProcessProtectionMixin:
    """REST side of the rule."""

    def perform_destroy(self, instance) -> None:
        if _is_completed(instance):
            raise Conflict(_('A completed process cannot be deleted.'))
        super().perform_destroy(instance)


class CompletedProcessProtectionAdminMixin:
    """Admin side of the rule."""

    def has_delete_permission(self, request, obj=None) -> bool:
        if obj is not None and _is_completed(obj):
            return False
        return super().has_delete_permission(request, obj)
