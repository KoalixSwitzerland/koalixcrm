# -*- coding: utf-8 -*-
"""Permissions of the contact models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, B, L, PolicyTable, V, row

TABLE = PolicyTable(
    #    Admin Sales Purch Wareh Accnt PData PMgr Empl Viewer
    # Contacts
    row('PartyIdentification Address Party PartyEmail PartyContact Organization PartyGroup '
        'PhoneNumber',
        V  , B  , B  , L  , B  , L  , L  , NO , L),
    # Contact assignments
    row('AddressAssignment EmailAssignment PhoneAssignment PartyGroupMembership '
        'OrganizationMembership OrganizationRelationship PartyRole',
        V  , V  , V  , L  , V  , L  , L  , NO , L),
    # Payment terms
    row('CustomerBillingCycle',
        V  , L  , L  , NO , B  , NO , NO , NO , L),
)

permissions_for_role = TABLE.permissions_for_role
