# -*- coding: utf-8 -*-
"""Permissions of the accounting models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, B, PolicyTable, V, row

TABLE = PolicyTable(
    #    Admin Sales Purch Wareh Accnt ProdD ProjM Emplo Viewer
    row('Account Booking AccountingPeriod ProductCategory '
        'ProductCategoryAssignment TaxAccountAssignment AccountingSettings',
        V  , NO , NO , NO , B  , NO , NO , NO , NO),
    system=('view_accountingperiod',),
)

permissions_for_role = TABLE.permissions_for_role
