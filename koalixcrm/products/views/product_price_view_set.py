"""
ProductPriceViewSet for koalixcrm products
"""
from __future__ import annotations

from django.core.exceptions import ValidationError

from koalixcrm.shared.base_model_view_set import BaseModelViewSet

from ..models.product_price import ProductPrice
from ..serializers.product_price_serializer import ProductPriceJSONSerializer
from ..services.price_rules import lock_variants, price_errors
from koalixcrm.shared.rejected_writes import RejectedWritesViewSetMixin
from koalixcrm.shared.workspace_scoped_view_set import WorkspaceScopedViewSetMixin


class ProductPriceViewSet(RejectedWritesViewSetMixin, WorkspaceScopedViewSetMixin, BaseModelViewSet):
    """Prices of product variants.

    A price applies to a document position only for the variant of the position.
    Precedence, highest first:

    1. A price of an applicable price list: one with a customer segment the
       customer of the document is a member of, and without a channel.
    2. A price without a price list.
    3. The customer group factor, applied to the price of 1 or 2.

    Within a level the lowest converted price applies.
    """

    serializer_class = ProductPriceJSONSerializer
    queryset = ProductPrice.objects.all()

    def _save_in_workspace(self, serializer):
        """Runs in the transaction of the write."""
        stored = serializer.instance
        data = serializer.validated_data
        variant_id = data['variant'].pk if 'variant' in data else stored.variant_id
        # The first statement of the transaction.
        lock_variants([variant_id])
        price = ProductPrice() if stored is None else ProductPrice._base_manager.get(pk=stored.pk)
        for name, value in data.items():
            setattr(price, name, value)
        price.workspace_id = self._resolve_workspace().pk
        errors = price_errors(price)
        if errors:
            raise ValidationError(errors)
        super()._save_in_workspace(serializer)
