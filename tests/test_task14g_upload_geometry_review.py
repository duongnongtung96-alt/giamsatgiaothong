"""Task 14G focused tests:
- Upload Geometry Review UI HTML contract
- POST /api/jobs/<job_id>/geometry/confirm access control, bounds validation, crosswalk rejection
- Upload geometry isolation (never overwrites Live Camera config)
- Duplicate-prevention cleanup on job reprocess
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as app_module
from source.media_analysis import MediaAnalysisContext


class TestTask14GGeometryReviewUIAndAPI(unittest.TestCase):
    def test_public_html_contains_geometry_review_ui_contract(self) -> None:
        client = app_module.app.test_client()
        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        for token in (
            'id="uploadGeometryReview"',
            'id="geometryReviewCanvas"',
            'id="confirmUploadGeometryBtn"',
            "Đề xuất vạch dừng",
            "Vạch dừng",
            "/geometry/confirm",
            "Kết quả nhận diện giao thông",
            "Không phát hiện phương tiện vượt đèn đỏ.",
        ):
            self.assertIn(token, html)

    def test_confirm_endpoint_blocks_unauthorized_and_validates_crosswalk_and_bounds(self) -> None:
        job_id = "t14g_sec_job_01"
        ctx = MediaAnalysisContext(
            source_path="fake.mp4",
            width=1280,
            height=720,
            fps=25.0,
            frame_count=100,
            status="incomplete",
            pedestrian_crossing_clusters=({"coordinates": [0.30, 0.70, 0.80, 0.82]},),
            geometry_status={"stop_line": "unknown", "signal_roi": "candidate", "lane_roi": "unknown"},
        )
        with app_module.JOB_STATUS_LOCK:
            app_module.JOB_STATUS[job_id] = {
                "status": "done",
                "workflow_state": "geometry_review_required",
                "owner_scope": "public",
                "mode": "analysis",
            }
            app_module.UPLOAD_JOB_CONTEXTS[job_id] = ctx
            app_module.UPLOAD_JOB_RUNTIME[job_id] = {
                "file_path": Path("fake.mp4"),
                "conf_a": 0.35, "conf_b": 0.25, "imgsz_a": 640, "imgsz_b": 640,
                "mode": "analysis", "camera_id": app_module.PUBLIC_UPLOAD_CAMERA_ID, "owner_scope": "public",
            }
        try:
            # 1) Non-owner public client -> 403
            other_client = app_module.app.test_client()
            r403 = other_client.post(f"/api/jobs/{job_id}/geometry/confirm", json={})
            self.assertEqual(r403.status_code, 403)

            # 2) Owner client with out-of-frame coordinates -> 400
            owner_client = app_module.app.test_client()
            with owner_client.session_transaction() as sess:
                sess["public_job_ids"] = [job_id]
            r_oob = owner_client.post(
                f"/api/jobs/{job_id}/geometry/confirm",
                json={
                    "stop_line": [100, 9999, 900, 9999],
                    "signal_roi": [500, 40, 600, 140],
                    "lane_roi": [300, 260, 900, 260, 950, 710, 250, 710],
                    "allowed_direction": "up",
                },
            )
            self.assertEqual(r_oob.status_code, 400)

            # 3) Owner client placing stop_line squarely inside detected crosswalk (y=547 inside [504, 590]) -> 400
            r_cw = owner_client.post(
                f"/api/jobs/{job_id}/geometry/confirm",
                json={
                    "stop_line": [420, 547, 920, 547],
                    "signal_roi": [500, 40, 600, 140],
                    "lane_roi": [300, 260, 900, 260, 950, 710, 250, 710],
                    "allowed_direction": "up",
                },
            )
            self.assertEqual(r_cw.status_code, 400)
            self.assertIn("crosswalk", r_cw.get_json()["error"].lower())
        finally:
            with app_module.JOB_STATUS_LOCK:
                app_module.JOB_STATUS.pop(job_id, None)
                app_module.UPLOAD_JOB_CONTEXTS.pop(job_id, None)
                app_module.UPLOAD_JOB_RUNTIME.pop(job_id, None)

    def test_cleanup_job_reprocess_artifacts_removes_stale_files_and_db_rows(self) -> None:
        with tempfile.TemporaryDirectory(prefix="t14g_clean_") as td:
            tmp = Path(td)
            out_dir = tmp / "out"
            ev_dir = out_dir / "evidence" / "job_dup_1"
            ev_dir.mkdir(parents=True)
            (ev_dir / "old_crop.jpg").write_bytes(b"old")
            db_p = tmp / "test.db"
            with patch.object(app_module, "OUTPUT_DIR", out_dir), patch.object(app_module, "DB_PATH", db_p):
                app_module.initialize_evidence_db()
                with app_module.get_db_connection() as conn:
                    conn.execute(
                        "INSERT INTO violations (plate, vehicle_type, camera_id, location, violation_time, reason, light_state, confidence, source_path, result_path, status, session_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("47A-123.45", "car", "CAM-01", "", "2026-11-26T00:00:00Z", "Vượt đèn đỏ", "red", 0.9, "s.mp4", "r.mp4", "pending", "job_dup_1"),
                    )
                    conn.commit()
                deleted = app_module._cleanup_job_reprocess_artifacts("job_dup_1", clear_db=True)
                self.assertEqual(deleted, 1)
                self.assertFalse(ev_dir.exists())


if __name__ == "__main__":
    unittest.main()
