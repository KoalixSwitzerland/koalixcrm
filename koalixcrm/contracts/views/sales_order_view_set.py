# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.contracts.models.sales_order import SalesOrder
from koalixcrm.contracts.serializers.nested_commercial_document import (
    SalesOrderNestedSerializer,
)
from koalixcrm.contracts.serializers.sales_order_serializer import (
    SalesOrderJSONSerializer,
)
from koalixcrm.contracts.views.nested_detail_mixin import NestedDetailMixin
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class SalesOrderViewSet(WorkspaceScopedViewSetMixin, NestedDetailMixin, BaseModelViewSet):
    queryset = SalesOrder.objects.all()
    serializer_class = SalesOrderJSONSerializer
    nested_serializer_class = SalesOrderNestedSerializer
