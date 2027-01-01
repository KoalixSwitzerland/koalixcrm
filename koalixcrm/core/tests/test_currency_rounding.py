"""Amounts are rounded to the step of the currency, half a step upwards."""
from __future__ import annotations

from decimal import Decimal

import pytest

from koalixcrm.core.models.currency import Currency


@pytest.mark.back_end_tests
@pytest.mark.parametrize(('step', 'value', 'expected'), [
    ('0.05', '10.00', '10.00'),
    ('0.05', '10.02', '10.00'),
    ('0.05', '10.025', '10.05'),
    ('0.05', '10.04', '10.05'),
    ('0.05', '-10.025', '-10.05'),
    ('0.01', '1.005', '1.01'),
    ('0.01', '1.0049', '1.00'),
    (None, '2.975', '3.00'),
    ('1.00', '2.50', '3.00'),
])
def test_round_half_up(step, value, expected):
    currency = Currency(rounding=None if step is None else Decimal(step))

    assert currency.round(Decimal(value)) == Decimal(expected)
