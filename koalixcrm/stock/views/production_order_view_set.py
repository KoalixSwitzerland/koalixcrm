# -*- coding: utf-8 -*-
"""ADR-0014: `ProductionOrder` ModelViewSet plus workflow actions
(`release`, `start`, `pick_components`, `complete`, `cancel`), all routed
through `services/production_order_workflow.py`."""
from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework.decorators import action
from rest_framework.response import Response

from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.delete_protection import CompletedProcessProtectionMixin
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin
from koalixcrm.stock.models.production_order import ProductionOrder
from koalixcrm.stock.serializers.production_order_serializer import (
    CompleteProductionInputSerializer,
    PickComponentsInputSerializer,
    ProductionOrderJSONSerializer,
)
from koalixcrm.stock.services import production_order_workflow


class ProductionOrderViewSet(
        CompletedProcessProtectionMixin, RejectedWritesViewSetMixin, WorkspaceScopedViewSetMixin, BaseModelViewSet):
    serializer_class = ProductionOrderJSONSerializer
    queryset = ProductionOrder.objects.all()
    action_permissions = {
        'release': ['stock.change_productionorder'],
        'start': ['stock.change_productionorder', 'stock.add_stockreservation'],
        'pick_components': ['stock.change_productionorder', 'stock.add_stockmovement'],
        'complete': ['stock.change_productionorder', 'stock.add_stockmovement', 'stock.change_stockreservation'],
        'cancel': ['stock.change_productionorder', 'stock.change_stockreservation'],
    }

    input_serializers = {
        'pick_components': PickComponentsInputSerializer,
        'complete': CompleteProductionInputSerializer,
    }

    @extend_schema(request=None)
    @action(detail=True, methods=['post'])
    def release(self, request, pk=None, **kwargs: Any):
        production_order = self.get_object()
        self.action_input()
        production_order_workflow.release(production_order)
        return Response(self.get_serializer(production_order).data)

    @extend_schema(request=None)
    @action(detail=True, methods=['post'])
    def start(self, request, pk=None, **kwargs: Any):
        production_order = self.get_object()
        self.action_input()
        production_order_workflow.start(production_order)
        return Response(self.get_serializer(production_order).data)

    @extend_schema(request=PickComponentsInputSerializer)
    @action(detail=True, methods=['post'], url_path='pick-components')
    def pick_components(self, request, pk=None, **kwargs: Any):
        production_order = self.get_object()
        data = self.action_input()
        production_order_workflow.pick_components(
            production_order, source_location=data['source_location'], created_by=request.user,
        )
        return Response(self.get_serializer(production_order).data)

    @extend_schema(request=CompleteProductionInputSerializer)
    @action(detail=True, methods=['post'])
    def complete(self, request, pk=None, **kwargs: Any):
        production_order = self.get_object()
        data = self.action_input()
        production_order_workflow.complete(
            production_order,
            destination_location=data['destination_location'],
            finished_variant=data['finished_variant'],
            finished_serial_unit=data.get('finished_serial_unit'),
            finished_batch=data.get('finished_batch'),
            created_by=request.user,
        )
        return Response(self.get_serializer(production_order).data)

    @extend_schema(request=None)
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None, **kwargs: Any):
        production_order = self.get_object()
        self.action_input()
        production_order_workflow.cancel(production_order)
        return Response(self.get_serializer(production_order).data)
