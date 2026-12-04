from __future__ import annotations

import errno
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

import app as traffic_app


class TestTask33CAdminUploadAndOcr(unittest.TestCase):
    def test_runtime_tmp_dir_is_ascii_and_configured(self) -> None:
        tmp_dir = Path(traffic_app.RUNTIME_TMP_DIR)
        self.assertTrue(tmp_dir.exists(), f"RUNTIME_TMP_DIR must exist: {tmp_dir}")
        self.assertTrue(str(tmp_dir).isascii(), f"RUNTIME_TMP_DIR must be ASCII for Tesseract on Windows: {tmp_dir}")
        self.assertEqual(Path(tempfile.gettempdir()).resolve(), tmp_dir.resolve())
        self.assertEqual(Path(os.environ["TMP"]).resolve(), tmp_dir.resolve())
        self.assertEqual(Path(os.environ["TEMP"]).resolve(), tmp_dir.resolve())

    def test_admin_upload_image_monitoring_mode_no_500(self) -> None:
        img = np.full((320, 480, 3), 210, dtype=np.uint8)
        ok, buf = cv2.imencode(".jpg", img)
        self.assertTrue(ok)
        with traffic_app.app.test_client() as client:
            with patch.object(traffic_app, "admin_is_authenticated", return_value=True), \
                 patch.object(traffic_app.threading, "Thread") as mock_thread:
                resp = client.post(
                    "/api/upload",
                    data={
                        "mode": "monitoring",
                        "camera_id": "CAM-01",
                        "conf_a": "0.35",
                        "conf_b": "0.25",
                        "imgsz_a": "640",
                        "imgsz_b": "640",
                        "source_file": (io.BytesIO(buf.tobytes()), "test_admin_upload.jpg"),
                    },
                    content_type="multipart/form-data",
                )
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        payload = resp.get_json()
        self.assertIn("job_id", payload)
        self.assertTrue(mock_thread.called)
        # Clean up created upload file and job entry
        job_id = payload["job_id"]
        with traffic_app.JOB_STATUS_LOCK:
            job = traffic_app.JOB_STATUS.pop(job_id, None)
        if job and job.get("source_path"):
            traffic_app.safe_delete_file(Path(job["source_path"]))

    def test_enospc_error_handler_returns_507(self) -> None:
        with traffic_app.app.test_request_context("/api/upload", method="POST"):
            err = OSError(errno.ENOSPC, "No space left on device")
            resp, status = traffic_app.handle_internal_server_error(err)
            self.assertEqual(status, 507)
            data = resp.get_json()
            self.assertEqual(data["code"], 507)
            self.assertIn("ENOSPC", data["error"])

    def test_ocr_on_ascii_tmp_does_not_hit_ocr_exception(self) -> None:
        # Synthetic small noisy plate crop must fail-closed to UNKNOWN without ocr_exception
        crop = np.full((30, 60, 3), 235, dtype=np.uint8)
        cv2.putText(crop, "61K", (8, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (20, 20, 20), 1)
        det = traffic_app.ocr_plate_details(crop, vehicle_type="car")
        self.assertNotEqual(det.get("ocr_reason"), "ocr_exception", f"OCR hit exception: {det}")
        self.assertNotEqual(det.get("raw_ocr"), "OCR_UNAVAILABLE", f"Tesseract unavailable: {det}")

    def test_violation_table_template_renders_plate_crop_and_unknown_note(self) -> None:
        html = (traffic_app.BASE_DIR / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn("ev.plate_crop_path", html)
        self.assertIn("Biển nhỏ/mờ (chưa đủ rõ cho OCR)", html)


if __name__ == "__main__":
    unittest.main()
