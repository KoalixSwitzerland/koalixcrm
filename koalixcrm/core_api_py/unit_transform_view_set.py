"""
UnitTransformViewSet for koalixcrm settings
"""

from __future__ import annotations

from koalixcrm.core.models.unit_transform import UnitTransform
from koalixcrm.core.serializers.unit_transform_serializer import (
    UnitTransformJSONSerializer,
)
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class UnitTransformViewSet(WorkspaceScopedViewSetMixin, BaseModelViewSet):
    workspace_lookup = 'product_type__workspace'
    queryset = UnitTransform.objects.all()
    serializer_class = UnitTransformJSONSerializer
