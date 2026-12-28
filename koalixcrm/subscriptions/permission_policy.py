# -*- coding: utf-8 -*-
"""Permissions of the subscription models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, B, L, PolicyTable, V, row

TABLE = PolicyTable(
    #    Admin Sales Purch Wareh Accnt PData PMgr Empl Viewer
    # Subscriptions
    row('Subscription',
        V  , B  , NO , NO , L  , NO , NO , NO , L),
    # Subscription events
    row('SubscriptionEvent',
        V  , V  , NO , NO , L  , NO , NO , NO , L),
    # Subscription types
    row('SubscriptionType',
        L  , L  , L  , L  , L  , L  , L  , L  , L),
)

permissions_for_role = TABLE.permissions_for_role
