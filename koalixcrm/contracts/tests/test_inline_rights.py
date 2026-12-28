# -*- coding: utf-8 -*-
"""The inlines of a document ask for the right to change that document."""
from __future__ import annotations

import pytest
from django.contrib import admin

from koalixcrm.contracts.admin.commercial_document_position_admin import CommercialDocumentInlinePosition
from koalixcrm.contracts.models.purchase_order import PurchaseOrder
from koalixcrm.contracts.models.quotation import Quotation
from koalixcrm.core.managers.workspace_aware import workspace_context
from koalixcrm.core.models.access import Role
from koalixcrm.shared.tests.tenant_objects import make_workspace, role_user

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(('model', 'may_add'), [(Quotation, False), (PurchaseOrder, True)])
def test_rows_can_be_added_only_to_a_document_one_may_change(rf, model, may_add):
    """Purchasing adds lines to purchase orders and only reads quotations. The
    change page hides the rows of a read-only document itself, so the inline is
    asked directly."""
    workspace = make_workspace('A')
    request = rf.get('/')
    request.user = role_user(workspace, Role.PURCHASING)

    with workspace_context(workspace):
        inline = CommercialDocumentInlinePosition(model, admin.site)
        assert inline.has_add_permission(request) is may_add
