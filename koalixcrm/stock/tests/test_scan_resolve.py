# -*- coding: utf-8 -*-
"""ADR-0016: scan-resolve service tests — each identifier type, GS1-beats-
free-text precedence, free-text multi-hit 409, cross-workspace isolation,
and catalog-wide GTIN resolution."""
import pytest
from django.test import TestCase

from koalixcrm.stock.services import scan_resolve
from koalixcrm.core.tests.factories.workspace_factory import DefaultWorkspaceFactory
from koalixcrm.products.tests.factories.product_variant_factory import StandardProductVariantFactory
from koalixcrm.stock.tests.factories.handling_unit_factory import StandardHandlingUnitFactory
from koalixcrm.stock.tests.factories.location_factory import StandardLocationFactory
from koalixcrm.stock.tests.factories.serial_unit_factory import StandardSerialUnitFactory


class ScanResolveTest(TestCase):
    def setUp(self):
        self.workspace = DefaultWorkspaceFactory()
        self.other_workspace = DefaultWorkspaceFactory(name="Other Workspace")

    @pytest.mark.back_end_tests
    def test_resolve_location_by_gln(self):
        location = StandardLocationFactory(workspace=self.workspace, external_ref="1234567890128")
        match = scan_resolve.resolve("(414)1234567890128", workspace=self.workspace)
        self.assertEqual(match.kind, "location")
        self.assertEqual(match.id, location.pk)
        self.assertEqual(match.matched_field, "external_ref")

    @pytest.mark.back_end_tests
    def test_resolve_handling_unit_by_sscc(self):
        handling_unit = StandardHandlingUnitFactory(workspace=self.workspace, sscc="123456789012345675")
        match = scan_resolve.resolve("(00)123456789012345675", workspace=self.workspace)
        self.assertEqual(match.kind, "handling_unit")
        self.assertEqual(match.id, handling_unit.pk)

    @pytest.mark.back_end_tests
    def test_resolve_serial_unit_by_sgtin(self):
        unit = StandardSerialUnitFactory(workspace=self.workspace, global_uid="000042")
        match = scan_resolve.resolve("(01)04012345123456(21)000042", workspace=self.workspace)
        self.assertEqual(match.kind, "serial_unit")
        self.assertEqual(match.id, unit.pk)

    @pytest.mark.back_end_tests
    def test_resolve_serial_unit_by_giai(self):
        unit = StandardSerialUnitFactory(workspace=self.workspace, global_uid="GIAI-VALUE-1", serial_number="SN-GIAI")
        match = scan_resolve.resolve("(8003)GIAI-VALUE-1", workspace=self.workspace)
        self.assertEqual(match.kind, "serial_unit")
        self.assertEqual(match.id, unit.pk)

    @pytest.mark.back_end_tests
    def test_resolve_product_variant_by_gtin_stays_in_the_workspace(self):
        gtin = {"gtin": "99999999999999"}
        StandardProductVariantFactory(workspace=self.other_workspace, sku="OTHER-VARIANT", **gtin)
        with self.assertRaises(scan_resolve.ScanNotFound):
            scan_resolve.resolve("(01)99999999999999", workspace=self.workspace)

        own = StandardProductVariantFactory(workspace=self.workspace, sku="OWN-VARIANT", **gtin)
        match = scan_resolve.resolve("(01)99999999999999", workspace=self.workspace)
        self.assertEqual(match.kind, "product_variant")
        self.assertEqual(match.id, own.pk)

    @pytest.mark.back_end_tests
    def test_gs1_beats_free_text(self):
        """A code that both parses as a GS1 GLN and would also free-text
        match a SerialUnit.global_uid resolves via the GS1 path."""
        location = StandardLocationFactory(workspace=self.workspace, external_ref="9999999999999")
        gs1_code = "(414)9999999999999"
        StandardSerialUnitFactory(workspace=self.workspace, global_uid=gs1_code)
        match = scan_resolve.resolve(gs1_code, workspace=self.workspace)
        self.assertEqual(match.kind, "location")
        self.assertEqual(match.id, location.pk)

    @pytest.mark.back_end_tests
    def test_free_text_sku_match(self):
        variant = StandardProductVariantFactory(workspace=self.workspace, sku="FREETEXT-SKU-1")
        match = scan_resolve.resolve("FREETEXT-SKU-1", workspace=self.workspace)
        self.assertEqual(match.kind, "product_variant")
        self.assertEqual(match.id, variant.pk)
        self.assertEqual(match.matched_field, "sku")

    @pytest.mark.back_end_tests
    def test_free_text_multi_hit_raises_409_equivalent(self):
        code = "AMBIGUOUS-CODE"
        StandardLocationFactory(workspace=self.workspace, external_ref=code)
        StandardSerialUnitFactory(workspace=self.workspace, global_uid=code)
        with self.assertRaises(scan_resolve.ScanMultipleMatches) as ctx:
            scan_resolve.resolve(code, workspace=self.workspace)
        self.assertEqual(len(ctx.exception.candidates), 2)

    @pytest.mark.back_end_tests
    def test_no_match_raises_not_found(self):
        with self.assertRaises(scan_resolve.ScanNotFound):
            scan_resolve.resolve("NO-SUCH-CODE", workspace=self.workspace)

    @pytest.mark.back_end_tests
    def test_cross_workspace_isolation_for_free_text(self):
        StandardLocationFactory(workspace=self.other_workspace, external_ref="ISOLATED-CODE")
        with self.assertRaises(scan_resolve.ScanNotFound):
            scan_resolve.resolve("ISOLATED-CODE", workspace=self.workspace)

    @pytest.mark.back_end_tests
    def test_cross_workspace_isolation_for_sscc(self):
        other_location = StandardLocationFactory(workspace=self.other_workspace, code="OTHER-LOC")
        StandardHandlingUnitFactory(
            workspace=self.other_workspace, sscc="123456789012345675", location=other_location,
        )
        with self.assertRaises(scan_resolve.ScanNotFound):
            scan_resolve.resolve("(00)123456789012345675", workspace=self.workspace)

    @pytest.mark.back_end_tests
    def test_free_text_gtin_in_a_shorter_spelling(self):
        variant = StandardProductVariantFactory(workspace=self.workspace, sku="GTIN-13", gtin="04006381333931")

        match = scan_resolve.resolve("4006381333931", workspace=self.workspace)

        self.assertEqual((match.kind, match.id, match.matched_field), ("product_variant", variant.pk, "gtin"))

    @pytest.mark.back_end_tests
    def test_a_variant_hit_by_sku_and_gtin_counts_once(self):
        variant = StandardProductVariantFactory(
            workspace=self.workspace, sku="4006381333931", gtin="04006381333931")

        match = scan_resolve.resolve("4006381333931", workspace=self.workspace)

        self.assertEqual((match.id, match.matched_field), (variant.pk, "sku"))

    @pytest.mark.back_end_tests
    def test_hits_of_different_steps_are_all_candidates(self):
        location = StandardLocationFactory(workspace=self.workspace, external_ref="4006381333931")
        by_sku = StandardProductVariantFactory(workspace=self.workspace, sku="4006381333931")
        by_gtin = StandardProductVariantFactory(workspace=self.workspace, sku="OTHER", gtin="04006381333931")

        with self.assertRaises(scan_resolve.ScanMultipleMatches) as ambiguous:
            scan_resolve.resolve("4006381333931", workspace=self.workspace)

        self.assertEqual(
            {(found["kind"], found["id"]) for found in ambiguous.exception.candidates},
            {("location", location.pk), ("product_variant", by_sku.pk), ("product_variant", by_gtin.pk)})
