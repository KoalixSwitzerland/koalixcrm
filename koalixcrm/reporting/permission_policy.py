# -*- coding: utf-8 -*-
"""Permissions of the project and time tracking models per role."""
from __future__ import annotations

from koalixcrm.shared.policy_table import NO, B, L, PolicyTable, V, own, row

#: Level E: an employee keeps the own working times.
E = own(V)

TABLE = PolicyTable(
    #    Admin Sales Purch Wareh Accnt PData PMgr Empl Viewer
    # Projects, tasks, periods
    row('Project Task ReportingPeriod',
        V  , L  , NO , NO , L  , NO , B  , L  , L),
    # Project links
    row('GenericProjectLink GenericTaskLink',
        V  , L  , NO , NO , L  , NO , V  , L  , L),
    # Estimations and agreements
    row('Estimation Agreement',
        V  , NO , NO , NO , L  , NO , V  , NO , NO),
    # Working times
    row('Work',
        V  , NO , NO , NO , L  , NO , B  , E  , NO),
    # People and hourly rates
    row('HumanResource ResourceManager Resource ResourcePrice',
        V  , NO , NO , NO , L  , NO , L  , NO , NO),
    # Shared master data
    row('AgreementStatus AgreementType EstimationStatus ProjectLinkType ProjectStatus '
        'ReportingPeriodStatus ResourceType TaskLinkType TaskStatus',
        L  , L  , L  , L  , L  , L  , L  , L  , L),
    system=(
        'view_project',
        'view_reportingperiod',
        'view_humanresource',
        'view_resourceprice',
    ),
)

#: From a row to the user it belongs to.
OWN_ROWS_PATHS = {'work': 'human_resource__user__user'}

permissions_for_role = TABLE.permissions_for_role
own_rows_for_role = TABLE.own_rows_for_role
