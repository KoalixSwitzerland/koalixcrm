# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.contrib import admin, messages
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext as _

from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.pdf_export_messages import pdf_export_queued_message
from koalixcrm.core.report_access import report_permissions
from koalixcrm.reporting.admin.resource_price_admin import ResourcePriceInlineAdminView


class HumanResourceAdminView(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('id',
                    'user',
                    'resource_manager',
                    'resource_type')
    list_display_links = ('id',
                          'user')
    list_filter = ('user',)
    ordering = ('id',)
    search_fields = ('id',
                     'user')
    fieldsets = (
        (_('Basics'), {
            'fields': ('user',
                       'resource_manager',
                       'resource_type')
        }),
    )

    @requires(lambda admin_: report_permissions(admin_.model))
    def create_work_report_pdf(self, request: HttpRequest, queryset: QuerySet[Any]) -> None:
        """Enqueue an async PDFExportProcess per selected human resource. The
        Java worker fetches ``/human-resources/<id>/work-report-data/`` and
        renders the work_report XSL.

        TODO(#404): re-introduce the date-range form once
        ``PDFExportProcess`` has a ``params`` JSONField — until then the
        worker hits the endpoint without query args and the report covers
        the trailing 60 days (the legacy default).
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
            template_set = getattr(
                obj.user.default_template_set, 'work_report_template', None
            )
            if not template_set:
                self.message_user(
                    request,
                    _("Work report template missing for %(hr)s") % {'hr': obj},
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
                pdf_export_queued_message(queued, _("work report")),
                level=messages.SUCCESS,
            )

    create_work_report_pdf.short_description = _("Work Report PDF")

    save_as = True
    actions = [create_work_report_pdf]
    inlines = [ResourcePriceInlineAdminView]
