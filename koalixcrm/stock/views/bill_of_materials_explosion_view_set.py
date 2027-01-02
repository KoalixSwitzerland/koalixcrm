# -*- coding: utf-8 -*-
"""ADR-0014: read-only `BillOfMaterialsExplosion` ViewSet plus a
`recompute` action that calls `services/bom_explosion.explode()`
synchronously (no async recompute worker exists today; org ADR-0002 §2.4)."""
from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from koalixcrm.shared.permissions import ModelPermissionsWithListView
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin
from koalixcrm.stock.models.bill_of_materials_explosion import BillOfMaterialsExplosion
from koalixcrm.stock.serializers.bill_of_materials_explosion_serializer import (
    BillOfMaterialsExplosionJSONSerializer,
    BillOfMaterialsRecomputeSerializer,
)


class BillOfMaterialsExplosionViewSet(
        RejectedWritesViewSetMixin, WorkspaceScopedViewSetMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
        viewsets.GenericViewSet):
    serializer_class = BillOfMaterialsExplosionJSONSerializer
    queryset = BillOfMaterialsExplosion.objects.all()
    # `IsAuthenticated` alone answers neither "which model" nor "which
    # tenant" (REQ-0028 AC-6). The tenant half is injected centrally by
    # `CoreConfig.ready()`; the model half has to be declared here.
    permission_classes = [IsAuthenticated, ModelPermissionsWithListView]
    action_permissions = {'recompute': ['stock.change_productionorder']}

    input_serializers = {'recompute': BillOfMaterialsRecomputeSerializer}

    @extend_schema(request=BillOfMaterialsRecomputeSerializer)
    @action(detail=False, methods=['post'], url_path='recompute')
    def recompute(self, request, **kwargs: Any):
        from koalixcrm.stock.services.bom_explosion import ExplosionDepthExceeded, explode

        bill_of_materials = self.action_input()['bill_of_materials']
        try:
            result = explode(bill_of_materials)
        except (ExplosionDepthExceeded, DjangoValidationError) as exc:
            raise serializers.ValidationError(
                {'bill_of_materials': getattr(exc, 'messages', [str(exc)])}) from exc
        rows = BillOfMaterialsExplosion.objects.filter(bill_of_materials=bill_of_materials)
        return Response({
            "depth_warning": result.depth_warning,
            "max_depth": result.max_depth,
            "rows": BillOfMaterialsExplosionJSONSerializer(rows, many=True).data,
        })
