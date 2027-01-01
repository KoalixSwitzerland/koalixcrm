from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext as _
from rest_framework import serializers

from koalixcrm.reporting.models.human_resource import HumanResource
from koalixcrm.reporting.models.reporting_period import ReportingPeriod
from koalixcrm.reporting.models.task import Task
from koalixcrm.reporting.models.work import Work
from koalixcrm.reporting.serializers.human_resource_serializer import (
    OptionHumanResourceJSONSerializer,
)
from koalixcrm.reporting.serializers.reporting_period_serializer import (
    OptionReportingPeriodJSONSerializer,
)
from koalixcrm.reporting.serializers.task_serializer import OptionTaskJSONSerializer
from koalixcrm.shared.serializer_relations import apply_update, require_ids


class OptionWorkJSONSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    human_resource = OptionHumanResourceJSONSerializer(required=False, read_only=True)
    reporting_period = OptionReportingPeriodJSONSerializer(required=False, read_only=True)
    task = OptionTaskJSONSerializer(required=False, read_only=True)
    date = serializers.DateField(required=False)
    start_time = serializers.DateTimeField(required=False)
    stop_time = serializers.DateTimeField(required=False)
    worked_hours = serializers.DecimalField(max_digits=10, decimal_places=2, required=False)
    short_description = serializers.CharField(required=False)
    description = serializers.CharField(required=False)

    class Meta:
        model = Work
        fields = ('id',
                  'human_resource',
                  'reporting_period',
                  'task',
                  'date',
                  'start_time',
                  'stop_time',
                  'worked_hours',
                  'short_description',
                  'description',)


class WorkJSONSerializer(serializers.ModelSerializer):
    human_resource = OptionHumanResourceJSONSerializer()
    reporting_period = OptionReportingPeriodJSONSerializer()
    task = OptionTaskJSONSerializer()
    date = serializers.DateField()
    start_time = serializers.DateTimeField(allow_null=True, required=False)
    stop_time = serializers.DateTimeField(allow_null=True, required=False)
    worked_hours = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True, required=False)
    short_description = serializers.CharField()
    description = serializers.CharField()

    class Meta:
        model = Work
        fields = ('id',
                  'human_resource',
                  'reporting_period',
                  'task',
                  'date',
                  'start_time',
                  'stop_time',
                  'worked_hours',
                  'short_description',
                  'description',)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """A closed reporting period is not written to. The times follow the model's
        rule: either start and stop, or the worked hours."""
        target = (attrs.get('reporting_period') or {}).get('id')
        closed = self.instance is not None and self.instance.confirmed()
        if closed or ReportingPeriod.objects.filter(pk=target, status__is_done=True).exists():
            raise serializers.ValidationError(_('The reporting period is closed.'))
        if self.instance is None:
            require_ids(attrs, ('human_resource', 'reporting_period', 'task'))
        names = ('start_time', 'stop_time', 'worked_hours')
        times = Work(**{name: attrs.get(name, getattr(self.instance, name, None)) for name in names})
        try:
            times.check_working_hours()
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.messages) from error
        return attrs

    def create(self, validated_data: dict[str, Any]) -> Work:
        work = Work()
        if 'workspace' in validated_data:
            work.workspace = validated_data.pop('workspace')
        # Deserialize human_resource
        human_resource = validated_data.pop('human_resource')
        if human_resource:
            if human_resource.get('id', None):
                work.human_resource = HumanResource.objects.get(id=human_resource.get('id', None))
            else:
                work.human_resource = None
        # Deserialize reporting_period
        reporting_period = validated_data.pop('reporting_period')
        if reporting_period:
            if reporting_period.get('id', None):
                work.reporting_period = ReportingPeriod.objects.get(id=reporting_period.get('id', None))
            else:
                work.reporting_period = None
        # Deserialize task
        task = validated_data.pop('task')
        if task:
            if task.get('id', None):
                work.task = Task.objects.get(id=task.get('id', None))
            else:
                work.task = None
        work.date = validated_data.get('date')
        work.start_time = validated_data.get('start_time')
        work.stop_time = validated_data.get('stop_time')
        work.worked_hours = validated_data.get('worked_hours')
        work.short_description = validated_data.get('short_description')
        work.description = validated_data.get('description')
        work.save()
        return work

    def update(self, work: Work, validated_data: dict[str, Any]) -> Work:
        return apply_update(work, validated_data, {
            'human_resource': HumanResource,
            'reporting_period': ReportingPeriod,
            'task': Task,
        })
