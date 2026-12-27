# -*- coding: utf-8 -*-

from koalixcrm.contracts.models.purchase_order import PurchaseOrder
from koalixcrm.contracts.tests.factories.commercial_document_factory import (
    StandardCommercialDocumentFactory,
)


class StandardPurchaseOrderFactory(StandardCommercialDocumentFactory):
    class Meta:
        model = PurchaseOrder

    status = "C"
