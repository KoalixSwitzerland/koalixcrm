# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.contrib import admin, messages
from django.db.models import Model, QuerySet
from django.forms import ModelForm
from django.http import HttpRequest
from django.utils.translation import gettext as _

from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.pdf_export_messages import pdf_export_queued_message
from koalixcrm.core.report_access import report_permissions
from koalixcrm.reporting.admin.generic_project_link_admin import (
    GenericLinkInlineAdminView,
)
from koalixcrm.reporting.admin.reporting_period_admin import (
    ReportingPeriodInlineAdminView,
)
from koalixcrm.reporting.admin.task_admin import TaskInlineAdminView
from koalixcrm.reporting.costs import HidesCostsAdmin
from koalixcrm.reporting.models.project import Project


class ProjectAdminView(HidesCostsAdmin, WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('id',
                    'project_name',
                    'project_manager',
                    'project_status',
                    'planned_total_costs',
                    'planned_duration',
                    'effective_duration',
                    'effective_effort',
                    'effective_costs_confirmed',
                    'effective_costs_not_confirmed'
                    )

    list_display_links = ('id',)
    ordering = ('-id',)

    fieldsets = (
        (_('Project'), {
            'fields': ('project_name',
                       'description',
                       'project_status',
                       'project_manager',
                       'default_currency',
                       'default_template_set',)
        }),
    )

    inlines = [TaskInlineAdminView,
               GenericLinkInlineAdminView,
               ReportingPeriodInlineAdminView]
    actions = ['create_report_pdf', ]

    def save_model(self, request: HttpRequest, obj: Model, form: ModelForm, change: bool) -> None:
        if change:
            obj.last_modified_by = request.user
        else:
            obj.last_modified_by = request.user
            obj.staff = request.user
        super().save_model(request, obj, form, change)

    @requires(lambda admin_: report_permissions(admin_.model))
    def create_report_pdf(self, request: HttpRequest, queryset: QuerySet[Any]) -> None:
        """Enqueue an async PDFExportProcess per selected project. The Java
        pdf-export-service picks the message up from SQS, fetches the JSON
        snapshot from ``/projects/<id>/report-data/``, renders the PDF, and
        writes the result URL back onto the process row. Watch the PDF
        Export Processes admin for status.
        """
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess
        # No `or Workspace.objects.first()` fallback: attributing an export
        # to whichever tenant happens to sort first is a wrong answer, not a
        # lenient one (REQ-0028 AC-10).
        workspace = getattr(request, 'active_workspace', None)
        if workspace is None:
            self.message_user(
                request,
                _('No active workspace \u2014 switch to a workspace before exporting.'),
                level=messages.ERROR,
            )
            return
        queued = 0
        for obj in queryset:
            template_set = getattr(obj.default_template_set, 'monthly_project_summary_template', None)
            if not template_set:
                self.message_user(
                    request,
                    _("Monthly project summary template missing for %(project)s") % {'project': obj},
                    level=messages.ERROR,
                )
                continue
            PDFExportProcess.objects.create(
                workspace=workspace,
                source_model=obj.__class__.__name__,
                source_id=obj.id,
                template_set=template_set,
                triggered_by=request.user,
            )
            queued += 1
        if queued:
            self.message_user(
                request,
                pdf_export_queued_message(queued, _("project report")),
                level=messages.SUCCESS,
            )

    create_report_pdf.short_description = _("Create Report PDF")


class ProjectInlineAdminView(admin.TabularInline):
    model = Project
    readonly_fields = ('link_to_project',
                       'project_name',
                       'description',
                       'project_status',
                       'project_manager',
                       'default_template_set')
    fieldsets = (
        (_('Project'), {
            'fields': ('link_to_project',
                       'project_name',
                       'description',
                       'project_status',
                       'project_manager',
                       'default_template_set')
        }),
    )
    extra = 0

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False
