# -*- coding: utf-8 -*-
"""Permissions of the accounting models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, PolicyTable, row

# The accounting models belong to no workspace, so a role in one workspace would
# reach the books of all of them. No role therefore gets anything here.
TABLE = PolicyTable(
    #                                          Admin Sales Purch Wareh Accnt ProdD ProjM Emplo Viewer
    row('Account Booking AccountingPeriod',     NO,  NO,   NO,   NO,   NO,   NO,   NO,   NO,   NO),
    row('ProductCategory '
        'ProductCategoryAssignment '
        'TaxAccountAssignment',                 NO,  NO,   NO,   NO,   NO,   NO,   NO,   NO,   NO),
    system=('view_accountingperiod',),
)

permissions_for_role = TABLE.permissions_for_role
