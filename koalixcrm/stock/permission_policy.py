# -*- coding: utf-8 -*-
"""Permissions of the stock models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, B, L, N, PolicyTable, V, calculated, row

TABLE = PolicyTable(
    #    Admin Sales Purch Wareh Accnt PData PMgr Empl Viewer
    # Locations
    row('Location RetentionPolicy',
        V  , L  , L  , B  , L  , L  , NO , NO , L),
    # Stock processes
    row('HandlingUnit Batch SerialUnit GoodsReceipt ProductionOrder',
        V  , L  , L  , B  , L  , NO , NO , NO , L),
    # Lines of stock processes
    row('GoodsReceiptLine ProductionOrderComponent',
        V  , L  , L  , V  , L  , NO , NO , NO , L),
    # Reservations and rentals
    row('StockReservation RentalAssignment',
        V  , B  , L  , B  , L  , NO , NO , NO , L),
    # Stock movements
    row('StockMovement',
        N  , L  , L  , N  , L  , NO , NO , NO , L),
    # Computed values
    calculated('OnHandRecord StockBalance BillOfMaterialsExplosion',
        L  , L  , L  , L  , L  , L  , NO , NO , L),
    # Shared master data
    row('MovementReasonCode',
        L  , L  , L  , L  , L  , L  , L  , L  , L),
)

permissions_for_role = TABLE.permissions_for_role
