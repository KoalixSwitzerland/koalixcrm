# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db.models import Model, QuerySet
from django.forms import BaseInlineFormSet, ModelForm
from django.http import HttpRequest
from django.utils.translation import gettext as _

from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.pdf_export_messages import pdf_export_queued_message
from koalixcrm.core.report_access import report_permissions
from koalixcrm.reporting.admin.work_admin import WorkInlineAdminView
from koalixcrm.reporting.models.reporting_period import (
    ReportingPeriod,
    ReportingPeriodAdminForm,
)


class ReportingPeriodAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    form = ReportingPeriodAdminForm
    list_display = ('id',
                    'project',
                    'title',
                    'begin',
                    'end',
                    'status')

    list_display_links = ('id',)
    ordering = ('-id',)

    fieldsets = (
        (_('ReportingPeriod'), {
            'fields': ('project',
                       'title',
                       'begin',
                       'end',
                       'status')
        }),
    )

    inlines = [WorkInlineAdminView, ]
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
        """Enqueue an async PDFExportProcess per selected reporting period.
        The Java worker fetches ``/reporting-periods/<id>/report-data/``
        for the period-scoped snapshot, then renders + uploads the PDF.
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
                obj.project.default_template_set, 'monthly_project_summary_template', None
            )
            if not template_set:
                self.message_user(
                    request,
                    _("Monthly project summary template missing on project %(project)s") % {
                        'project': obj.project
                    },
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
                pdf_export_queued_message(queued, _("reporting-period report")),
                level=messages.SUCCESS,
            )

    create_report_pdf.short_description = _("Create Report PDF")


class ReportingPeriodInlineForm(ReportingPeriodAdminForm):
    """The rules of the reporting period page, for the rows of the project page."""

    def clean(self) -> dict[str, Any]:
        # Untouched rows must not block saving the project; incomplete ones
        # are reported by their fields.
        if self.has_changed() and all(self.cleaned_data.get(name) for name in ('project', 'begin', 'end')):
            if self.cleaned_data['project'].pk is not None:
                super().clean()
        return self.cleaned_data


class ReportingPeriodInlineFormSet(BaseInlineFormSet):
    def clean(self) -> None:
        """Rows submitted together are not yet stored, so compare them here."""
        super().clean()
        rows = [(form.has_changed(), form.cleaned_data.get('begin'), form.cleaned_data.get('end'))
                for form in self.forms if form.cleaned_data.get('begin') and form.cleaned_data.get('end')]
        for index, (changed, begin, end) in enumerate(rows):
            if any((changed or other_changed) and begin < other_end and other_begin < end
                   for other_changed, other_begin, other_end in rows[index + 1:]):
                raise ValidationError(_('The reporting periods overlap each other.'))


class ReportingPeriodInlineAdminView(admin.TabularInline):
    model = ReportingPeriod
    form = ReportingPeriodInlineForm
    formset = ReportingPeriodInlineFormSet
    extra = 0
    fieldsets = (
        (_('ReportingPeriod'), {
            'fields': ('project',
                       'title',
                       'begin',
                       'end',
                       'status')
        }),
    )

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        # The rules of a period need a project that exists.
        return obj is not None and super().has_add_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False
