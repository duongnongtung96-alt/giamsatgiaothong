from __future__ import annotations

import time
import unittest

import app as traffic_app


class TestTask32CRecovery(unittest.TestCase):
    def setUp(self) -> None:
        with traffic_app.JOB_STATUS_LOCK:
            self._saved_jobs = dict(traffic_app.JOB_STATUS)
            traffic_app.JOB_STATUS.clear()

    def tearDown(self) -> None:
        with traffic_app.JOB_STATUS_LOCK:
            traffic_app.JOB_STATUS.clear()
            traffic_app.JOB_STATUS.update(self._saved_jobs)

    def test_idle_needs_confirmation_jobs_do_not_exhaust_cpu_capacity(self) -> None:
        with traffic_app.JOB_STATUS_LOCK:
            traffic_app.JOB_STATUS["idle-1"] = {"status": "needs_confirmation", "_updated_monotonic": time.monotonic()}
            traffic_app.JOB_STATUS["idle-2"] = {"status": "ready_to_confirm", "_updated_monotonic": time.monotonic()}
            traffic_app.JOB_STATUS["done-1"] = {"status": "done", "_updated_monotonic": time.monotonic()}
        # Zero active CPU workers -> active_job_count() must be 0
        self.assertEqual(traffic_app.active_job_count(), 0)

    def test_stale_processing_job_is_auto_released(self) -> None:
        stale_ts = time.monotonic() - (traffic_app.STALE_JOB_TIMEOUT_SECONDS + 30)
        with traffic_app.JOB_STATUS_LOCK:
            traffic_app.JOB_STATUS["hung-1"] = {"status": "processing", "_updated_monotonic": stale_ts}
        # Stale job must be auto-pruned to 'error' so CPU capacity is never permanently stuck
        self.assertEqual(traffic_app.active_job_count(), 0)
        with traffic_app.JOB_STATUS_LOCK:
            self.assertEqual(traffic_app.JOB_STATUS["hung-1"]["status"], "error")

    def test_index_html_renders_image_assessment_and_ocr_panel(self) -> None:
        html = (traffic_app.BASE_DIR / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn("function renderImageAnalysisResults(stats)", html)
        self.assertIn("imageAssessmentPanel", html)
        self.assertIn("POSSIBLE_RED_LIGHT_VIOLATION", html)
        self.assertIn("NEEDS_GEOMETRY_REVIEW", html)

    def test_intersection_static_image_gates_off_yolo_c_ocr_for_unconfirmed_vehicles(self) -> None:
        from pathlib import Path

        matches = sorted((Path(traffic_app.BASE_DIR) / "uploads").glob("*94a446f7e031dcb1c8336c4dc3c19c40.jpg"))
        if not matches:
            self.skipTest("Diagnostic image not present")
        src = matches[0]
        out_p = Path(traffic_app.BASE_DIR, "reports", "task32c_integrated_acceptance", "_unit_61k_gated.png")
        out_p.parent.mkdir(parents=True, exist_ok=True)
        res = traffic_app.process_image(src, out_p, 0.35, 0.25, 640, 640, show_debug_overlay=False)
        self.assertEqual(res.get("ocr_gating_status"), "GATED_OFF_REQUIRES_VIOLATION_CONFIRMED")
        self.assertEqual(res.get("image_assessment_status"), "NEEDS_GEOMETRY_REVIEW")
        self.assertFalse(res.get("temporal_evidence"))
        # No YOLO-C/OCR plate detection should have run on unconfirmed intersection vehicles
        for row in res.get("ocr_results") or []:
            self.assertIsNone(row.get("plate_detection_confidence"))


if __name__ == "__main__":
    unittest.main()
