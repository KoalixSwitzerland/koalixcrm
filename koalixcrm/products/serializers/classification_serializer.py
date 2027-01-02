# -*- coding: utf-8 -*-
from __future__ import annotations

from koalixcrm.products.models.classification import Classification, ClassificationNode
from koalixcrm.shared.rejected_writes import StrictModelSerializer


class ClassificationJSONSerializer(StrictModelSerializer):
    class Meta:
        model = Classification
        fields = ('id', 'code', 'name', 'description')


class ClassificationNodeJSONSerializer(StrictModelSerializer):
    class Meta:
        model = ClassificationNode
        fields = ('id', 'classification', 'parent', 'code', 'name', 'level')
