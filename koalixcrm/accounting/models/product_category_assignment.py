# -*- coding: utf-8 -*-
"""Optional-peer linkage between `products.ProductType` and
`accounting.ProductCategory`.

Historically `products.ProductType` carried a FK `accounting_product_category`
pointing at `accounting.ProductCategory`. That coupling broke the
fork-isolation invariant: WFS does not install `koalixcrm.accounting`.
CR-2c relocates the linkage here as a one-to-one assignment.
"""

from typing import Any

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext as _

from koalixcrm.accounting.models.product_category import ProductCategory
from koalixcrm.core.models.workspace_scoped import WorkspaceScopedModel


class ProductCategoryAssignment(WorkspaceScopedModel):
    id = models.BigAutoField(primary_key=True)
    product_type = models.OneToOneField(
        "products.Product",
        on_delete=models.CASCADE,
        related_name="product_category_assignment",
        verbose_name=_("Product"),
    )
    category = models.ForeignKey(
        ProductCategory,
        on_delete=models.PROTECT,
        verbose_name=_("Accounting Product Category"),
        related_name="product_type_assignments",
    )

    class Meta:
        app_label = "accounting"
        verbose_name = _("Product Category Assignment")
        verbose_name_plural = _("Product Category Assignments")

    def clean(self) -> None:
        super().clean()
        if self.product_type_id and self.category_id \
                and self.product_type.workspace_id != self.category.workspace_id:
            raise ValidationError({"category": _("This object does not exist in this workspace.")})

    def save(self, *args: Any, **kwargs: Any) -> None:
        # The assignment lives where its product lives.
        self.workspace_id = self.product_type.workspace_id
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return _("Category for product: ") + str(self.product_type)
