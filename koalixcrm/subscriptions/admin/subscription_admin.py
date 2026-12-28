# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any

from django.contrib import admin
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.utils.translation import gettext as _

from koalixcrm.core.admin.action_permissions import requires
from koalixcrm.core.admin.workspace_scoped_admin import RelationScopedModelAdmin
from koalixcrm.subscriptions.models import *
from koalixcrm.subscriptions.models.subscription_type import SubscriptionType


def _types_of(workspace: Any) -> Q:
    # A type without a product belongs to no workspace.
    return Q(product_type__workspace=workspace) | Q(product_type__isnull=True)


class AdminSubscriptionEvent(admin.TabularInline):
    model = SubscriptionEvent
    extra = 1
    classes = ('collapse-open',)
    fieldsets = (
        ('Basics', {
            'fields': (
                'event_date',
                'event',)
        }),
    )
    allow_add = True


class InlineSubscription(admin.TabularInline):
    model = Subscription
    extra = 1
    classes = ('collapse-open',)
    readonly_fields = ('contract',
                       'subscription_type')
    fieldsets = (
        (_('Basics'), {
            'fields': (
                'contract',
                'subscription_type')
        }),
    )
    allow_add = False


class OptionSubscription(RelationScopedModelAdmin, admin.ModelAdmin):
    workspace_lookup = 'contract__workspace'

    list_display = ('id',
                    'contract',
                    'subscription_type',)
    ordering = ('id',
                'contract',
                'subscription_type')
    search_fields = ('id',
                     'contract',)
    fieldsets = (
        (_('Basics'), {
            'fields': (
                'contract',
                'subscription_type',)
        }),
    )
    inlines = [AdminSubscriptionEvent]

    def formfield_for_foreignkey(self, db_field: Any, request: Any, **kwargs: Any) -> Any:
        active = getattr(request, 'active_workspace', None)
        if db_field.name == 'subscription_type' and active is not None:
            kwargs['queryset'] = SubscriptionType.objects.filter(_types_of(active))
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @staticmethod
    @requires('contract_object_management.add_invoice')
    def create_invoice(queryset: Any) -> HttpResponseRedirect:
        for obj in queryset:
            invoice = obj.create_invoice()
            response = HttpResponseRedirect('/admin/crm/invoice/' + str(invoice.id))
        return response
    create_invoice.short_description = _("Create Invoice")

    @staticmethod
    def create_quotation(queryset: Any) -> HttpResponseRedirect:
        for obj in queryset:
            invoice = obj.create_invoice()
            response = HttpResponseRedirect('/admin/crm/invoice/' + str(invoice.id))
        return response

    def save_model(self, request: Any, obj: Any, form: Any, change: bool) -> None:
        if change:
            obj.last_modified_by = request.user
        else:
            obj.last_modified_by = request.user
            obj.staff = request.user
        obj.save()

    actions = ['create_subscription_pdf', 'create_invoice']


class OptionSubscriptionType(RelationScopedModelAdmin, admin.ModelAdmin):

    def visible_in(self, workspace: Any) -> Q:
        return _types_of(workspace)

    list_display = ('id',)
    list_display_links = ('id',)
    ordering = ('id', )
    search_fields = ('id',)
    fieldsets = (
        (_('Basics'), {
            'fields': (
                'cancellation_period',
                'automatic_contract_extension',
                'automatic_contract_extension_reminder',
                'minimum_duration',
                'payment_interval',
                'contract_document')
        }),
    )


@requires('subscriptions.add_subscription')
def create_subscription(a: Any, request: Any, queryset: Any) -> HttpResponseRedirect:
    for contract in queryset:
        subscription = Subscription()
        subscription.create_subscription_from_contract(crmmodels.Contract.objects.get(id=contract.id))
        response = HttpResponseRedirect('/admin/subscriptions/' + str(subscription.id))
    return response


create_subscription.short_description = _("Create Subscription")


class KoalixcrmPluginInterface(object):
    contractInlines = [InlineSubscription]
    contractActions = [create_subscription]
    invoiceInlines = []
    invoiceActions = []
    quotationInlines = []
    quotationActions = []
    customerInlines = []
    customerActions = []


admin.site.register(Subscription, OptionSubscription)
admin.site.register(SubscriptionType, OptionSubscriptionType)
