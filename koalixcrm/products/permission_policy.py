# -*- coding: utf-8 -*-
"""Permissions of the product models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, B, L, PolicyTable, V, calculated, row

TABLE = PolicyTable(
    #    Admin Sales Purch Wareh Accnt PData PMgr Empl Viewer
    # Products
    row('Product ProductVariant ProductFamily ServiceProfile ProductPassport BillOfMaterials',
        V  , L  , L  , L  , L  , B  , L  , NO , L),
    # Product details
    row('BomItem ProductTranslation ProductMedia ProductClassification ProductAttributeBool '
        'ProductAttributeDecimal ProductAttributeEnum ProductAttributeInt ProductAttributeReference '
        'ProductAttributeString UnitOfMeasureConversion',
        V  , L  , L  , L  , L  , V  , L  , NO , L),
    # Sales prices
    row('PriceList ProductPrice Price CustomerGroupTransform',
        V  , L  , L  , NO , L  , V  , L  , NO , L),
    # Purchase prices and suppliers
    row('ProductSupply',
        V  , NO , V  , L  , L  , L  , NO , NO , NO),
    # Attribute vocabulary
    row('AttributeSet AttributeSetGroup AttributeSetDefault AttributeValidationRule '
        'ProductAttributeMapping AttributeDefinition AttributeGroup',
        V  , L  , L  , L  , NO , L  , NO , NO , L),
    # Computed values
    calculated('ProductAttributeMirror',
        L  , L  , L  , L  , L  , L  , NO , NO , L),
    # Shared master data
    row('Classification ClassificationNode',
        L  , L  , L  , L  , L  , L  , L  , L  , L),
)

permissions_for_role = TABLE.permissions_for_role
