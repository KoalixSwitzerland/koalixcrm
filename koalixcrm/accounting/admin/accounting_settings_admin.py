# -*- coding: utf-8 -*-
from django.contrib import admin

from koalixcrm.accounting.models.accounting_settings import (
    AccountingSettings,
    OptionAccountingSettings,
)

admin.site.register(AccountingSettings, OptionAccountingSettings)
