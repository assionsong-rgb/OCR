import copy
import json
import unittest
from pathlib import Path

from review_engine import normalize, review


FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "synthetic_candidates.json"


class ReviewEngineTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def item(self, report, field):
        return next(item for item in report["fields"] if item["field"] == field)

    def test_conflicting_sources_preserved_without_confirmation(self):
        report = review(self.data)
        item = self.item(report, "board_thickness")
        self.assertIn("conflict", item["findings"])
        self.assertEqual(len(item["candidates"]), 2)
        self.assertIsNone(item["confirmed_value"])
        self.assertNotIn("suggested_value", item)
        self.assertEqual(report["factory_rule_status"], "not_evaluated")

    def test_missing_required_field(self):
        self.assertEqual(self.item(review(self.data), "layer_count")["findings"], ["missing"])

    def test_low_confidence_needs_review(self):
        item = self.item(review(self.data), "impedance")
        self.assertIn("needs_manual_verification", item["findings"])
        self.assertNotIn("suggested_value", item)

    def test_exact_unit_conversion_avoids_false_conflict(self):
        self.data["candidates"][1].update(raw_value="1600", unit="um")
        item = self.item(review(self.data), "board_thickness")
        self.assertEqual(item["findings"], ["consistent"])
        self.assertEqual(item["suggested_value"], {"value": "1.6", "unit": "mm"})

    def test_no_implicit_rounding_or_tolerance(self):
        self.data["candidates"][1].update(raw_value="63", unit="mil")
        self.assertIn("conflict", self.item(review(self.data), "board_thickness")["findings"])

    def test_different_scopes_are_not_compared(self):
        second = copy.deepcopy(self.data["candidates"][2])
        second.update(candidate_id="bottom", scope="outer_bottom_finished", raw_value="70")
        self.data["candidates"].append(second)
        copper = [f for f in review(self.data)["fields"] if f["field"] == "copper_thickness"]
        self.assertEqual(len(copper), 2)
        self.assertTrue(all(f["findings"] == ["consistent"] for f in copper))

    def test_oz_and_um_are_not_assumed_equivalent(self):
        second = copy.deepcopy(self.data["candidates"][2])
        second.update(candidate_id="oz", raw_value="1", unit="oz/ft²")
        self.data["candidates"].append(second)
        item = self.item(review(self.data), "copper_thickness")
        self.assertIn("unit_alignment_required", item["findings"])
        self.assertNotIn("suggested_value", item)

    def test_ambiguous_ocr_digits_are_not_silently_corrected(self):
        self.data["candidates"][0]["raw_value"] = "1.O"
        item = self.item(review(self.data), "board_thickness")
        self.assertIn("needs_manual_verification", item["findings"])
        self.assertNotIn("normalized", item["candidates"][0])

    def test_missing_source_location_blocks_confirmation(self):
        self.data["candidates"][2].pop("source")
        item = self.item(review(self.data), "copper_thickness")
        self.assertIn("needs_manual_verification", item["findings"])

    def test_duplicate_candidate_ids_are_rejected(self):
        self.data["candidates"].append(copy.deepcopy(self.data["candidates"][0]))
        with self.assertRaises(ValueError):
            review(self.data)

    def test_original_input_is_not_modified(self):
        original = copy.deepcopy(self.data)
        review(self.data)
        self.assertEqual(self.data, original)

    def test_input_cannot_inject_normalized_values(self):
        self.data["candidates"][0].update(raw_value="unclear", normalized={"value": "1.2", "unit": "mm"})
        item = self.item(review(self.data), "board_thickness")
        self.assertNotIn("normalized", item["candidates"][0])

    def test_zero_fractional_layer_and_ambiguous_locale_are_rejected(self):
        for value in ["0", "4.5", "1,6"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize("layer_count", value, "层")

    def test_clean_report_still_requires_engineering_confirmation(self):
        self.data["candidates"][1]["raw_value"] = "1.6"
        self.data["candidates"][3]["confidence"] = 0.99
        self.data["requirements"] = [r for r in self.data["requirements"] if r["field"] != "layer_count"]
        report = review(self.data)
        self.assertEqual(report["status"], "ready_for_confirmation")
        self.assertTrue(all(f["confirmation_status"] == "unconfirmed" for f in report["fields"]))

    def test_empty_input_is_not_a_pass(self):
        self.data.update(requirements=[], candidates=[])
        self.assertEqual(review(self.data)["status"], "needs_review")


if __name__ == "__main__":
    unittest.main()
