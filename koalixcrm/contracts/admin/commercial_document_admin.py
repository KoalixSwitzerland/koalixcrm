# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from django.apps import apps
from django.contrib import admin, messages
from django.utils.translation import gettext as _

import koalixcrm.contracts.models.calculations
from koalixcrm.contracts.admin.commercial_document_media_admin import (
    CommercialDocumentS3MediaInline,
)
from koalixcrm.contracts.admin.commercial_document_position_admin import (
    CommercialDocumentInlinePosition,
)
from koalixcrm.contracts.admin.document_access_mixins import ParentRightInline
from koalixcrm.contracts.booked import is_booked
from koalixcrm.contracts.models.commercial_document import (
    CommercialDocumentAddressAssignment,
    CommercialDocumentEmailAssignment,
    CommercialDocumentPhoneAssignment,
    TextParagraphInCommercialDocument,
)
from koalixcrm.contracts.models.commercial_document_position import (
    CommercialDocumentPosition,
)
from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.core.exceptions import RecordLocked
from koalixcrm.core.pdf_export_messages import pdf_export_queued_message
from koalixcrm.core.report_access import report_permissions

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from django.forms import ModelForm
    from django.http import HttpRequest, HttpResponse, HttpResponseRedirect

    from koalixcrm.contracts.models.commercial_document import CommercialDocument as CommercialDocumentModel


class CommercialDocumentTextParagraph(ParentRightInline, admin.StackedInline):
    model = TextParagraphInCommercialDocument
    extra = 1
    classes = ['collapse']
    fieldsets = (
        ('Basics', {
            'fields': ('text_paragraph', 'purpose', )
        }),
    )
    allow_add = True


class CommercialDocumentPostalAddress(ParentRightInline, admin.StackedInline):
    model = CommercialDocumentAddressAssignment
    extra = 1
    classes = ['collapse']
    raw_id_fields = ('address',)
    fieldsets = (
        ('Basics', {
            'fields': ('address',
                       'purpose',
                       'is_primary',
                       'valid_from',
                       'valid_to')
        }),
    )
    allow_add = True


class CommercialDocumentPhoneAddress(ParentRightInline, admin.TabularInline):
    model = CommercialDocumentPhoneAssignment
    extra = 1
    classes = ['collapse']
    raw_id_fields = ('phone_number',)
    fieldsets = (
        ('Basics', {
            'fields': ('phone_number', 'purpose', 'is_primary',)
        }),
    )
    allow_add = True


class CommercialDocumentEmailAddress(ParentRightInline, admin.TabularInline):
    model = CommercialDocumentEmailAssignment
    extra = 1
    classes = ['collapse']
    raw_id_fields = ('email',)
    fieldsets = (
        ('Basics', {
            'fields': ('email', 'purpose', 'is_primary',)
        }),
    )
    allow_add = True


class OptionCommercialDocument(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    list_display = ('id',
                    'description',
                    'contract',
                    'party',
                    'currency',
                    'staff',
                    'last_modified_by',
                    'last_calculated_price',
                    'last_calculated_tax',
                    'last_pricing_date',
                    'last_modification',
                    'last_print_date')
    list_display_links = ('id',)
    list_filter = ('workspace',
                   'party',
                   'contract',
                   'currency',
                   'staff',
                   'last_modification')
    ordering = ('-id',)
    search_fields = ('contract__id',
                     'party__display_name',
                     'currency__description')

    fieldsets = (
        (_('Sales Contract'), {
            'fields': ('contract',
                       'description',
                       'party',
                       'currency',
                       'discount',
                       'staff',
                       'party_reference',
                       'ext_business_appl_references',
                       'template_set',
                       'custom_date_field')
        }),
    )
    #: Read only once the document is booked.
    locked_fields: tuple[str, ...] = ("discount", "currency")
    save_as = True
    inlines = [CommercialDocumentInlinePosition, CommercialDocumentTextParagraph,
               CommercialDocumentPostalAddress, CommercialDocumentPhoneAddress,
               CommercialDocumentEmailAddress, CommercialDocumentS3MediaInline]

    def get_readonly_fields(self, request: HttpRequest, obj: CommercialDocumentModel | None = None) -> Any:
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and is_booked(obj):
            fields = (*fields, *self.locked_fields)
        return fields

    def render_change_form(self, request: HttpRequest, context: dict, *args: Any, **kwargs: Any) -> Any:
        response = super().render_change_form(request, context, *args, **kwargs)
        obj = kwargs.get("obj") or context.get("original")
        # A copy would take over neither the locked fields nor the positions.
        if obj is not None and is_booked(obj):
            response.context_data["save_as"] = False
        return response

    def response_add(
        self, request: HttpRequest, obj: CommercialDocumentModel, post_url_continue: str | None = None
    ) -> HttpResponse:
        new_obj = self.after_saving_model_and_related_inlines(request, obj)
        new_obj.custom_date_field = date.today().__str__()
        return super(OptionCommercialDocument, self).response_add(request=request,
                                                             obj=new_obj,
                                                             post_url_continue=post_url_continue)

    def response_change(self, request: HttpRequest, new_object: CommercialDocumentModel) -> HttpResponse:
        obj = self.after_saving_model_and_related_inlines(request, new_object)
        return super(OptionCommercialDocument, self).response_change(request, obj)

    def after_saving_model_and_related_inlines(
        self, request: HttpRequest, obj: CommercialDocumentModel
    ) -> CommercialDocumentModel:
        no_price_errors = (CommercialDocumentPosition.NoPriceFound,)
        if apps.is_installed('koalixcrm.products'):
            from koalixcrm.products.models.product import Product

            no_price_errors = no_price_errors + (Product.NoPriceFound,)
        try:
            koalixcrm.contracts.models.calculations.Calculations.calculate_document_price(obj, date.today())
            self.message_user(request, "Successfully calculated Prices")
        except RecordLocked as e:
            self.message_user(request, str(e), level=messages.WARNING)
        except no_price_errors as e:
            self.message_user(request, "Unsuccessful in updating the Prices " + e.__str__(), level=messages.ERROR)
        return obj

    def save_model(
        self, request: HttpRequest, obj: CommercialDocumentModel, form: ModelForm, change: bool
    ) -> None:
        if change:
            obj.last_modified_by = request.user
        else:
            obj.last_modified_by = request.user
            obj.staff = request.user
        super().save_model(request, obj, form, change)

    @requires('contract_object_management.add_quotation')
    def create_quotation(self, request: HttpRequest, queryset: QuerySet[CommercialDocumentModel]) -> HttpResponse | HttpResponseRedirect | None:
        from koalixcrm.contracts.views.newdocument import CreateNewDocumentView
        for obj in queryset:
            response = CreateNewDocumentView.create_new_document(self,
                                                                 request,
                                                                 obj,
                                                                 koalixcrm.contracts.models.quotation.Quotation,
                                                                 ("/admin/contract_object_management/"+obj.__class__.__name__.lower()+"/"))
            return response

    create_quotation.short_description = _("Create Quotation")

    @requires('contract_object_management.add_invoice')
    def create_invoice(self, request: HttpRequest, queryset: QuerySet[CommercialDocumentModel]) -> HttpResponse | HttpResponseRedirect | None:
        from koalixcrm.contracts.views.newdocument import CreateNewDocumentView
        for obj in queryset:
            response = CreateNewDocumentView.create_new_document(self,
                                                                 request,
                                                                 obj,
                                                                 koalixcrm.contracts.models.invoice.Invoice,
                                                                 ("/admin/contract_object_management/"+obj.__class__.__name__.lower()+"/"))
            return response

    create_invoice.short_description = _("Create Invoice")

    @requires('contract_object_management.add_salesorder')
    def create_sales_order(self, request: HttpRequest, queryset: QuerySet[CommercialDocumentModel]) -> HttpResponse | HttpResponseRedirect | None:
        from koalixcrm.contracts.views.newdocument import CreateNewDocumentView
        for obj in queryset:
            response = CreateNewDocumentView.create_new_document(self,
                                                                 request,
                                                                 obj,
                                                                 koalixcrm.contracts.models.sales_order.SalesOrder,
                                                                 ("/admin/contract_object_management/"+obj.__class__.__name__.lower()+"/"))
            return response

    create_sales_order.short_description = _("Create Sales Order")

    @requires('contract_object_management.add_despatchadvice')
    def create_despatch_advice(self, request: HttpRequest, queryset: QuerySet[CommercialDocumentModel]) -> HttpResponse | HttpResponseRedirect | None:
        from koalixcrm.contracts.views.newdocument import CreateNewDocumentView
        for obj in queryset:
            response = CreateNewDocumentView.create_new_document(self,
                                                                 request,
                                                                 obj,
                                                                 koalixcrm.contracts.models.despatch_advice.DespatchAdvice,
                                                                 ("/admin/contract_object_management/"+obj.__class__.__name__.lower()+"/"))
            return response

    create_despatch_advice.short_description = _("Create Despatch Advice")

    @requires('contract_object_management.add_paymentreminder')
    def create_payment_reminder(self, request: HttpRequest, queryset: QuerySet[CommercialDocumentModel]) -> HttpResponse | HttpResponseRedirect | None:
        from koalixcrm.contracts.views.newdocument import CreateNewDocumentView
        for obj in queryset:
            response = CreateNewDocumentView.create_new_document(self,
                                                                 request,
                                                                 obj,
                                                                 koalixcrm.contracts.models.payment_reminder.PaymentReminder,
                                                                 ("/admin/contract_object_management/"+obj.__class__.__name__.lower()+"/"))
            return response

    create_payment_reminder.short_description = _("Create Payment Reminder")

    @requires('contract_object_management.add_purchaseorder')
    def create_purchase_order(self, request: HttpRequest, queryset: QuerySet[CommercialDocumentModel]) -> HttpResponse | HttpResponseRedirect | None:
        from koalixcrm.contracts.views.newdocument import CreateNewDocumentView
        for obj in queryset:
            response = CreateNewDocumentView.create_new_document(self,
                                                                 request,
                                                                 obj,
                                                                 koalixcrm.contracts.models.purchase_order.PurchaseOrder,
                                                                 ("/admin/contract_object_management/"+obj.__class__.__name__.lower()+"/"))
            return response

    create_purchase_order.short_description = _("Create Purchase Order")

    @requires(lambda admin_: report_permissions(admin_.model))
    def create_pdf_async(self, request: HttpRequest, queryset: QuerySet[CommercialDocumentModel]) -> None:
        from koalixcrm.core.models.pdf_export_process import PDFExportProcess
        queued = 0
        for obj in queryset:
            if not obj.template_set:
                self.message_user(
                    request,
                    _("Template-set missing for %(doc)s") % {"doc": obj},
                    level=messages.ERROR,
                )
                continue
            PDFExportProcess.objects.create(
                workspace=getattr(request, 'active_workspace', None) or obj.workspace,
                source_model=obj.__class__.__name__,
                source_id=obj.id,
                template_set=obj.template_set,
                triggered_by=request.user,
            )
            queued += 1
        if queued:
            self.message_user(
                request,
                pdf_export_queued_message(queued),
                level=messages.SUCCESS,
            )

    create_pdf_async.short_description = _("Create PDF")

    if apps.is_installed('koalixcrm.reporting'):
        @requires('reporting.add_project', 'reporting.add_task', 'reporting.add_generictasklink',
                  'reporting.add_genericprojectlink')
        def create_project(
            self, request: HttpRequest, queryset: QuerySet[CommercialDocumentModel]
        ) -> HttpResponse | HttpResponseRedirect | None:
            from koalixcrm.reporting.views.create_task import CreateTaskView
            for obj in queryset:
                response = CreateTaskView.create_project(
                    self,
                    request,
                    obj,
                    ("/admin/contract_object_management/" + obj.__class__.__name__.lower() + "/"),
                )
                return response

        create_project.short_description = _("Create Project")
