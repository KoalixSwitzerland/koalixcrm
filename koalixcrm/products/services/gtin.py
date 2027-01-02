# -*- coding: utf-8 -*-
"""The one GTIN rule: 8, 12, 13 or 14 digits with a valid GS1 check digit,
stored with 14 digits. A pure function, so that the model check, the REST
serializer, the scan resolution and the data migration share it.

Justification: framework — zero-DB validation called inline within one request; still needed with the
microservice fleet deleted."""
from __future__ import annotations

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

_LENGTHS = (8, 12, 13, 14)
_STORED_LENGTH = 14


def _check_digit(digits: str) -> int:
    """GS1 check digit of ``digits`` (without the check digit itself)."""
    total = sum(int(digit) * (3 if position % 2 == 0 else 1) for position, digit in enumerate(reversed(digits)))
    return (10 - total % 10) % 10


def normalize_gtin(value: str | None) -> str | None:
    """``value`` with 14 digits, ``None`` when it is empty. Raises
    ``ValidationError`` for anything that is no GTIN."""
    value = (value or '').strip()
    if not value:
        return None
    if not (value.isascii() and value.isdigit() and len(value) in _LENGTHS):
        raise ValidationError(_('A GTIN has 8, 12, 13 or 14 digits.'))
    if _check_digit(value[:-1]) != int(value[-1]):
        raise ValidationError(_('The check digit of the GTIN is wrong.'))
    return value.zfill(_STORED_LENGTH)
