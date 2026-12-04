import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from _test_support import app_module

app = app_module.app
from source.detection_types import Detection
from source.violation_engine import SignalStateSmoother, StopLineConfig, ViolationEngine, crossed_stop_line


class PipelineComponentTests(unittest.TestCase):
    def login_admin(self, client):
        app_module.create_admin_account("test_admin_pipeline", "Strong-pipeline-password!")
        response = client.post(
            "/api/login",
            data={"employeeCode": "test_admin_pipeline", "password": "Strong-pipeline-password!"},
        )
        self.assertIn(response.status_code, {200, 302})
        return client

    def test_directional_crossing_requires_hysteresis(self):
        self.assertFalse(
            crossed_stop_line((100, 100), (100, 105), stop_y=110, x1=0, x2=200, hysteresis_px=8)
        )
        self.assertTrue(
            crossed_stop_line((100, 90), (100, 125), stop_y=110, x1=0, x2=200, hysteresis_px=8)
        )

    def test_slanted_stop_line_uses_both_endpoints(self):
        self.assertTrue(
            crossed_stop_line(
                (180, 150),
                (180, 210),
                stop_y=200,
                x1=100,
                x2=300,
                y1=140,
                y2=220,
                hysteresis_px=8,
            )
        )

    def test_violation_engine_rejects_missing_track_id(self):
        engine = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=200))
        detection = Detection(0, "car", 0.9, (40, 80, 80, 100), track_id=None)
        self.assertFalse(engine.evaluate(detection, signal_state="red", frame_shape=(200, 300, 3)))

    def test_violation_engine_requires_an_admin_configured_stop_line(self):
        engine = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=200, enabled=False))
        detection = Detection(1, "car", 0.9, (40, 120, 80, 160), track_id=7)
        self.assertFalse(engine.evaluate(detection, signal_state="red", frame_shape=(200, 300, 3)))

    def test_signal_smoother_does_not_turn_unknown_into_red(self):
        smoother = SignalStateSmoother(window_size=3, minimum_votes=2)
        self.assertEqual(smoother.update("unknown"), "unknown")
        self.assertEqual(smoother.update("red"), "unknown")
        self.assertEqual(smoother.update("red"), "red")
        self.assertEqual(smoother.update("unknown"), "unknown")

    def test_business_write_requires_staff_session(self):
        client = app.test_client()
        response = client.post("/api/violations", json={"plate": "51A-175.56"})
        self.assertEqual(response.status_code, 403)

    def test_camera_zone_endpoint_is_admin_only(self):
        client = app.test_client()
        response = client.get("/api/camera-zones/CAM-01")
        self.assertEqual(response.status_code, 403)

    def test_ocr_garbage_is_not_a_valid_plate(self):
        for garbage in ("ON", "75 4", "2S", "CO", "TCC 15233"):
            self.assertFalse(app_module._is_valid_plate_format(app_module._normalize_ocr_text(garbage)))

        with patch.object(
            app_module,
            "ocr_plate_details",
            return_value={
                "raw_ocr": "ON",
                "normalized_ocr": "UNKNOWN",
                "ocr_confidence": 0.91,
                "validation_status": "unverified",
            },
        ):
            self.assertEqual(app_module.ocr_plate_crop(None), "UNKNOWN")

    def test_plate_is_associated_only_when_geometry_supports_vehicle(self):
        vehicle = Detection(0, "car", 0.91, (100, 100, 300, 300), track_id=4)
        inside_plate = Detection(0, "license_plate", 0.88, (180, 245, 235, 265))
        outside_plate = Detection(0, "license_plate", 0.88, (400, 30, 450, 50))
        self.assertIs(app_module.associate_plate_to_vehicle(inside_plate, [vehicle]), vehicle)
        self.assertIsNone(app_module.associate_plate_to_vehicle(outside_plate, [vehicle]))

    def test_admin_upload_accepts_decodable_video_in_analysis(self):
        candidates = [app_module.BASE_DIR / "datasets" / "test_videos" / "test_traffic.mp4"] + list(
            (app_module.BASE_DIR / "uploads").glob("*.mp4")
        )
        source = next((candidate for candidate in candidates if candidate.exists() and app_module.inspect_video_file(candidate)["readable"]), None)
        if source is None:
            self.skipTest("Không có video kiểm thử giải mã được trong workspace.")
        with tempfile.TemporaryDirectory() as directory, patch.object(app_module, "UPLOAD_DIR", Path(directory)), patch.object(
            app_module, "process_uploaded_file", return_value=None
        ):
            client = self.login_admin(app.test_client())
            with source.open("rb") as handle:
                response = client.post(
                    "/api/upload",
                    data={"source_file": (handle, "sample.mp4"), "mode": "analysis"},
                    content_type="multipart/form-data",
                )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["mode"], "analysis")

    def test_public_monitoring_is_rejected_server_side(self):
        client = app.test_client()
        response = client.post(
            "/api/upload",
            data={"source_file": (io.BytesIO(b"not-an-image"), "sample.jpg"), "mode": "monitoring"},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 403)

    def test_fake_media_is_rejected_before_job_queue(self):
        client = self.login_admin(app.test_client())
        response = client.post(
            "/api/upload",
            data={"source_file": (io.BytesIO(b"not-a-real-video"), "sample.mp4"), "mode": "analysis"},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("giải mã", response.get_json()["error"])

    def test_public_ui_exposes_analysis_upload_and_hides_admin_controls(self):
        client = app.test_client()
        html = client.get("/").get_data(as_text=True)
        self.assertIn('data-page="analysis"', html)
        self.assertIn('id="mediaFile"', html)
        self.assertIn('<input type="hidden" name="mode" value="analysis">', html)
        self.assertNotIn('id="processingMode"', html)
        self.assertNotIn('id="roiCanvas"', html)
        self.assertNotIn('id="saveZoneButton"', html)
        self.assertNotIn('geometryConfirmPanel', html)
        self.assertNotIn('uploadGeometryCanvas', html)

    def test_public_analysis_upload_accepts_decodable_image_without_admin_login(self):
        import cv2

        ok, encoded = cv2.imencode(".png", np.zeros((24, 32, 3), dtype=np.uint8))
        self.assertTrue(ok)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(app_module, "UPLOAD_DIR", Path(directory)), \
             patch.object(app_module, "process_uploaded_file", return_value=None) as worker, \
             patch.dict(app_module.JOB_STATUS, {}, clear=True):
            client = app.test_client()
            response = client.post(
                "/api/upload",
                data={"source_file": (io.BytesIO(encoded.tobytes()), "public.png"), "mode": "analysis"},
                content_type="multipart/form-data",
            )
            self.assertEqual(response.status_code, 200)
            payload = response.get_json()
            self.assertEqual(payload["mode"], "analysis")
            self.assertIn("job_id", payload)
            job = app_module.JOB_STATUS.get(payload["job_id"])
            self.assertIsNotNone(job)
            self.assertEqual(job["owner_scope"], "public")

    def test_direct_business_write_does_not_store_unverified_ocr_as_plate(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory, patch.object(app_module, "DB_PATH", Path(directory) / "evidence.db"), patch.object(app_module, "OUTPUT_DIR", Path(directory) / "outputs"):
            output_dir = Path(directory) / "outputs"
            app_module.initialize_evidence_db()
            evidence = "evidence/unknown_plate.jpg"
            vehicle = "evidence/unknown_plate_vehicle.jpg"
            app_module.write_evidence_image(output_dir / evidence, np.zeros((24, 48, 3), dtype=np.uint8))
            app_module.write_evidence_image(output_dir / vehicle, np.ones((24, 48, 3), dtype=np.uint8))
            result = app_module.record_violation({"plate": "ON", "status": "pending", "evidence_path": evidence, "vehicle_crop_path": vehicle})
            self.assertEqual(result["plate"], "UNKNOWN")

    def test_video_recognition_aggregates_one_row_per_track(self):
        from pathlib import Path
        import tempfile

        first = {
            "track_id": 7,
            "vehicle_type": "car",
            "recognition_status": "unverified",
            "validation_status": "unverified",
            "plate": "UNKNOWN",
            "normalized_ocr": "UNKNOWN",
            "raw_ocr": "ON",
            "agreement_count": 1,
            "ocr_confidence": 0.2,
            "plate_detection_confidence": 0.7,
            "detection_status": "plate_detected_associated",
            "_plate_crop": np.zeros((8, 16, 3), dtype=np.uint8),
        }
        second = {
            **first,
            "recognition_status": "recognized_unverified",
            "validation_status": "format_valid",
            "plate": "30H-892.34",
            "normalized_ocr": "30H-892.34",
            "raw_ocr": "30H 89234",
            "agreement_count": 3,
            "ocr_confidence": 0.9,
        }
        with tempfile.TemporaryDirectory(dir=app_module.OUTPUT_DIR) as directory:
            aggregate = {}
            app_module._merge_video_recognition_row(aggregate, first, 0, 0.0, Path(directory))
            app_module._merge_video_recognition_row(aggregate, second, 8, 0.5, Path(directory))
            self.assertEqual(list(aggregate), [7])
            self.assertEqual(aggregate[7]["frame_count"], 2)
            self.assertEqual(aggregate[7]["plate"], "30H-892.34")
            self.assertEqual(len(aggregate[7]["raw_ocr_samples"]), 2)


if __name__ == "__main__":
    unittest.main()
