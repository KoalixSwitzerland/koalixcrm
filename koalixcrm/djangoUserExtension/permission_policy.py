# -*- coding: utf-8 -*-
"""Permissions of the template and user profile models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, L, PolicyTable, V, row

TABLE = PolicyTable(
    #    Admin Sales Purch Wareh Accnt PData PMgr Empl Viewer
    # Document templates
    row('TextParagraphInDocumentTemplate DocumentTemplate InvoiceTemplate QuotationTemplate '
        'DespatchAdviceTemplate CreditNoteTemplate PaymentReminderTemplate PurchaseOrderTemplate SalesOrderTemplate '
        'ProfitLossStatementTemplate BalanceSheetTemplate MonthlyProjectSummaryTemplate '
        'WorkReportTemplate TemplateSet',
        V  , L  , L  , L  , L  , NO , L  , NO , L),
    # User profiles
    row('UserExtension UserAddressAssignment UserPhoneAssignment UserEmailAssignment',
        V  , NO , NO , NO , NO , NO , NO , NO , NO),
    system=(
        'view_documenttemplate',
        'view_userextension',
    ),
)

permissions_for_role = TABLE.permissions_for_role
