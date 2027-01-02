# -*- coding: utf-8 -*-
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from koalixcrm.contracts.models.commercial_document_position import (
    CommercialDocumentPosition,
)
from koalixcrm.contracts.position_variant import variant_for


class CommercialDocumentPositionJSONSerializer(serializers.ModelSerializer):
    class Meta:
        model = CommercialDocumentPosition
        fields = '__all__'
        read_only_fields = ('workspace',)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        stored = self.instance
        product = attrs['product_type'] if 'product_type' in attrs else getattr(stored, 'product_type', None)
        view = self.context.get('view')
        workspace = view._resolve_workspace() if view is not None else None
        if product is not None and workspace is not None and product.workspace_id != workspace.pk:
            # The view set refuses the product; no answer here depends on it.
            return attrs
        try:
            attrs['variant'] = variant_for(
                product,
                attrs['variant'] if 'variant' in attrs else getattr(stored, 'variant', None),
                getattr(stored, 'product_type_id', None),
                getattr(stored, 'variant_id', None),
            )
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.message_dict) from error
        return attrs
