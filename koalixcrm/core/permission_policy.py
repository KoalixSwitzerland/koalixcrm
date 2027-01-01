# -*- coding: utf-8 -*-
"""Permissions of the core models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, B, L, PolicyTable, V, own, row

#: Level E: a user sees the PDF jobs that he or she started.
E = own(L)

TABLE = PolicyTable(
    #    Admin Sales Purch Wareh Accnt PData PMgr Empl Viewer
    # Units and currencies of products
    row('CurrencyTransform UnitTransform',
        V  , L  , L  , L  , L  , V  , L  , NO , L),
    # PDF jobs
    row('PDFExportProcess',
        L  , E  , E  , E  , E  , NO , E  , NO , E),
    # Tax rates
    row('Tax',
        V  , L  , L  , L  , B  , L  , L  , L  , L),
    # Shared master data
    row('Currency Unit',
        L  , L  , L  , L  , L  , L  , L  , L  , L),
    # Roles in a workspace
    row('RoleInWorkspace',
        L  , NO , NO , NO , NO , NO , NO , NO , NO),
    # Superusers only
    row('Workspace OidcTenant ServiceAccountGrant WorkspaceSwitchEvent',
        NO , NO , NO , NO , NO , NO , NO , NO , NO),
    system=(
        'view_pdfexportprocess',
        'change_pdfexportprocess',
    ),
)

#: From a row to the user it belongs to.
OWN_ROWS_PATHS = {'pdfexportprocess': 'triggered_by'}

permissions_for_role = TABLE.permissions_for_role
own_rows_for_role = TABLE.own_rows_for_role
