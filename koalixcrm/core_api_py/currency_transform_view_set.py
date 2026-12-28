"""
CurrencyTransformViewSet for koalixcrm settings
"""

from __future__ import annotations

from koalixcrm.core.models.currency_transform import CurrencyTransform
from koalixcrm.core.serializers.currency_transform_serializer import (
    CurrencyTransformJSONSerializer,
)
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class CurrencyTransformViewSet(WorkspaceScopedViewSetMixin, BaseModelViewSet):
    workspace_lookup = 'product_type__workspace'
    queryset = CurrencyTransform.objects.all()
    serializer_class = CurrencyTransformJSONSerializer
