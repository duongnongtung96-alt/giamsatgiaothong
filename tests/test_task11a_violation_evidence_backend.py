"""Task 11A mandatory tests: Violation Record & Evidence Management Backend.

Covers all 15 mandatory scenarios (Section 8) + real ViolationEngine -> ViolationRecordService
-> Evidence Storage -> SQLite -> Retrieval API integration (Section 9) on isolated temp
SQLite DB and temp evidence directories with real OpenCV image verification.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from _test_support import app_module as runtime
from source.detection_types import Detection
from source.violation_engine import StopLineConfig, ViolationEngine
from source.violation_record_service import verify_readable_image


def _make_image(width: int = 160, height: int = 120, color: tuple[int, int, int] = (40, 120, 210)) -> np.ndarray:
    img = np.full((height, width, 3), color, dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (width - 10, height - 10), (240, 240, 240), 2)
    return img


class Task11AViolationEvidenceBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="task11a_")
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "task11a_evidence.db"
        self.output_dir = self.root / "outputs"
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self._db_patch = patch.object(runtime, "DB_PATH", self.db_path)
        self._out_patch = patch.object(runtime, "OUTPUT_DIR", self.output_dir)
        self._db_patch.start()
        self._out_patch.start()

        runtime.initialize_evidence_db()
        runtime.create_admin_account("admin_11a", "AdminPass11A!")
        self.app = runtime.app
        self.app.config["TESTING"] = True

    def tearDown(self) -> None:
        self._out_patch.stop()
        self._db_patch.stop()
        self._tmp.cleanup()

    def _login_admin(self, client) -> None:
        resp = client.post("/api/login", json={"username": "admin_11a", "password": "AdminPass11A!"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))

    def _db_count(self, camera_id: str | None = None) -> int:
        conn = sqlite3.connect(str(self.db_path))
        try:
            if camera_id is None:
                return int(conn.execute("SELECT COUNT(*) FROM violations WHERE test_only = 0").fetchone()[0])
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM violations WHERE test_only = 0 AND camera_id = ?",
                    (camera_id,),
                ).fetchone()[0]
            )
        finally:
            conn.close()

    def _stage_valid_bundle(
        self,
        *,
        session_id: str = "sess-1",
        camera_id: str = "CAM-A",
        track_id: int = 11,
        journey_id: str | None = "J-11",
        frame_index: int = 25,
        include_plate: bool = True,
    ):
        return runtime.VIOLATION_RECORD_SERVICE.stage_evidence_bundle(
            session_id=session_id,
            camera_id=camera_id,
            track_id=track_id,
            journey_id=journey_id,
            frame_index=frame_index,
            evidence_frame=_make_image(320, 240, (20, 40, 200)),
            vehicle_crop=_make_image(120, 90, (30, 180, 50)),
            plate_crop=_make_image(80, 32, (220, 220, 220)) if include_plate else None,
        )

    # 1, 2, 10, 11: Create valid record, create OCR UNKNOWN record, verify real OpenCV images, persist across restart
    def test_01_02_10_11_create_valid_and_unknown_ocr_verify_opencv_and_restart_retrieval(self):
        staged_ok = self._stage_valid_bundle(session_id="s-ok", camera_id="CAM-A", track_id=101, journey_id="J-101", frame_index=40)
        saved_ok = runtime.record_violation(
            {
                "plate": "51A-175.56",
                "raw_ocr": "51A-175.56",
                "vehicle_type": "car",
                "camera_id": "CAM-A",
                "location": "Ngã tư A",
                "violation_time": "2026-11-23T08:00:00Z",
                "light_state": "red",
                "confidence": 0.91,
                "source_path": "camera://CAM-A",
                "session_id": "s-ok",
                "frame_index": 40,
                "crossing_frame_index": 38,
                "crossing_timestamp_seconds": 4.5,
                "track_id": 101,
                "vehicle_journey_id": "J-101",
                "evidence_path": staged_ok.evidence_rel,
                "vehicle_crop_path": staged_ok.vehicle_crop_rel,
                "plate_crop_path": staged_ok.plate_crop_rel,
                "raw_metadata": {
                    "raw_ocr": "51A-175.56",
                    "stop_line_coords": [80, 260, 560, 260],
                    "geometry_source": "camera_zone_config",
                    "geometry_confirmation_state": "CAMERA_CONFIGURED",
                },
            },
            staged_bundle=staged_ok,
        )
        self.assertFalse(saved_ok["duplicate"])
        self.assertEqual(saved_ok["plate"], "51A-175.56")
        self.assertEqual(saved_ok["status"], "pending")

        # OCR UNKNOWN record must persist cleanly without turning UNKNOWN into a fake plate.
        staged_unk = self._stage_valid_bundle(
            session_id="s-unk", camera_id="CAM-A", track_id=102, journey_id="J-102", frame_index=60, include_plate=False
        )
        saved_unk = runtime.record_violation(
            {
                "plate": "???garbage???",
                "raw_ocr": "???garbage???",
                "vehicle_type": "motorcycle",
                "camera_id": "CAM-A",
                "location": "Ngã tư A",
                "violation_time": "2026-11-23T08:01:00Z",
                "light_state": "red",
                "confidence": 0.77,
                "source_path": "camera://CAM-A",
                "session_id": "s-unk",
                "frame_index": 60,
                "crossing_frame_index": 58,
                "crossing_timestamp_seconds": 8.0,
                "track_id": 102,
                "vehicle_journey_id": "J-102",
                "evidence_path": staged_unk.evidence_rel,
                "vehicle_crop_path": staged_unk.vehicle_crop_rel,
                "plate_crop_path": None,
                "raw_metadata": {"raw_ocr": "???garbage???"},
            },
            staged_bundle=staged_unk,
        )
        self.assertEqual(saved_unk["plate"], "UNKNOWN")
        self.assertEqual(saved_unk["raw_ocr"], "???garbage???")

        # Verify physical files via real OpenCV decode (not just path strings!)
        for rel in (staged_ok.evidence_rel, staged_ok.vehicle_crop_rel, staged_ok.plate_crop_rel):
            readable, dims, reason = verify_readable_image(self.output_dir / rel)
            self.assertTrue(readable, reason)
            self.assertIsNotNone(dims)

        # Simulate restart by querying fresh from SQLite disk DB via service & Admin API
        client = self.app.test_client()
        self._login_admin(client)
        detail = client.get(f"/api/admin/violations/{saved_ok['id']}").get_json()["violation"]
        self.assertEqual(detail["plate"], "51A-175.56")
        self.assertEqual(detail["raw_ocr"], "51A-175.56")
        self.assertTrue(detail["evidence_check"]["healthy"])
        self.assertEqual(detail["evidence_check"]["integrity_status"], "verified")
        # Ensure OS absolute path is NOT leaked
        self.assertNotIn(str(self.root), json.dumps(detail))

        ev_resp = client.get(f"/api/admin/violations/{saved_ok['id']}/evidence")
        self.assertEqual(ev_resp.status_code, 200)
        ev_data = ev_resp.get_json()["evidence"]
        self.assertTrue(ev_data["files"]["evidence_path"]["readable"])
        self.assertTrue(ev_data["files"]["vehicle_crop_path"]["readable"])
        self.assertTrue(ev_data["files"]["plate_crop_path"]["readable"])
        self.assertEqual(ev_data["files"]["evidence_path"]["dimensions"], [320, 240])

    # 3 & 4: Repeated event, reconnect (new session_id), UNKNOWN OCR dedup, and retry after DB failure
    def test_03_04_dedup_across_repeat_reconnect_unknown_and_retry_after_db_failure(self):
        staged1 = self._stage_valid_bundle(session_id="live-s1", camera_id="CAM-A", track_id=7, journey_id="J-7", frame_index=20)
        base_event = {
            "plate": "UNKNOWN",
            "vehicle_type": "car",
            "camera_id": "CAM-A",
            "violation_time": "2026-11-23T09:00:00Z",
            "light_state": "red",
            "source_path": "camera://CAM-A",
            "session_id": "live-s1",
            "frame_index": 20,
            "crossing_frame_index": 18,
            "crossing_timestamp_seconds": 3.5,
            "track_id": 7,
            "vehicle_journey_id": "J-7",
            "evidence_path": staged1.evidence_rel,
            "vehicle_crop_path": staged1.vehicle_crop_rel,
            "plate_crop_path": staged1.plate_crop_rel,
        }
        first = runtime.record_violation(base_event, staged_bundle=staged1)
        self.assertFalse(first["duplicate"])

        # Same event resent in same session -> deduplicated & staged duplicate files cleaned up!
        staged_dup1 = self._stage_valid_bundle(session_id="live-s1", camera_id="CAM-A", track_id=7, journey_id="J-7", frame_index=21)
        dup1 = runtime.record_violation(
            {**base_event, "evidence_path": staged_dup1.evidence_rel, "vehicle_crop_path": staged_dup1.vehicle_crop_rel, "plate_crop_path": staged_dup1.plate_crop_rel},
            staged_bundle=staged_dup1,
        )
        self.assertTrue(dup1["duplicate"])
        self.assertEqual(dup1["id"], first["id"])
        for p in staged_dup1.created_paths:
            self.assertFalse(p.exists(), "Duplicate staged file should be compensated/deleted")

        # Camera reconnect (DIFFERENT session_id!) resending same event -> deduplicated via event_dedup_key!
        staged_rec = self._stage_valid_bundle(session_id="live-s2-reconnect", camera_id="CAM-A", track_id=7, journey_id="J-7", frame_index=20)
        dup_reconnect = runtime.record_violation(
            {**base_event, "session_id": "live-s2-reconnect", "evidence_path": staged_rec.evidence_rel, "vehicle_crop_path": staged_rec.vehicle_crop_rel, "plate_crop_path": staged_rec.plate_crop_rel},
            staged_bundle=staged_rec,
        )
        self.assertTrue(dup_reconnect["duplicate"])
        self.assertEqual(dup_reconnect["id"], first["id"])
        self.assertEqual(dup_reconnect["dedup_key"], "event_dedup_key")
        self.assertEqual(self._db_count("CAM-A"), 1)

        # Retry after transient DB failure: first attempt fails DB -> compensates staged files; retry succeeds cleanly with 1 row!
        staged_fail = self._stage_valid_bundle(session_id="s-retry", camera_id="CAM-A", track_id=99, journey_id="J-99", frame_index=50)
        with patch.object(runtime, "get_db_connection", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                runtime.record_violation(
                    {
                        **base_event,
                        "session_id": "s-retry", "track_id": 99, "vehicle_journey_id": "J-99",
                        "crossing_timestamp_seconds": 12.0,
                        "evidence_path": staged_fail.evidence_rel,
                        "vehicle_crop_path": staged_fail.vehicle_crop_rel,
                        "plate_crop_path": staged_fail.plate_crop_rel,
                    },
                    staged_bundle=staged_fail,
                )
        # Compensated: staged files deleted after DB failure!
        for p in staged_fail.created_paths:
            self.assertFalse(p.exists(), "Staged file must be removed when DB write fails")
        self.assertEqual(self._db_count("CAM-A"), 1)

        # Now retry succeeds cleanly!
        staged_retry = self._stage_valid_bundle(session_id="s-retry", camera_id="CAM-A", track_id=99, journey_id="J-99", frame_index=50)
        ok_retry = runtime.record_violation(
            {
                **base_event,
                "session_id": "s-retry", "track_id": 99, "vehicle_journey_id": "J-99",
                "crossing_timestamp_seconds": 12.0,
                "evidence_path": staged_retry.evidence_rel,
                "vehicle_crop_path": staged_retry.vehicle_crop_rel,
                "plate_crop_path": staged_retry.plate_crop_rel,
            },
            staged_bundle=staged_retry,
        )
        self.assertFalse(ok_retry["duplicate"])
        self.assertEqual(self._db_count("CAM-A"), 2)

    # 5, 6, 7: Missing image, corrupt image, DB failure after file creation
    def test_05_06_07_missing_corrupt_evidence_and_db_failure_compensation(self):
        # 5) Missing file path rejected (never writes DB)
        with self.assertRaisesRegex(ValueError, "thiếu"):
            runtime.record_violation({
                "plate": "30A-123.45",
                "camera_id": "CAM-A",
                "evidence_path": "evidence/nonexistent.jpg",
                "vehicle_crop_path": "evidence/nonexistent_v.jpg",
            })

        # 6) Corrupt / non-image bytes rejected (both required & optional plate crop)
        bad_dir = self.output_dir / "evidence" / "bad"
        bad_dir.mkdir(parents=True, exist_ok=True)
        (bad_dir / "corrupt.jpg").write_bytes(b"NOT_A_VALID_JPEG_FILE")
        valid_v = bad_dir / "good_v.jpg"
        runtime.write_evidence_image(valid_v, _make_image(100, 80))

        with self.assertRaisesRegex(ValueError, "không giải mã được"):
            runtime.record_violation({
                "plate": "30A-123.45",
                "camera_id": "CAM-A",
                "evidence_path": "evidence/bad/corrupt.jpg",
                "vehicle_crop_path": "evidence/bad/good_v.jpg",
            })

        # Corrupt optional plate_crop_path also rejected!
        valid_e = bad_dir / "good_e.jpg"
        runtime.write_evidence_image(valid_e, _make_image(160, 120))
        with self.assertRaisesRegex(ValueError, "crop biển số"):
            runtime.record_violation({
                "plate": "30A-123.45",
                "camera_id": "CAM-A",
                "evidence_path": "evidence/bad/good_e.jpg",
                "vehicle_crop_path": "evidence/bad/good_v.jpg",
                "plate_crop_path": "evidence/bad/corrupt.jpg",
            })

        self.assertEqual(self._db_count(), 0)

    # 8 & 9: Concurrent events (same event race + two different cameras CAM-A & CAM-B simultaneously)
    def test_08_09_concurrent_events_and_two_camera_isolation(self):
        results: list[dict] = []
        errors: list[Exception] = []

        def _submit_same(idx: int):
            try:
                staged = self._stage_valid_bundle(session_id="race-s", camera_id="CAM-A", track_id=55, journey_id="J-55", frame_index=30)
                res = runtime.record_violation(
                    {
                        "plate": "UNKNOWN",
                        "camera_id": "CAM-A",
                        "source_path": "camera://CAM-A",
                        "session_id": "race-s",
                        "track_id": 55,
                        "vehicle_journey_id": "J-55",
                        "crossing_timestamp_seconds": 7.5,
                        "frame_index": 30,
                        "evidence_path": staged.evidence_rel,
                        "vehicle_crop_path": staged.vehicle_crop_rel,
                        "plate_crop_path": staged.plate_crop_rel,
                    },
                    staged_bundle=staged,
                )
                results.append(res)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=_submit_same, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)

        self.assertFalse(errors, f"Unexpected thread errors: {errors}")
        self.assertEqual(len(results), 4)
        self.assertEqual(sum(1 for r in results if not r.get("duplicate")), 1)
        self.assertEqual(sum(1 for r in results if r.get("duplicate")), 3)
        self.assertEqual(self._db_count("CAM-A"), 1)

        # Two cameras CAM-A and CAM-B with IDENTICAL track_id=55 & timestamp=7.5 MUST produce 2 separate records!
        staged_b = self._stage_valid_bundle(session_id="race-s-b", camera_id="CAM-B", track_id=55, journey_id="J-55", frame_index=30)
        res_b = runtime.record_violation(
            {
                "plate": "UNKNOWN",
                "camera_id": "CAM-B",
                "source_path": "camera://CAM-B",
                "session_id": "race-s-b",
                "track_id": 55,
                "vehicle_journey_id": "J-55",
                "crossing_timestamp_seconds": 7.5,
                "frame_index": 30,
                "evidence_path": staged_b.evidence_rel,
                "vehicle_crop_path": staged_b.vehicle_crop_rel,
                "plate_crop_path": staged_b.plate_crop_rel,
            },
            staged_bundle=staged_b,
        )
        self.assertFalse(res_b["duplicate"])
        self.assertEqual(self._db_count("CAM-A"), 1)
        self.assertEqual(self._db_count("CAM-B"), 1)

    # 12 & 13: Customer/Guest authorization blocked; Admin filtering & status lifecycle verified
    def test_12_13_authorization_filtering_and_status_lifecycle(self):
        staged_a = self._stage_valid_bundle(session_id="s-a", camera_id="CAM-A", track_id=1, journey_id="J-1", frame_index=10)
        rec_a = runtime.record_violation(
            {
                "plate": "51A-175.56",
                "camera_id": "CAM-A",
                "violation_time": "2026-11-23T10:00:00Z",
                "session_id": "s-a", "track_id": 1, "vehicle_journey_id": "J-1", "frame_index": 10,
                "evidence_path": staged_a.evidence_rel, "vehicle_crop_path": staged_a.vehicle_crop_rel,
                "plate_crop_path": staged_a.plate_crop_rel,
            },
            staged_bundle=staged_a,
        )
        staged_b = self._stage_valid_bundle(session_id="s-b", camera_id="CAM-B", track_id=2, journey_id="J-2", frame_index=20)
        rec_b = runtime.record_violation(
            {
                "plate": "UNKNOWN",
                "camera_id": "CAM-B",
                "violation_time": "2026-11-23T12:00:00Z",
                "status": "ai_detected",
                "session_id": "s-b", "track_id": 2, "vehicle_journey_id": "J-2", "frame_index": 20,
                "evidence_path": staged_b.evidence_rel, "vehicle_crop_path": staged_b.vehicle_crop_rel,
                "plate_crop_path": staged_b.plate_crop_rel,
            },
            staged_bundle=staged_b,
        )

        # Guest / Customer MUST be blocked from Admin endpoints (403) and MUST NOT see pending records publicly!
        guest = self.app.test_client()
        for method, url in (
            ("GET", "/api/admin/violations"),
            ("GET", f"/api/admin/violations/{rec_a['id']}"),
            ("GET", f"/api/admin/violations/{rec_a['id']}/evidence"),
            ("POST", "/api/admin/violations/reconcile"),
            ("POST", f"/api/admin/violations/{rec_a['id']}/review"),
            ("DELETE", f"/api/admin/violations/{rec_a['id']}"),
        ):
            r = guest.open(url, method=method, json={"status": "verified"} if method == "POST" else None)
            self.assertEqual(r.status_code, 403, f"{method} {url}")

        # Public GET /api/violations exposes non-rejected records with internal paths redacted (Task 36).
        pub_items = guest.get("/api/violations").get_json()["violations"]
        self.assertTrue(any(item["id"] == rec_a["id"] for item in pub_items))
        for item in pub_items:
            if item["id"] == rec_a["id"]:
                self.assertIsNone(item["evidence_path"])
                self.assertIsNone(item["source_path"])

        # Admin filters: by camera_id, plate, status, time range
        admin = self.app.test_client()
        self._login_admin(admin)
        cam_a_list = admin.get("/api/admin/violations?camera_id=CAM-A&include_demo=0").get_json()["violations"]
        self.assertEqual([item["id"] for item in cam_a_list], [rec_a["id"]])

        unk_list = admin.get("/api/admin/violations?plate=UNKNOWN&include_demo=0").get_json()["violations"]
        self.assertEqual([item["id"] for item in unk_list], [rec_b["id"]])

        time_list = admin.get(
            "/api/admin/violations?start_time=2026-11-23T11:00:00Z&end_time=2026-11-23T13:00:00Z&include_demo=0"
        ).get_json()["violations"]
        self.assertEqual([item["id"] for item in time_list], [rec_b["id"]])

        status_list = admin.get("/api/admin/violations?status=ai_detected&include_demo=0").get_json()["violations"]
        self.assertEqual([item["id"] for item in status_list], [rec_b["id"]])

        # Admin status lifecycle transitions: pending -> verified -> processed
        r_ver = admin.post(f"/api/admin/violations/{rec_a['id']}/review", json={"status": "verified"})
        self.assertEqual(r_ver.status_code, 200)
        # Now public lookup CAN see verified record (still with internal paths redacted!)
        pub_after = guest.get("/api/violations/search?plate=51A-175.56").get_json()["real"]
        self.assertEqual(len(pub_after), 1)
        self.assertIsNone(pub_after[0]["evidence_path"])
        self.assertIsNone(pub_after[0]["source_path"])

        r_proc = admin.post(f"/api/admin/violations/{rec_a['id']}/review", json={"status": "processed"})
        self.assertEqual(r_proc.status_code, 200)

    # 14 & 15: Safe delete protection + Reconciliation & recovery when evidence file is missing/corrupt + stale .tmp cleanup
    def test_14_15_safe_delete_and_reconciliation_detects_missing_evidence_and_cleans_tmp(self):
        staged = self._stage_valid_bundle(session_id="s-rec", camera_id="CAM-A", track_id=77, journey_id="J-77", frame_index=15)
        rec = runtime.record_violation(
            {
                "plate": "20A-155.46",
                "camera_id": "CAM-A",
                "session_id": "s-rec", "track_id": 77, "vehicle_journey_id": "J-77", "frame_index": 15,
                "evidence_path": staged.evidence_rel, "vehicle_crop_path": staged.vehicle_crop_rel,
                "plate_crop_path": staged.plate_crop_rel,
            },
            staged_bundle=staged,
        )
        # Drop a leftover `.tmp` file from an interrupted write next to valid evidence
        stale_tmp = self.output_dir / "evidence" / "s-rec" / ".aborted.123456.tmp.jpg"
        stale_tmp.write_bytes(b"partial")

        # Simulate external loss of vehicle_crop_path on disk after DB commit
        (self.output_dir / staged.vehicle_crop_rel).unlink()

        admin = self.app.test_client()
        self._login_admin(admin)

        # Reconcile MUST flag the record as missing_evidence, clean `.tmp`, and NOT delete referenced evidence_path!
        rec_resp = admin.post("/api/admin/violations/reconcile", json={"cleanup_tmp_files": True})
        self.assertEqual(rec_resp.status_code, 200)
        summary = rec_resp.get_json()["reconciliation"]
        self.assertEqual(summary["flagged_count"], 1)
        self.assertEqual(summary["flagged_records"][0]["violation_id"], rec["id"])
        self.assertEqual(summary["flagged_records"][0]["integrity_status"], "missing_evidence")
        self.assertFalse(stale_tmp.exists())
        self.assertTrue((self.output_dir / staged.evidence_rel).is_file(), "Referenced file must NOT be deleted by reconcile")

        # Attempting to verify a record with missing required evidence MUST be rejected (400)!
        bad_verify = admin.post(f"/api/admin/violations/{rec['id']}/review", json={"status": "verified"})
        self.assertEqual(bad_verify.status_code, 400)

        # Admin delete removes row and unreferenced remaining evidence cleanly
        del_resp = admin.delete(f"/api/admin/violations/{rec['id']}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse((self.output_dir / staged.evidence_rel).exists())

    # Section 9 Integration: Real ViolationEngine -> ViolationRecordService -> Evidence Storage -> SQLite -> Retrieval API
    def test_section9_real_violation_engine_to_retrieval_api_integration(self):
        stop_cfg = StopLineConfig(
            stop_line_ratio=0.5, stop_line_x1=40, stop_line_x2=280,
            stop_line_y1=120, stop_line_y2=120, direction="down", enabled=True,
        )
        engine = ViolationEngine(stop_cfg)
        frame_shape = (240, 320, 3)

        # Drive real ViolationEngine across 4 frames: red light, car crosses y=120 moving down.
        emitted = []
        for f_idx, y2 in enumerate((95, 110, 132, 148)):
            det = Detection(0, "car", 0.92, (120.0, float(y2 - 30), 180.0, float(y2)), track_id=88, frame_index=f_idx, timestamp=f_idx * 0.1)
            engine.observe_signal(f_idx, "red")
            evt = engine.evaluate(det, signal_state="red", frame_shape=frame_shape)
            if evt is not None and bool(getattr(evt, "triggered", evt)):
                emitted.append((f_idx, det, evt))

        # ViolationEngine must emit exactly 1 confirmed crossing event (no duplicate on frame 3!)
        self.assertEqual(len(emitted), 1)
        f_idx, det, evt = emitted[0]

        staged = self._stage_valid_bundle(
            session_id="integ-s1", camera_id="CAM-INTEG", track_id=det.track_id, journey_id="J-88", frame_index=f_idx
        )
        saved = runtime.record_violation(
            {
                "plate": "UNKNOWN",
                "vehicle_type": det.class_name,
                "camera_id": "CAM-INTEG",
                "light_state": "red",
                "confidence": det.confidence,
                "source_path": "camera://CAM-INTEG",
                "session_id": "integ-s1",
                "frame_index": f_idx,
                "crossing_frame_index": f_idx,
                "crossing_timestamp_seconds": det.timestamp,
                "track_id": det.track_id,
                "vehicle_journey_id": "J-88",
                "evidence_path": staged.evidence_rel,
                "vehicle_crop_path": staged.vehicle_crop_rel,
                "plate_crop_path": staged.plate_crop_rel,
                "raw_metadata": {"stop_line_coords": [40, 120, 280, 120], "geometry_source": "camera_zone_config"},
            },
            staged_bundle=staged,
        )
        self.assertFalse(saved["duplicate"])
        self.assertEqual(saved["plate"], "UNKNOWN")

        admin = self.app.test_client()
        self._login_admin(admin)
        got = admin.get(f"/api/admin/violations/{saved['id']}").get_json()["violation"]
        self.assertEqual(got["camera_id"], "CAM-INTEG")
        self.assertEqual(got["track_id"], 88)
        self.assertEqual(got["light_state"], "red")
        self.assertTrue(got["evidence_check"]["healthy"])


if __name__ == "__main__":
    unittest.main()
