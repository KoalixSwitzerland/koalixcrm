# -*- coding: utf-8 -*-
"""`AttributeDefinition` is hybrid-scoped: own rows per workspace plus shared GLOBAL rows."""
from __future__ import annotations

from koalixcrm.products.models.attribute_definition import AttributeDefinition
from koalixcrm.products.serializers.attribute_definition_serializer import (
    AttributeDefinitionJSONSerializer,
)
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import OwnOrSharedViewSetMixin


class AttributeDefinitionViewSet(RejectedWritesViewSetMixin, OwnOrSharedViewSetMixin, BaseModelViewSet):
    serializer_class = AttributeDefinitionJSONSerializer
    queryset = AttributeDefinition.objects.all()
