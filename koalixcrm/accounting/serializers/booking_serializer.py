# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.contrib.auth.models import User
from rest_framework import serializers

from koalixcrm.accounting.models import Account
from koalixcrm.accounting.models.accounting_period import AccountingPeriod
from koalixcrm.accounting.models.booking import Booking
from koalixcrm.accounting.serializers.account_serializer import (
    OptionAccountJSONSerializer,
)
from koalixcrm.accounting.serializers.accounting_period_serializer import (
    OptionAccountingPeriodJSONSerializer,
)
from koalixcrm.core.serializers.tax_serializer import OptionTaxJSONSerializer
from koalixcrm.shared.serializer_relations import apply_update, require_ids


class UserJSONSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    username = serializers.CharField(read_only=True)
    first_name = serializers.CharField(read_only=True)
    last_name = serializers.CharField(read_only=True)

    class Meta:
        model = User
        fields = ("id", "username", "first_name", "last_name")


class BookingJSONSerializer(serializers.ModelSerializer):
    from_account = OptionAccountJSONSerializer(allow_null=False)
    to_account = OptionAccountJSONSerializer(allow_null=False)
    booking_date = serializers.DateTimeField(format="%Y-%m-%dT%H:%M", input_formats=None, allow_null=False)
    booking_reference = serializers.PrimaryKeyRelatedField(read_only=True)
    credit_note_reference = serializers.PrimaryKeyRelatedField(read_only=True)
    entry_kind = serializers.CharField(read_only=True)
    tax = OptionTaxJSONSerializer(read_only=True)
    accounting_period = OptionAccountingPeriodJSONSerializer(allow_null=False)
    staff = UserJSONSerializer(required=False, allow_null=True)

    class Meta:
        model = Booking
        fields = (
            "id",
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
            "accounting_period",
        )
        depth = 1

    def create(self, validated_data: dict[str, Any]) -> Booking:
        require_ids(validated_data, ('from_account', 'to_account', 'accounting_period'))
        user = self.context["request"].user
        return Booking.objects.create(
            workspace=validated_data["workspace"],
            description=validated_data.get("description"),
            amount=validated_data["amount"],
            booking_date=validated_data["booking_date"],
            from_account=Account.objects.get(id=validated_data["from_account"]["id"]),
            to_account=Account.objects.get(id=validated_data["to_account"]["id"]),
            accounting_period=AccountingPeriod.objects.get(id=validated_data["accounting_period"]["id"]),
            staff=user,
            last_modified_by=user,
        )

    def update(self, booking: Booking, validated_data: dict[str, Any]) -> Booking:
        # Whoever changes a booking is its staff; what the client sends there is not used.
        validated_data.pop('staff', None)
        booking.staff = self.context["request"].user
        return apply_update(booking, validated_data, {
            'from_account': Account,
            'to_account': Account,
            'accounting_period': AccountingPeriod,
        })
