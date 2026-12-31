# -*- coding: utf-8 -*-
from koalixcrm.accounting.models import ProductCategory
from koalixcrm.accounting.serializers.product_category_serializer import (
    ProductCategoryJSONSerializer,
)
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class ProductCategoryViewSet(WorkspaceScopedViewSetMixin, BaseModelViewSet):
    queryset = ProductCategory.objects.all()
    serializer_class = ProductCategoryJSONSerializer
