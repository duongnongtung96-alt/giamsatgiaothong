"""Task 14B — Visual Violation Annotation, Evidence Persistence/Reload & UI/RBAC Acceptance Tests."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

import app as app_module
from source.violation_engine import StopLineConfig
from source.violation_record_service import ViolationRecordService, write_evidence_image_atomic


class TestTask14BVisualEvidenceAndUI(unittest.TestCase):
    def test_visual_annotation_contact_point_ocr_prefix_and_unknown_fallback(self) -> None:
        frame = np.full((600, 800, 3), 100, dtype=np.uint8)
        plate_img = np.full((34, 96, 3), (245, 245, 245), dtype=np.uint8)
        meta = app_module.draw_confirmed_violation_annotation(
            frame,
            bbox=(200, 220, 420, 480),
            class_name="car",
            track_id=12,
            plate_crop=plate_img,
            plate_text="47A-123.45",
            corridor_id="corridor_up_01",
            violation_id=5,
            show_debug=True,
        )
        self.assertEqual(meta["contact_point"], [310, 480])
        self.assertIn("Vượt đèn đỏ", meta["header_line1"])
        self.assertIn("Loại: Car", meta["header_line2"])
        self.assertIn("corridor_up_01", meta["header_line2"])
        self.assertEqual(meta["ocr_label"], "OCR: 47A-123.45")
        self.assertIsNotNone(meta["inset_rect"])

        # Uncertain OCR must show OCR: UNKNOWN (never fabricate a plate)
        meta_unk = app_module.draw_confirmed_violation_annotation(
            frame,
            bbox=(480, 260, 620, 460),
            class_name="truck",
            track_id=13,
            plate_crop=None,
            plate_text="",
        )
        self.assertEqual(meta_unk["header_line2"], "Loại: Truck")
        self.assertEqual(meta_unk["ocr_label"], "OCR: UNKNOWN")

    def test_evidence_bundle_persists_and_retrieves_after_service_reload_and_http(self) -> None:
        """TC11-TC16 & TC19: original, annotated, vehicle_crop, plate_crop survive reload & HTTP fetch."""
        with tempfile.TemporaryDirectory(prefix="t14b_ev_") as tmpdir:
            tmp_path = Path(tmpdir)
            db_path = tmp_path / "temp_evidence.db"
            out_dir = tmp_path / "outputs"
            out_dir.mkdir(parents=True, exist_ok=True)

            orig_img = np.full((360, 640, 3), (80, 90, 100), dtype=np.uint8)
            ann_img = orig_img.copy()
            cv2.rectangle(ann_img, (180, 120), (360, 310), (0, 0, 255), 3)
            veh_crop = orig_img[120:310, 180:360].copy()
            plate_crop = np.full((32, 90, 3), (235, 235, 235), dtype=np.uint8)

            with patch.object(app_module, "DB_PATH", db_path), patch.object(app_module, "OUTPUT_DIR", out_dir):
                app_module.initialize_evidence_db()
                staged = app_module.VIOLATION_RECORD_SERVICE.stage_evidence_bundle(
                    session_id="sess_reload_14b",
                    camera_id="CAM-14B",
                    track_id=42,
                    journey_id="j42",
                    frame_index=88,
                    evidence_frame=ann_img,
                    vehicle_crop=veh_crop,
                    plate_crop=plate_crop,
                )
                orig_file = out_dir / "evidence" / "sess_reload_14b" / "original_frame_000088_track_42.jpg"
                write_evidence_image_atomic(orig_file, orig_img)
                orig_rel = str(orig_file.relative_to(out_dir)).replace("\\", "/")

                saved = app_module.record_violation(
                    {
                        "plate": "47A-123.45",
                        "vehicle_type": "car",
                        "camera_id": "CAM-14B",
                        "location": "Ngã tư Đắk Lắk",
                        "reason": "Vượt đèn đỏ",
                        "light_state": "red",
                        "confidence": 0.91,
                        "source_path": "1795532625388.mp4",
                        "result_path": "1795532625388_result.mp4",
                        "status": "pending",
                        "session_id": "sess_reload_14b",
                        "frame_index": 88,
                        "crossing_frame_index": 86,
                        "crossing_timestamp_seconds": 3.12,
                        "track_id": 42,
                        "vehicle_journey_id": 42,
                        "evidence_path": staged.evidence_rel,
                        "vehicle_crop_path": staged.vehicle_crop_rel,
                        "plate_crop_path": staged.plate_crop_rel,
                        "raw_metadata": {
                            "track_id": 42,
                            "vehicle_journey_id": 42,
                            "corridor_id": "corridor_up_01",
                            "stop_line_id": "stopline_01",
                            "signal_cluster_id": "signal_01",
                            "original_frame_path": orig_rel,
                            "ocr_confidence": 0.89,
                            "raw_ocr": "47A12345",
                            "ocr_validation_status": "format_valid",
                            "signal_state_at_crossing": "red",
                        },
                    },
                    staged_bundle=staged,
                )
                vid = int(saved["id"])
                self.assertFalse(saved.get("duplicate"))

                # Simulate server reload: brand-new ViolationRecordService instance reading from SQLite
                reloaded_svc = ViolationRecordService(
                    db_connection_factory=app_module.get_db_connection,
                    initialize_db=app_module.initialize_evidence_db,
                    output_dir_getter=lambda: app_module.OUTPUT_DIR,
                    safe_output_path_fn=app_module.VIOLATION_RECORD_SERVICE._safe_output_path,
                    normalize_plate_fn=app_module._normalize_ocr_text,
                    validate_plate_fn=app_module.validate_vietnamese_plate,
                    demo_mode_enabled_fn=lambda: False,
                )
                rec = reloaded_svc.get_violation_by_id(vid, include_evidence_check=True)
                self.assertIsNotNone(rec)
                assert rec is not None
                self.assertEqual(rec["id"], vid)
                self.assertEqual(rec["corridor_id"], "corridor_up_01")
                self.assertEqual(rec["stop_line_id"], "stopline_01")
                self.assertEqual(rec["signal_cluster_id"], "signal_01")
                self.assertEqual(rec["original_frame_path"], orig_rel)
                self.assertEqual(rec["ocr_confidence"], 0.89)
                self.assertTrue(rec["evidence_check"]["healthy"])
                for key in ("evidence_path", "vehicle_crop_path", "plate_crop_path", "original_frame_path"):
                    self.assertTrue(rec["evidence_check"]["files"][key]["readable"], f"{key} must be readable after reload")

                # Verify Admin HTTP access succeeds and Customer/Guest access is strictly blocked (TC17-TC20)
                client = app_module.app.test_client()
                # Guest blocked
                self.assertEqual(client.get(f"/api/admin/violations/{vid}").status_code, 403)
                self.assertEqual(client.get(f"/api/admin/violations/{vid}/evidence").status_code, 403)
                self.assertEqual(client.get(f"/results/{orig_rel}").status_code, 403)
                self.assertEqual(client.get("/api/camera-zones").status_code, 403)

                # Admin authenticated
                with client.session_transaction() as sess:
                    sess["admin_username"] = "admin_qa"
                    sess["employee_code"] = "admin_qa"
                    sess["role"] = "admin"
                with patch.object(app_module, "admin_is_authenticated", return_value=True):
                    r_det = client.get(f"/api/admin/violations/{vid}")
                    self.assertEqual(r_det.status_code, 200)
                    v_json = r_det.get_json()["violation"]
                    self.assertEqual(v_json["original_frame_path"], orig_rel)
                    self.assertEqual(v_json["corridor_id"], "corridor_up_01")

                    r_ev = client.get(f"/api/admin/violations/{vid}/evidence")
                    self.assertEqual(r_ev.status_code, 200)
                    self.assertTrue(r_ev.get_json()["evidence"]["healthy"])

                    # Every evidence image serves 200 OK with real decodable JPEG bytes
                    for rel_p in (v_json["original_frame_path"], v_json["evidence_path"], v_json["vehicle_crop_path"], v_json["plate_crop_path"]):
                        with client.get(f"/results/{rel_p}") as resp:
                            self.assertEqual(resp.status_code, 200)
                            decoded = cv2.imdecode(np.frombuffer(resp.data, dtype=np.uint8), cv2.IMREAD_COLOR)
                            self.assertIsNotNone(decoded)
                            self.assertGreater(decoded.size, 0)

                    # Admin HTML page contains thumbnail column, detail modal, and equal-aspect AI video grid
                    html = client.get("/admin").get_data(as_text=True)
                    self.assertIn("evidence-thumb", html)
                    self.assertIn("violationDetailBody", html)
                    self.assertIn("openViolationDetailModal", html)
                    self.assertIn("Ảnh toàn cảnh gốc (Original Frame)", html)
                    self.assertIn("Ảnh crop biển số (Plate Crop)", html)
                    self.assertIn('id="inputScreen"', html)
                    self.assertIn('id="outputScreen"', html)

    def test_live_camera_processor_evidence_parity(self) -> None:
        """Task 14C fix: _live_camera_processor persists original_frame_path & corridor/stop_line/signal IDs."""
        with tempfile.TemporaryDirectory(prefix="t14c_live_") as tmpdir:
            tmp_path = Path(tmpdir)
            db_path = tmp_path / "temp_live.db"
            out_dir = tmp_path / "outputs"
            out_dir.mkdir(parents=True, exist_ok=True)
            frame = np.full((360, 640, 3), (70, 80, 90), dtype=np.uint8)
            annotated = frame.copy()
            cv2.rectangle(annotated, (200, 120), (360, 300), (0, 0, 255), 3)
            plate_crop = np.full((30, 84, 3), (240, 240, 240), dtype=np.uint8)
            fake_event = {
                "track_id": 7,
                "vehicle_journey_id": 7,
                "vehicle_type": "car",
                "x1": 200,
                "y1": 120,
                "x2": 360,
                "y2": 300,
                "confidence": 0.92,
                "signal_state": "red",
                "crossing_signal_state": "red",
                "plate": "47A-395.30",
                "plate_crop": plate_crop,
                "plate_bbox": [240, 245, 324, 275],
                "plate_confidence": 0.81,
                "corridor_id": "corridor_up_01",
                "stop_line_id": "stopline_live_01",
                "signal_cluster_id": "signal_live_01",
                "post_line_violation_region": [150, 280, 480, 280, 480, 200, 150, 200],
                "crossing_frame_index": 0,
                "confirmation_frame_index": 0,
                "crossing_timestamp_seconds": 0.5,
                "confirmation_timestamp_seconds": 0.5,
                "ocr_details": {"ocr_confidence": 0.88, "raw_ocr": "47A39530", "validation_status": "format_valid"},
                "best_crop_meta": {"best_crop_frame_index": 0, "best_crop_score": 0.9},
            }
            with patch.object(app_module, "DB_PATH", db_path), patch.object(app_module, "OUTPUT_DIR", out_dir):
                app_module.initialize_evidence_db()
                with patch.object(app_module, "process_traffic_frame", return_value=(annotated, [fake_event])):
                    proc = app_module._live_camera_processor("CAM-14C-LIVE")
                    out_frame = proc(frame, "CAM-14C-LIVE")
                self.assertEqual(out_frame.shape, frame.shape)
                with app_module.get_db_connection() as conn:
                    rows = conn.execute("SELECT id FROM violations").fetchall()
                self.assertEqual(len(rows), 1)
                rec = app_module.VIOLATION_RECORD_SERVICE.get_violation_by_id(int(rows[0]["id"]), include_evidence_check=True)
                self.assertIsNotNone(rec)
                assert rec is not None
                self.assertEqual(rec["corridor_id"], "corridor_up_01")
                self.assertEqual(rec["stop_line_id"], "stopline_live_01")
                self.assertEqual(rec["signal_cluster_id"], "signal_live_01")
                self.assertTrue(rec["original_frame_path"])
                self.assertTrue(rec["evidence_check"]["healthy"])
                for key in ("original_frame_path", "evidence_path", "vehicle_crop_path", "plate_crop_path"):
                    self.assertTrue(rec["evidence_check"]["files"][key]["readable"], f"Live {key} must be readable")


if __name__ == "__main__":
    unittest.main()
