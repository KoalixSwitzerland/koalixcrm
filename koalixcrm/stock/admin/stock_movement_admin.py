# -*- coding: utf-8 -*-
"""StockMovementAdmin for koalixcrm stock (ADR-0011). Append-only: no
change/delete permission. The add-form routes through
`services/movement_posting.post_movement` — never a plain `obj.save()` —
so every admin-created movement also updates `OnHandRecord`/`StockBalance`
synchronously, exactly like the REST posting endpoint."""
from __future__ import annotations

import uuid

from django import forms
from django.contrib import admin
from django.core.exceptions import NON_FIELD_ERRORS, PermissionDenied, ValidationError
from django.db import transaction

from koalixcrm.core.admin.workspace_scoped_admin import WorkspaceScopedModelAdmin
from koalixcrm.products.services.price_rules import lock_variants
from koalixcrm.stock.models.choices import OwnerType
from koalixcrm.stock.models.stock_movement import StockMovement
from koalixcrm.stock.services.movement_posting import post_movement

#: Taken over by a reversal from the movement it reverses.
_MIRRORED = ('event_type', 'business_step', 'source_location', 'destination_location', 'product', 'variant',
             'batch', 'serial_unit', 'handling_unit', 'parent_serial_unit', 'parent_batch', 'aggregation_group',
             'qty', 'uom', 'unit_cost', 'cost_currency', 'owner_type', 'owner_party', 'disposition')


class _CheckedOnly(Exception):
    def __init__(self, movement):
        super().__init__()
        self.movement = movement


class StockMovementAdminForm(forms.ModelForm):
    #: The workspace and the user of the request, set by the admin.
    workspace = None
    user = None

    class Meta:
        model = StockMovement
        fields = ('event_type', 'business_step', 'occurred_at',
                  'source_location', 'destination_location',
                  'product', 'variant', 'batch', 'serial_unit', 'handling_unit',
                  'parent_serial_unit', 'parent_batch', 'aggregation_group',
                  'qty', 'uom', 'unit_cost', 'cost_currency', 'reason_code', 'document_type', 'document_id',
                  'owner_type', 'owner_party', 'disposition', 'idempotency_key',
                  'compensates')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The page of a posted movement is read-only and has no fields.
        if 'idempotency_key' not in self.fields:
            return
        self.fields['idempotency_key'].required = False
        self.fields['idempotency_key'].initial = uuid.uuid4
        # Filled by the posting: the product of the variant, `OWN`.
        self.fields['product'].required = False
        owner_type = self.fields['owner_type']
        owner_type.required = False
        owner_type.initial = None
        self.initial.pop('owner_type', None)
        owner_type.choices = [('', '---------'), *OwnerType.choices]
        if self.data.get(self.add_prefix('compensates')):
            for name in _MIRRORED:
                if name in self.fields:
                    self.fields[name].required = False

    def posting(self):
        """The arguments of `post_movement` for this form."""
        data = self.cleaned_data
        values = {name: data.get(name) for name in self.fields}
        for name in ('event_type', 'business_step', 'owner_type', 'disposition'):
            values[name] = values[name] or None
        values['idempotency_key'] = values['idempotency_key'] or uuid.uuid4()
        data['idempotency_key'] = values['idempotency_key']
        return dict(values, workspace=self.workspace, created_by=self.user)

    def clean(self):
        cleaned = super().clean()
        if self.errors or self.workspace is None:
            return cleaned
        # Posted and taken back, so that a refusal is shown at its field. The
        # variant is locked already, see `changeform_view`.
        try:
            with transaction.atomic():
                raise _CheckedOnly(post_movement(**self.posting()))
        except _CheckedOnly as checked:
            for name in _MIRRORED:
                if name in self.fields:
                    cleaned[name] = getattr(checked.movement, name)
        except ValidationError as error:
            errors = (error.error_dict if hasattr(error, 'error_dict')
                      else {NON_FIELD_ERRORS: error.error_list})
            for name, messages in errors.items():
                name = 'qty' if name == 'qty_base' else name
                self.add_error(name if name in self.fields else None, messages)
        return cleaned

    def _get_validation_exclusions(self):
        exclusions = super()._get_validation_exclusions()
        # Checked by the posting, under the lock.
        exclusions.update({'compensates', 'idempotency_key'})
        return exclusions


@admin.register(StockMovement)
class StockMovementAdmin(WorkspaceScopedModelAdmin, admin.ModelAdmin):
    form = StockMovementAdminForm
    list_display = ('id', 'occurred_at', 'business_step', 'variant', 'qty', 'uom',
                     'source_location', 'destination_location', 'disposition', 'owner_type')
    list_filter = ('workspace', 'business_step', 'event_type', 'disposition', 'owner_type')
    search_fields = ('variant__sku', 'idempotency_key', 'serial_unit__serial_number', 'batch__batch_number')
    date_hierarchy = 'occurred_at'
    autocomplete_fields = ('source_location', 'destination_location', 'product', 'variant',
                           'batch', 'serial_unit', 'handling_unit', 'parent_serial_unit',
                           'parent_batch', 'reason_code', 'owner_party', 'compensates')

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        if request.method != 'POST' or object_id is not None:
            return super().changeform_view(request, object_id, form_url, extra_context)
        # Read before the transaction: the lock of the variant comes before the
        # first read in it.
        variant_ids = [self._posted_id(request, 'variant')]
        reversed_id = self._posted_id(request, 'compensates')
        if reversed_id is not None:
            variant_ids += StockMovement._base_manager.filter(pk=reversed_id).values_list('variant_id', flat=True)
        with transaction.atomic():
            lock_variants(variant_ids)
            return super().changeform_view(request, object_id, form_url, extra_context)

    @staticmethod
    def _posted_id(request, name):
        value = request.POST.get(name, '')
        return int(value) if value.isdecimal() else None

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        return type(form.__name__, (form,), {
            'workspace': getattr(request, 'active_workspace', None), 'user': request.user})

    def response_add(self, request, obj, post_url_continue=None):
        from django.http import HttpResponseRedirect
        from django.urls import reverse

        self.message_user(request, "Stock movement posted.")
        return HttpResponseRedirect(
            reverse(f'admin:{obj._meta.app_label}_{obj._meta.model_name}_changelist')
        )

    def save_model(self, request, obj, form, change):
        if change:
            raise PermissionDenied("StockMovement rows are immutable and append-only.")

        # A superuser used to get a freshly created 'Default Workspace' here.
        # REQ-0028 AC-10: no code path invents a tenant, and the absence of an
        # active workspace is a refusal rather than a substitution.
        if getattr(request, 'active_workspace', None) is None:
            raise PermissionDenied('No active workspace.')

        movement = post_movement(**form.posting())
        obj.pk = movement.pk
        obj.recorded_at = movement.recorded_at
