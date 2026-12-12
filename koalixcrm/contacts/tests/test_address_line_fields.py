# -*- coding: utf-8 -*-
"""The PDF export service reads ``address_line_1..4`` from the nested serializers."""
from __future__ import annotations

import pytest

from koalixcrm.contacts.models.address import Address
from koalixcrm.contacts.models.address_assignment import AddressAssignment
from koalixcrm.contracts.serializers.nested_commercial_document import NestedAddressSerializer
from koalixcrm.djangoUserExtension.models.user_extension import UserAddressAssignment
from koalixcrm.djangoUserExtension.serializers.user_extension_nested import (
    UserAddressAssignmentSerializer,
)

CASES = [
    # street, number, extra1, extra2, extra3 -> expected address_line_1
    ("Bahnhofstrasse", "12", "c/o Muster", "Postfach 7", "Tor B", "Bahnhofstrasse 12"),
    ("Bahnhofstrasse", None, None, None, None, "Bahnhofstrasse"),
    ("Bahnhofstrasse", "", None, None, None, "Bahnhofstrasse"),
    (None, "12", None, None, None, "12"),
    (None, None, "c/o Muster", None, None, None),
    ("", "", None, None, None, None),
]


def _address(street, number, extra1, extra2, extra3) -> Address:
    return Address(
        street=street, number=number,
        additional_address_line_1=extra1,
        additional_address_line_2=extra2,
        additional_address_line_3=extra3,
        zip_code="8000", town="Zuerich", state="ZH", country="CH", subdivision_code="ZH",
    )


def _assert_lines(data, address, expected_line_1):
    assert data["address_line_1"] == expected_line_1
    assert data["address_line_2"] == address.additional_address_line_1
    assert data["address_line_3"] == address.additional_address_line_2
    assert data["address_line_4"] == address.additional_address_line_3
    # existing fields unchanged
    assert data["street"] == address.street
    assert data["number"] == address.number
    assert data["additional_address_line_1"] == address.additional_address_line_1
    assert data["additional_address_line_2"] == address.additional_address_line_2
    assert data["additional_address_line_3"] == address.additional_address_line_3
    assert data["zip_code"] == "8000"
    assert data["town"] == "Zuerich"
    assert data["state"] == "ZH"
    assert data["country"] == "CH"
    assert data["subdivision_code"] == "ZH"


@pytest.mark.parametrize("street,number,e1,e2,e3,expected", CASES)
def test_nested_commercial_document_address_has_address_lines(street, number, e1, e2, e3, expected):
    address = _address(street, number, e1, e2, e3)
    row = AddressAssignment(address=address, purpose="billing", is_primary=True)
    data = NestedAddressSerializer(row).data
    _assert_lines(data, address, expected)


@pytest.mark.parametrize("street,number,e1,e2,e3,expected", CASES)
def test_user_extension_address_has_address_lines(street, number, e1, e2, e3, expected):
    address = _address(street, number, e1, e2, e3)
    row = UserAddressAssignment(address=address, purpose="billing", is_primary=True)
    data = UserAddressAssignmentSerializer(row).data
    _assert_lines(data, address, expected)
