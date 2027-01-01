# -*- coding: utf-8 -*-
from __future__ import annotations

from django.utils.translation import gettext as _
from rest_framework import serializers

from koalixcrm.reporting.models.work import Work
from koalixcrm.reporting.serializers.work_serializer import WorkJSONSerializer
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class WorkViewSet(WorkspaceScopedViewSetMixin, BaseModelViewSet):
    queryset = Work.objects.all()
    serializer_class = WorkJSONSerializer

    def perform_destroy(self, instance: Work) -> None:
        if instance.confirmed():
            raise serializers.ValidationError(_('The reporting period is closed.'))
        super().perform_destroy(instance)
