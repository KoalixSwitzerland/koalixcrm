# -*- coding: utf-8 -*-
from __future__ import annotations

from django.db import models
from django.utils.translation import gettext as _

from koalixcrm.core.const.country import COUNTRIES
from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel


class Address(WorkspaceScopedModel):
    id = models.BigAutoField(primary_key=True)
    street = models.CharField(
        max_length=200, blank=True, null=True,
        verbose_name=_("Street"),
    )
    number = models.CharField(
        max_length=16, blank=True, null=True,
        verbose_name=_("House Number"),
    )
    additional_address_line_1 = models.CharField(
        max_length=200, blank=True, null=True,
        verbose_name=_("Additional address line 1"),
    )
    additional_address_line_2 = models.CharField(
        max_length=200, blank=True, null=True,
        verbose_name=_("Additional address line 2"),
    )
    additional_address_line_3 = models.CharField(
        max_length=200, blank=True, null=True,
        verbose_name=_("Additional address line 3"),
    )
    zip_code = models.CharField(
        max_length=16, blank=True, null=True,
        verbose_name=_("Zip code"),
    )
    town = models.CharField(
        max_length=100, blank=True, null=True,
        verbose_name=_("City"),
    )
    state = models.CharField(
        max_length=100, blank=True, null=True,
        verbose_name=_("State"),
    )
    country = models.CharField(
        max_length=2, choices=[(x[0], x[3]) for x in COUNTRIES],
        blank=True, null=True,
        verbose_name=_("Country"),
    )
    subdivision_code = models.CharField(
        max_length=3, blank=True, null=True,
        verbose_name=_("Subdivision code (ISO 3166-2 suffix)"),
    )

    class Meta:
        app_label = "contacts"
        db_table = "crm_address"
        verbose_name = _("Address")
        verbose_name_plural = _("Addresses")

    @property
    def address_line_1(self) -> str | None:
        """Street and house number joined by one space (e.g. "Bahnhofstrasse 12").

        Single place of the join rule for the flat ``address_line_1..4`` shape
        read by the PDF export service. Empty when both parts are empty.
        """
        parts = [p.strip() for p in (self.street, self.number) if p and p.strip()]
        return ' '.join(parts) if parts else None

    @property
    def address_line_2(self) -> str | None:
        return self.additional_address_line_1

    @property
    def address_line_3(self) -> str | None:
        return self.additional_address_line_2

    @property
    def address_line_4(self) -> str | None:
        return self.additional_address_line_3

    def __str__(self) -> str:
        street_part = ' '.join(p for p in (self.street, self.number) if p)
        parts = [street_part or None, self.zip_code, self.town, self.country]
        return ' '.join(p for p in parts if p)
