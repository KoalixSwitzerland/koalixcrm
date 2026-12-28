# -*- coding: utf-8 -*-
"""Permissions of the contract and document models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, B, L, PolicyTable, V, lines_of, row

    #    Admin Sales Purch Wareh Accnt PData PMgr Empl Viewer
CONTRACT = row('Contract',
    V  , B  , B  , L  , L  , NO , L  , NO , L)
QUOTATION_AND_ORDER = row('Quotation SalesOrder',
    V  , B  , L  , L  , L  , NO , L  , NO , L)
DESPATCH_ADVICE = row('DespatchAdvice',
    V  , B  , L  , B  , L  , NO , L  , NO , L)
INVOICE = row('Invoice',
    V  , B  , L  , NO , B  , NO , L  , NO , L)
CREDIT_NOTE_AND_REMINDER = row('CreditNote PaymentReminder',
    V  , L  , NO , NO , B  , NO , NO , NO , L)
PURCHASE_ORDER = row('PurchaseOrder',
    V  , NO , B  , L  , L  , NO , NO , NO , NO)
DOCUMENTS = (QUOTATION_AND_ORDER, DESPATCH_ADVICE, INVOICE, CREDIT_NOTE_AND_REMINDER, PURCHASE_ORDER)

# All kinds of documents share the tables of their lines, so these rights say
# only that a role reaches some kind. The row decides which one.
DOCUMENT_LINES = lines_of(
    'Position CommercialDocument CommercialDocumentPosition TextParagraphInCommercialDocument '
    'CommercialDocumentAddressAssignment CommercialDocumentPhoneAssignment '
    'CommercialDocumentEmailAssignment CommercialDocumentS3Media',
    *DOCUMENTS)
CONTRACT_LINES = lines_of(
    'ContractAddressAssignment ContractPhoneAssignment ContractEmailAssignment', CONTRACT)

TABLE = PolicyTable(
    CONTRACT, *DOCUMENTS, DOCUMENT_LINES, CONTRACT_LINES,
    system=(
        *(f'view_{model.lower()}' for document in DOCUMENTS for model in document.models),
        'add_commercialdocuments3media',
    ),
)

permissions_for_role = TABLE.permissions_for_role
