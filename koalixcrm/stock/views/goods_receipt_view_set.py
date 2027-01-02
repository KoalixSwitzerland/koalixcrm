# -*- coding: utf-8 -*-
"""ADR-0017: `GoodsReceipt` ModelViewSet plus the DRAFT/IN_PROGRESS/
COMPLETED/CANCELLED workflow actions and the structured-JSON ingestion
endpoint. All transitions route through
`services/goods_receipt_workflow.py`."""
from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.delete_protection import CompletedProcessProtectionMixin
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin
from koalixcrm.stock.models.goods_receipt import GoodsReceipt
from koalixcrm.stock.serializers.goods_receipt_serializer import (
    GoodsReceiptIngestSerializer,
    GoodsReceiptJSONSerializer,
)
from koalixcrm.stock.services import goods_receipt_workflow


class GoodsReceiptViewSet(
        CompletedProcessProtectionMixin, RejectedWritesViewSetMixin, WorkspaceScopedViewSetMixin, BaseModelViewSet):
    serializer_class = GoodsReceiptJSONSerializer
    queryset = GoodsReceipt.objects.all()
    action_permissions = {
        'start': ['stock.change_goodsreceipt'],
        'complete': ['stock.change_goodsreceipt', 'stock.add_stockmovement'],
        'cancel': ['stock.change_goodsreceipt'],
        'ingest': ['stock.add_goodsreceipt', 'stock.add_goodsreceiptline'],
    }

    def _server_values(self, serializer, workspace):
        values = super()._server_values(serializer, workspace)
        if serializer.instance is None:
            values['created_by'] = self.request.user
        return values

    input_serializers = {'ingest': GoodsReceiptIngestSerializer}

    @extend_schema(request=None)
    @action(detail=True, methods=['post'])
    def start(self, request, pk=None, **kwargs: Any):
        goods_receipt = self.get_object()
        self.action_input()
        goods_receipt_workflow.start(goods_receipt)
        return Response(self.get_serializer(goods_receipt).data)

    @extend_schema(request=None)
    @action(detail=True, methods=['post'])
    def complete(self, request, pk=None, **kwargs: Any):
        goods_receipt = self.get_object()
        self.action_input()
        goods_receipt_workflow.complete(goods_receipt, created_by=request.user)
        return Response(self.get_serializer(goods_receipt).data)

    @extend_schema(request=None)
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None, **kwargs: Any):
        goods_receipt = self.get_object()
        self.action_input()
        goods_receipt_workflow.cancel(goods_receipt)
        return Response(self.get_serializer(goods_receipt).data)

    @extend_schema(request=GoodsReceiptIngestSerializer, responses={201: GoodsReceiptJSONSerializer})
    @action(detail=False, methods=['post'])
    def ingest(self, request, **kwargs: Any):
        """ADR-0017 §Ingestion: `POST .../goods-receipts/ingest/` accepts a
        structured JSON delivery-note payload and creates a DRAFT
        GoodsReceipt with its lines in one call."""
        data = self.action_input()
        goods_receipt = goods_receipt_workflow.ingest(
            workspace=self._resolve_workspace(),
            supplier_party=data['supplier_party'],
            lines=[
                {name: line.get(name) for name in ('variant', 'expected_qty', 'uom', 'batch', 'target_location')}
                for line in data['lines']
            ],
            external_doc_ref=data.get('external_doc_ref'),
            received_at=data.get('received_at'),
            notes=data.get('notes'),
            created_by=request.user,
        )
        return Response(
            GoodsReceiptJSONSerializer(goods_receipt).data, status=status.HTTP_201_CREATED,
        )
