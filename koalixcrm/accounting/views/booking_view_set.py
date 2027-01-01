# -*- coding: utf-8 -*-
from koalixcrm.accounting.models import Booking
from koalixcrm.accounting.serializers.booking_serializer import BookingJSONSerializer
from koalixcrm.shared.base_model_view_set import BaseModelViewSet
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class BookingViewSet(WorkspaceScopedViewSetMixin, BaseModelViewSet):
    queryset = Booking.objects.all()
    serializer_class = BookingJSONSerializer
