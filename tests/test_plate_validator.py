"""Independent unit tests for Context-Aware Vietnamese License Plate Validator (Task 07C).

Sources all 62 specification cases directly from:
  reports/task07b_validator_policy/validator_test_matrix.csv

Distinguishes VERIFIED_IMAGE_GT cases from SYNTHETIC_NOT_GROUND_TRUTH cases,
verifies raw_text immutability across every test, and validates backward-compatible
wrapper contracts in app.py.
"""

from __future__ import annotations

import csv
import unittest
from pathlib import Path

import app as runtime
from source import plate_validator as pv

WORKSPACE = Path(__file__).resolve().parent.parent
TEST_MATRIX_CSV = WORKSPACE / "reports" / "task07b_validator_policy" / "validator_test_matrix.csv"
PROVINCE_REF_CSV = WORKSPACE / "reports" / "task07b_validator_policy" / "province_code_reference.csv"


def _load_matrix_rows() -> list[dict[str, str]]:
    with TEST_MATRIX_CSV.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class VietnamesePlateValidatorSpecTests(unittest.TestCase):
    """Drives all 62 test cases from Task 07B.1 specification CSV plus structural invariants."""

    def test_01_matrix_has_exact_62_specification_cases_and_separates_gt_vs_synthetic(self):
        rows = _load_matrix_rows()
        self.assertEqual(len(rows), 62)
        verified_gt = [r for r in rows if r["ground_truth_availability"].startswith("VERIFIED_IMAGE_GT")]
        synthetic = [r for r in rows if r["ground_truth_availability"] == "SYNTHETIC_NOT_GROUND_TRUTH"]
        self.assertEqual(len(verified_gt), 10)  # 10 distinct physical plates covering all 13 VERIFIED crops
        self.assertGreaterEqual(len(synthetic), 45)
        # Ensure synthetic tests are NEVER mislabeled as VERIFIED_IMAGE_GT
        for row in synthetic:
            self.assertNotIn("VERIFIED_IMAGE_GT", row["ground_truth_availability"])

    def test_02_all_62_specification_matrix_cases_pass_exact_contract(self):
        rows = _load_matrix_rows()
        for row in rows:
            tid = row["test_id"]
            raw_in = row["raw_input"]
            with self.subTest(test_id=tid, raw_input=raw_in):
                res = pv.validate_vietnamese_plate(
                    raw_in,
                    vehicle_type=row["vehicle_type_hint"],
                    plate_color=row["plate_color_hint"],
                    registration_period=row["registration_period_hint"],
                    source_image_quality=row["source_image_quality_hint"],
                    channel="ocr",
                )
                # Invariant 1: raw_text MUST be preserved verbatim
                self.assertEqual(res.raw_text, row["expected_raw_text_preserved"])
                self.assertEqual(res.raw_text, raw_in)
                # Classification, normalized_candidate, reason_code exact match
                self.assertEqual(res.classification, row["expected_classification"])
                self.assertEqual(res.normalized_candidate, row["expected_normalized_candidate"])
                self.assertEqual(res.reason_code, row["expected_reason_code"])
                # Never auto-promote AI output to HUMAN_VERIFIED
                self.assertEqual(res.ground_truth_status, "AI_UNVERIFIED_CANDIDATE")

    def test_03_province_code_table_preserves_all_81_valid_2025_codes_and_rejects_19_invalid(self):
        self.assertEqual(len(pv.PROVINCE_CODES_2025), 81)
        # Multi-code merged provinces must preserve all pre-merger codes
        self.assertIn("20", pv.PROVINCE_CODES_2025)
        self.assertIn("97", pv.PROVINCE_CODES_2025)
        self.assertEqual(pv.PROVINCE_CODES_2025["20"], "Thái Nguyên")
        self.assertEqual(pv.PROVINCE_CODES_2025["97"], "Thái Nguyên")
        for hcm_code in ("41", "50", "51", "52", "53", "54", "55", "56", "57", "58", "59", "61", "72"):
            self.assertEqual(pv.PROVINCE_CODES_2025[hcm_code], "Thành phố Hồ Chí Minh")
        self.assertEqual(pv.PROVINCE_CODES_2025["80"], "Cục Cảnh sát giao thông")
        self.assertEqual(pv.PROVINCE_CODES_2025["77"], "Gia Lai")
        # Reject 00..10 and reserved codes
        for invalid in ("00", "01", "10", "13", "42", "44", "45", "46", "87", "91", "96"):
            self.assertNotIn(invalid, pv.PROVINCE_CODES_2025)
            res = pv.validate_vietnamese_plate(f"{invalid}A-123.45", vehicle_type="car")
            self.assertEqual(res.classification, pv.CLASSIFICATION_INVALID)
            self.assertEqual(res.reason_code, "invalid_province_code")
            self.assertFalse(res.is_province_code_valid)

    def test_04_cd_dual_rule_strictly_separated_and_never_conflated(self):
        r_curr = pv.validate_vietnamese_plate("29CD-045.67", vehicle_type="specialized_vehicle", registration_period="post_2025_01_01")
        r_trans = pv.validate_vietnamese_plate("29CD-045.67", vehicle_type="truck", registration_period="pre_2025_01_01")
        r_missing = pv.validate_vietnamese_plate("29CD-045.67")
        r_moto = pv.validate_vietnamese_plate("29CD-045.67", vehicle_type="motorcycle")

        self.assertEqual(r_curr.classification, pv.CLASSIFICATION_SPECIAL_SERIES)
        self.assertEqual(r_trans.classification, pv.CLASSIFICATION_LEGACY_TRANSITIONAL)
        self.assertEqual(r_missing.classification, pv.CLASSIFICATION_UNVERIFIED)
        self.assertEqual(r_missing.normalized_candidate, "UNKNOWN")
        self.assertEqual(r_moto.classification, pv.CLASSIFICATION_UNVERIFIED)
        self.assertFalse(r_moto.is_ocr_auto_accepted)

    def test_05_legacy_4digit_59X1_1234_never_corrupted_to_59X_112_34(self):
        for sample in ("59X1-1234", "59-X1 1234", "59X1 1234"):
            res_no_reg = pv.validate_vietnamese_plate(sample, vehicle_type="motorcycle")
            self.assertEqual(res_no_reg.classification, pv.CLASSIFICATION_LEGACY_CANDIDATE)
            self.assertEqual(res_no_reg.normalized_candidate, "59X1-1234")
            self.assertNotEqual(res_no_reg.normalized_candidate, "59X-112.34")
            self.assertFalse(res_no_reg.is_ocr_auto_accepted)
            self.assertTrue(res_no_reg.is_lookup_allowed)
            self.assertEqual(res_no_reg.raw_text, sample)

            res_with_reg = pv.validate_vietnamese_plate(
                sample, vehicle_type="motorcycle", registration_period="pre_2025_01_01"
            )
            self.assertEqual(res_with_reg.classification, pv.CLASSIFICATION_LEGACY_TRANSITIONAL)
            self.assertEqual(res_with_reg.normalized_candidate, "59X1-1234")

        # Backward-compatible wrappers in app.py must NEVER corrupt 59X1-1234
        self.assertEqual(runtime.normalize_plate("59X1-1234"), "59X1-1234")
        self.assertEqual(runtime._normalize_ocr_text("59X1-1234"), "59X1-1234")
        self.assertFalse(runtime._is_valid_plate_format("59X1-1234"))

    def test_06_no_character_substitution_O0_I1_S5_B8(self):
        for bad_raw in ("29O-123.45", "29I-123.45", "59S2-114.4S", "60-89 787.36", "20A-155.4B", "20A-155.4O"):
            res = pv.validate_vietnamese_plate(bad_raw)
            self.assertEqual(res.classification, pv.CLASSIFICATION_INVALID)
            self.assertEqual(res.normalized_candidate, "UNKNOWN")
            self.assertEqual(res.raw_text, bad_raw)

    def test_07_incomplete_special_series_rejected(self):
        for incomplete in ("29MD1", "51LD", "51RM", "29CD", "30HC", "29KT"):
            res = pv.validate_vietnamese_plate(incomplete)
            self.assertEqual(res.classification, pv.CLASSIFICATION_INVALID)
            self.assertEqual(res.reason_code, "incomplete_serial_number")
            self.assertEqual(res.normalized_candidate, "UNKNOWN")
            self.assertEqual(runtime.normalize_plate(incomplete), "UNKNOWN")
            self.assertFalse(runtime._is_valid_plate_format(incomplete))

    def test_08_backward_compatible_app_wrappers_and_s036_support(self):
        # S036 verified 2-letter motorbike plate now accepted cleanly
        self.assertEqual(runtime.normalize_plate("20-AK 025.57"), "20AK-025.57")
        self.assertEqual(runtime._normalize_ocr_text("20-AK 025.57"), "20AK-025.57")
        self.assertTrue(runtime._is_valid_plate_format("20-AK 025.57"))
        self.assertTrue(runtime._is_valid_plate_format("20AK-025.57"))

        # Existing verified plates stay valid
        for p in ("20A-155.46", "51A-175.56", "59K2-894.26", "59X3-080.50", "77E1-264.54", "20B1-267.35"):
            self.assertTrue(runtime._is_valid_plate_format(p))
            self.assertEqual(runtime.normalize_plate(p), p)

        # Invalid province codes blocked in wrappers too
        self.assertEqual(runtime.normalize_plate("00A-123.45"), "UNKNOWN")
        self.assertEqual(runtime.normalize_plate("10A-123.45"), "UNKNOWN")
        self.assertFalse(runtime._is_valid_plate_format("00A-123.45"))
        self.assertFalse(runtime._is_valid_plate_format("10A-123.45"))

        # Garbage 8 letters never misformatted as ABC-DEF.GH
        self.assertEqual(runtime._normalize_ocr_text("ABCDEFGH"), "ABCDEFGH")
        self.assertFalse(runtime._is_valid_plate_format("ABCDEFGH"))

        # Missing vehicle_type warning preserved on current standard plate
        res_no_vt = pv.validate_vietnamese_plate("20A-155.46")
        self.assertEqual(res_no_vt.classification, pv.CLASSIFICATION_CURRENT_STANDARD)
        self.assertIsNone(res_no_vt.is_series_valid_for_vehicle)
        self.assertIn("missing_vehicle_type", res_no_vt.context_warnings)


if __name__ == "__main__":
    unittest.main()
