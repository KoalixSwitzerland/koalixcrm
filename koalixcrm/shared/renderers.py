# -*- coding: utf-8 -*-
"""Renderers of the REST API."""
from __future__ import annotations

from typing import Any

from rest_framework.renderers import BrowsableAPIRenderer


class BrowsableAPIRendererWithoutForms(BrowsableAPIRenderer):
    """The browsable API with the raw data form only.

    The generated HTML forms fill their select boxes with every row of a
    relation, also with rows of a kind the user may not read.
    """

    def get_rendered_html_form(self, *args: Any, **kwargs: Any) -> None:
        return None

    def get_filter_form(self, *args: Any, **kwargs: Any) -> None:
        return None
