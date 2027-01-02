# -*- coding: utf-8 -*-
"""`AttributeGroup` is hybrid-scoped: own rows per workspace plus shared GLOBAL rows."""
from __future__ import annotations

from koalixcrm.products.models.attribute_group import AttributeGroup
from koalixcrm.products.serializers.attribute_group_serializer import (
    AttributeGroupJSONSerializer,
)
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import OwnOrSharedViewSetMixin


class AttributeGroupViewSet(RejectedWritesViewSetMixin, OwnOrSharedViewSetMixin, BaseModelViewSet):
    serializer_class = AttributeGroupJSONSerializer
    queryset = AttributeGroup.objects.all()
