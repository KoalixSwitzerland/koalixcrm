# -*- coding: utf-8 -*-
"""REST side of ``contracts.document_access`` for the rows of a document."""
from __future__ import annotations

from typing import Any

from rest_framework.exceptions import PermissionDenied

from koalixcrm.contracts.document_access import may, restrict_to_documents


class DocumentRowViewSetMixin:
    """Rows are read with a readable document and written with a changeable one.
    Comes before ``WorkspaceScopedViewSetMixin``."""

    def get_queryset(self) -> Any:
        return restrict_to_documents(super().get_queryset(), self.request.user, 'view', 'commercial_document__')

    def perform_create(self, serializer: Any) -> None:
        self._require_change(serializer.validated_data.get('commercial_document'))
        super().perform_create(serializer)

    def perform_update(self, serializer: Any) -> None:
        current = serializer.instance.commercial_document
        self._require_change(current)
        # Moving a row needs the right on both documents.
        self._require_change(serializer.validated_data.get('commercial_document', current))
        super().perform_update(serializer)

    def perform_destroy(self, instance: Any) -> None:
        self._require_change(instance.commercial_document)
        super().perform_destroy(instance)

    def _require_change(self, document: Any) -> None:
        if not may(self.request.user, 'change', document):
            raise PermissionDenied('You may not change the document of this row.')
