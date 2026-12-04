"""Task 10A mandatory integration & unit tests for Live Camera Configuration Backend.

Uses real isolated temporary SQLite databases and real LiveCameraRuntimeManager /
DetectionFilter / VehicleZoneFilter / ViolationEngine integration (never mocks away
persistence or runtime config loading).
"""

from __future__ import annotations

import json
import math
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from _test_support import app_module as runtime
from source.camera_config_service import validate_camera_geometry_payload
from source.detection_types import Detection
from source.media_analysis import MediaAnalysisContext


def _valid_cam_a_payload() -> dict:
    return {
        "reference_width": 640,
        "reference_height": 360,
        "vehicle_detection_roi": [20, 40, 620, 350],
        "lane_roi": [100, 100, 540, 100, 580, 350, 60, 350],
        "signal_roi": [480, 10, 560, 110],
        "stop_line": [80, 260, 560, 260],
        "allowed_direction": "up",
        "direction_vector": [320, 320, 320, 160],
        "location": "Ngã tư A - Bắc Nam",
    }


def _valid_cam_b_payload() -> dict:
    return {
        "reference_width": 1280,
        "reference_height": 720,
        "vehicle_detection_roi": [60, 80, 1220, 700],
        "lane_roi": [120, 180, 1100, 180, 1100, 620, 120, 620],
        "signal_roi": [80, 40, 180, 200],
        "stop_line": [640, 160, 640, 640],
        "allowed_direction": "left",
        "direction_vector": [960, 400, 320, 400],
        "location": "Ngã tư B - Đông Tây",
    }


class Task10ALiveCameraBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="task10a_db_")
        self.db_path = Path(self._tmp.name) / "task10a_test.db"
        self._db_patch = patch.object(runtime, "DB_PATH", self.db_path)
        self._db_patch.start()
        runtime.LIVE_CAMERA_RUNTIME_MANAGER.reset_all()
        runtime.UPLOAD_JOB_CONTEXTS.clear()
        runtime.initialize_evidence_db()
        runtime.create_admin_account("admin_10a", "AdminPass10A!")
        self.app = runtime.app
        self.app.config["TESTING"] = True

    def tearDown(self) -> None:
        runtime.LIVE_CAMERA_RUNTIME_MANAGER.reset_all()
        runtime.UPLOAD_JOB_CONTEXTS.clear()
        self._db_patch.stop()
        self._tmp.cleanup()

    def _login_admin(self, client) -> None:
        resp = client.post("/api/login", json={"username": "admin_10a", "password": "AdminPass10A!"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))

    def _db_row_count(self, camera_id: str | None = None) -> int:
        conn = sqlite3.connect(str(self.db_path))
        try:
            if camera_id is None:
                return int(conn.execute("SELECT COUNT(*) FROM camera_zones").fetchone()[0])
            return int(
                conn.execute("SELECT COUNT(*) FROM camera_zones WHERE camera_id = ?", (camera_id,)).fetchone()[0]
            )
        finally:
            conn.close()

    # 1, 2, 3, 9: Create, read, list, update via Admin API with real SQLite persistence
    def test_01_02_03_09_admin_create_read_list_update_real_sqlite_persistence(self):
        client = self.app.test_client()
        self._login_admin(client)

        # Create CAM-A (201)
        payload_a = {"camera_id": "CAM-A", **_valid_cam_a_payload()}
        res_create = client.post("/api/camera-zones", json=payload_a)
        self.assertEqual(res_create.status_code, 201, res_create.get_data(as_text=True))
        body_create = res_create.get_json()
        zone_a = body_create["zone"]
        self.assertTrue(zone_a["exists"])
        self.assertEqual(zone_a["camera_id"], "CAM-A")
        self.assertEqual(zone_a["geometry_status"], "CONFIRMED")
        self.assertEqual(zone_a["geometry_confidence"]["overall"], 1.0)
        self.assertEqual(zone_a["stop_line"], [80, 260, 560, 260])
        self.assertEqual(zone_a["vehicle_detection_roi"], [20, 40, 620, 350])
        self.assertEqual(zone_a["allowed_direction"], "up")
        self.assertEqual(zone_a["direction_vector"], [320, 320, 320, 160])
        self.assertIsNotNone(zone_a["updated_at"])
        v1 = zone_a["config_version"]

        # Duplicate create must be rejected (409)
        res_dup = client.post("/api/camera-zones", json=payload_a)
        self.assertEqual(res_dup.status_code, 409)

        # Read back single camera & list cameras
        res_get = client.get("/api/camera-zones/CAM-A")
        self.assertEqual(res_get.status_code, 200)
        got_a = res_get.get_json()["zone"]
        self.assertEqual(got_a["config_version"], v1)
        self.assertEqual(got_a["lane_roi"], payload_a["lane_roi"])
        # Ensure zero sensitive fields leaked
        serialized = json.dumps(res_get.get_json())
        self.assertNotIn("password_hash", serialized)
        self.assertNotIn("secret_key", serialized)

        res_list = client.get("/api/camera-zones")
        self.assertEqual(res_list.status_code, 200)
        cam_ids = [item["camera_id"] for item in res_list.get_json()["cameras"]]
        self.assertIn("CAM-01", cam_ids)
        self.assertIn("CAM-A", cam_ids)

        # Update CAM-A via PUT (200) and verify version increment + persistence
        updated_payload = {
            **_valid_cam_a_payload(),
            "stop_line": [90, 240, 550, 240],
            "location": "Ngã tư A - Cập nhật",
        }
        res_put = client.put("/api/camera-zones/CAM-A", json=updated_payload)
        self.assertEqual(res_put.status_code, 200, res_put.get_data(as_text=True))
        zone_a2 = res_put.get_json()["zone"]
        self.assertGreater(zone_a2["config_version"], v1)
        self.assertEqual(zone_a2["stop_line"], [90, 240, 550, 240])
        self.assertEqual(zone_a2["location"], "Ngã tư A - Cập nhật")
        self.assertEqual(self._db_row_count("CAM-A"), 2)

    # 4: Non-existent camera rejected cleanly (404) on read, update, delete, reload
    def test_04_nonexistent_camera_rejected_with_404(self):
        client = self.app.test_client()
        self._login_admin(client)

        self.assertEqual(client.get("/api/camera-zones/CAM-NO-EXIST").status_code, 404)
        self.assertEqual(
            client.put("/api/camera-zones/CAM-NO-EXIST", json=_valid_cam_a_payload()).status_code,
            404,
        )
        self.assertEqual(client.delete("/api/camera-zones/CAM-NO-EXIST").status_code, 404)
        self.assertEqual(
            client.post("/api/live-camera/reload", json={"camera_id": "CAM-NO-EXIST"}).status_code,
            404,
        )
        self.assertEqual(self._db_row_count("CAM-NO-EXIST"), 0)

    # 5: Invalid polygons rejected with zero partial DB writes
    def test_05_invalid_polygons_rejected_atomically(self):
        client = self.app.test_client()
        self._login_admin(client)
        before_rows = self._db_row_count()

        bad_polygons = [
            ("too_few_points", [100, 100]),
            ("odd_length", [100, 100, 200, 200, 300]),
            ("duplicate_vertices", [100, 100, 200, 100, 100, 100]),
            ("zero_area_collinear", [100, 100, 200, 100, 300, 100]),
            ("self_intersecting_bowtie", [100, 100, 300, 300, 300, 100, 100, 300]),
            ("out_of_bounds", [-10, 100, 500, 100, 500, 300, 10, 300]),
            ("inverted_rect", [300, 200, 100, 100]),
        ]
        for label, bad_poly in bad_polygons:
            with self.subTest(case=label):
                payload = {"camera_id": f"CAM-BAD-{label}", **_valid_cam_a_payload(), "lane_roi": bad_poly}
                res = client.post("/api/camera-zones", json=payload)
                self.assertEqual(res.status_code, 400, f"{label}: {res.get_data(as_text=True)}")
        self.assertEqual(self._db_row_count(), before_rows)

    # 6: NaN / Infinity / Boolean coordinates rejected strictly
    def test_06_nan_infinity_and_bool_coordinates_rejected(self):
        before_rows = self._db_row_count()
        bad_cases = [
            ("nan_stop_line_ratio", {**_valid_cam_a_payload(), "stop_line_ratio": float("nan")}),
            ("inf_stop_line_ratio", {**_valid_cam_a_payload(), "stop_line_ratio": float("inf")}),
            ("neg_inf_signal", {**_valid_cam_a_payload(), "signal_roi": [10, float("-inf"), 100, 100]}),
            ("nan_lane", {**_valid_cam_a_payload(), "lane_roi": [100, 100, float("nan"), 100, 500, 300, 100, 300]}),
            ("inf_stop_line", {**_valid_cam_a_payload(), "stop_line": [80, 260, float("inf"), 260]}),
            ("nan_vector", {**_valid_cam_a_payload(), "direction_vector": [320, float("nan"), 320, 160]}),
            ("bool_coord", {**_valid_cam_a_payload(), "signal_roi": [True, 10, 100, 100]}),
        ]
        for label, payload in bad_cases:
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    validate_camera_geometry_payload("CAM-NAN", payload)
                with self.assertRaises(ValueError):
                    runtime.save_camera_zone("CAM-NAN", payload)
        self.assertEqual(self._db_row_count(), before_rows)

    # 7: Invalid directions & stop-line parallel to traffic rejected
    def test_07_invalid_direction_and_parallel_stop_line_rejected(self):
        client = self.app.test_client()
        self._login_admin(client)
        before_rows = self._db_row_count()

        # Invalid direction label
        res1 = client.post("/api/camera-zones", json={"camera_id": "CAM-DIR1", **_valid_cam_a_payload(), "direction": "diagonal"})
        self.assertEqual(res1.status_code, 400)

        # Invalid allowed_direction MUST be rejected even when direction_vector is present!
        res2 = client.post("/api/camera-zones", json={"camera_id": "CAM-DIR2", **_valid_cam_a_payload(), "allowed_direction": "northwest"})
        self.assertEqual(res2.status_code, 400)

        # Vertical stop-line parallel to "up" travel direction MUST be rejected!
        res3 = client.post("/api/camera-zones", json={
            "camera_id": "CAM-PAR",
            **_valid_cam_a_payload(),
            "stop_line": [320, 100, 320, 320],
        })
        self.assertEqual(res3.status_code, 400)
        self.assertEqual(self._db_row_count(), before_rows)

    # 8: Customer / unauthenticated requests to all camera config & live endpoints rejected (403)
    def test_08_customer_and_guest_blocked_from_all_camera_apis(self):
        guest = self.app.test_client()
        before_rows = self._db_row_count()

        checks = [
            ("GET", "/api/camera-zones", None),
            ("POST", "/api/camera-zones", {"camera_id": "CAM-HACK", **_valid_cam_a_payload()}),
            ("GET", "/api/camera-zones/CAM-01", None),
            ("POST", "/api/camera-zones/CAM-01", _valid_cam_a_payload()),
            ("PUT", "/api/camera-zones/CAM-01", _valid_cam_a_payload()),
            ("DELETE", "/api/camera-zones/CAM-01", None),
            ("POST", "/api/live-camera/reload", {"camera_id": "CAM-01"}),
            ("POST", "/api/live-camera/start", {"camera_id": "CAM-01", "source": "webcam"}),
        ]
        for method, path, body in checks:
            with self.subTest(method=method, path=path):
                resp = guest.open(path, method=method, json=body)
                self.assertIn(resp.status_code, (401, 403))
                text = resp.get_data(as_text=True)
                self.assertNotIn("password_hash", text)
                self.assertNotIn("secret", text.lower())

        # Also simulate a logged-in non-admin customer session cookie
        with guest.session_transaction() as sess:
            sess["role"] = "customer"
            sess["admin_username"] = "admin_10a"
        self.assertEqual(
            guest.put("/api/camera-zones/CAM-01", json=_valid_cam_a_payload()).status_code,
            403,
        )
        self.assertEqual(self._db_row_count(), before_rows)

    # 10 & 11: Camera A & B isolation + restart/reload from real SQLite disk DB
    def test_10_11_camera_ab_isolation_and_restart_persistence(self):
        runtime.create_camera_zone("CAM-A", _valid_cam_a_payload())
        runtime.create_camera_zone("CAM-B", _valid_cam_b_payload())

        # Simulate full runtime restart (wipe in-memory runtime registry & reload from SQLite disk)
        runtime.LIVE_CAMERA_RUNTIME_MANAGER.reset_all()

        reloaded_a = runtime.get_camera_zone("CAM-A", require_exists=True)
        reloaded_b = runtime.get_camera_zone("CAM-B", require_exists=True)
        self.assertEqual(reloaded_a["reference_width"], 640)
        self.assertEqual(reloaded_a["allowed_direction"], "up")
        self.assertEqual(reloaded_a["stop_line"], [80, 260, 560, 260])
        self.assertEqual(reloaded_b["reference_width"], 1280)
        self.assertEqual(reloaded_b["allowed_direction"], "left")
        self.assertEqual(reloaded_b["stop_line"], [640, 160, 640, 640])
        self.assertNotEqual(reloaded_a["signal_roi"], reloaded_b["signal_roi"])

    # 12: Live Camera runtime loads exact per-camera confirmed config & fails closed on incomplete config
    def test_12_runtime_loads_confirmed_camera_config_and_fails_closed_when_incomplete(self):
        runtime.create_camera_zone("CAM-A", _valid_cam_a_payload())
        runtime.create_camera_zone("CAM-B", _valid_cam_b_payload())
        # Incomplete camera (missing signal_roi & lane_roi) -> MUST fail closed!
        runtime.create_camera_zone("CAM-INC", {
            "reference_width": 640,
            "reference_height": 360,
            "stop_line": [80, 260, 560, 260],
        })

        captured: dict[str, list[dict]] = {"CAM-A": [], "CAM-B": [], "CAM-INC": []}

        def fake_traffic_frame(frame, *args, **kwargs):
            # Capture exact runtime StopLineConfig, signal_roi_confirmed, DetectionFilter, VehicleZoneFilter
            cam_tag = str(kwargs.get("source_id", "")).split("_")[1]
            captured[cam_tag].append({
                "stop_line": kwargs["stop_line_config"],
                "signal_roi": kwargs["signal_roi"],
                "signal_roi_confirmed": kwargs["signal_roi_confirmed"],
                "detection_filter": kwargs["detection_filter"],
                "zone_filter": kwargs["vehicle_zone_filter"],
            })
            return frame, []

        proc_a = runtime._live_camera_processor("CAM-A")
        proc_b = runtime._live_camera_processor("CAM-B")
        proc_inc = runtime._live_camera_processor("CAM-INC")
        frame_hd = np.zeros((720, 1280, 3), dtype=np.uint8)

        with patch.object(runtime, "process_traffic_frame", side_effect=fake_traffic_frame):
            proc_a(frame_hd, "CAM-A")
            proc_b(frame_hd, "CAM-B")
            proc_inc(frame_hd, "CAM-INC")

        # CAM-A scaled from 640x360 -> 1280x720 (2x)
        ca = captured["CAM-A"][0]
        self.assertTrue(ca["stop_line"].enabled)
        self.assertEqual(ca["stop_line"].direction, "up")
        self.assertEqual((ca["stop_line"].stop_line_x1, ca["stop_line"].stop_line_y1, ca["stop_line"].stop_line_x2, ca["stop_line"].stop_line_y2), (160, 520, 1120, 520))
        self.assertTrue(ca["signal_roi_confirmed"])
        self.assertEqual(ca["signal_roi"], (960, 20, 1120, 220))
        self.assertEqual(ca["zone_filter"].allowed_direction, "up")
        # DetectionFilter enforces CAM-A's lane_roi
        outside_a = Detection(0, "car", 0.9, (5.0, 5.0, 40.0, 40.0), track_id=1)
        self.assertEqual(len(ca["detection_filter"].filter([outside_a], (720, 1280, 3)).kept), 0)

        # CAM-B loaded its own 1280x720 left-moving config independently!
        cb = captured["CAM-B"][0]
        self.assertTrue(cb["stop_line"].enabled)
        self.assertEqual(cb["stop_line"].direction, "left")
        self.assertEqual((cb["stop_line"].stop_line_x1, cb["stop_line"].stop_line_x2), (640, 640))
        self.assertTrue(cb["signal_roi_confirmed"])
        self.assertEqual(cb["signal_roi"], (80, 40, 180, 200))
        self.assertEqual(cb["zone_filter"].allowed_direction, "left")

        # CAM-INC failed closed: stop_line disabled, signal_roi_confirmed=False -> zero violations!
        ci = captured["CAM-INC"][0]
        self.assertFalse(ci["stop_line"].enabled)
        self.assertFalse(ci["signal_roi_confirmed"])
        self.assertIsNone(ci["signal_roi"])

    # 13: Safe hot-reload of CAM-A does not disturb CAM-B, handles invalid reload gracefully,
    # and keeps in-flight frames consistent on their immutable snapshot!
    def test_13_safe_reload_isolates_cameras_preserves_valid_on_error_and_protects_inflight_frame(self):
        runtime.create_camera_zone("CAM-A", _valid_cam_a_payload())
        runtime.create_camera_zone("CAM-B", _valid_cam_b_payload())

        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        frame_b = np.zeros((720, 1280, 3), dtype=np.uint8)
        proc_a = runtime._live_camera_processor("CAM-A")
        proc_b = runtime._live_camera_processor("CAM-B")

        seen_a: list[tuple[int, int, str]] = []
        seen_b: list[tuple[int, int, str]] = []
        in_flight_started = threading.Event()
        allow_in_flight_finish = threading.Event()
        trigger_midframe_update = {"active": False}

        def fake_traffic_frame(frm, *args, **kwargs):
            src = str(kwargs.get("source_id", ""))
            sl = kwargs["stop_line_config"]
            if "_CAM-A_" in src:
                if trigger_midframe_update["active"]:
                    in_flight_started.set()
                    allow_in_flight_finish.wait(timeout=3.0)
                seen_a.append((sl.stop_line_y1, sl.stop_line_y2, sl.direction))
            elif "_CAM-B_" in src:
                seen_b.append((sl.stop_line_x1, sl.stop_line_x2, sl.direction))
            return frm, []

        with patch.object(runtime, "process_traffic_frame", side_effect=fake_traffic_frame):
            # Initial frame on both cameras
            proc_a(frame, "CAM-A")
            proc_b(frame_b, "CAM-B")
            status_b_before = runtime.LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status("CAM-B")
            self.assertEqual(seen_a[-1], (260, 260, "up"))
            self.assertEqual(seen_b[-1], (640, 640, "left"))

            # Start an in-flight frame on CAM-A and update CAM-A concurrently mid-frame!
            trigger_midframe_update["active"] = True
            worker = threading.Thread(target=proc_a, args=(frame, "CAM-A"))
            worker.start()
            self.assertTrue(in_flight_started.wait(timeout=2.0))

            # Admin updates CAM-A to stop_line y=210 while frame is in-flight
            runtime.update_camera_zone("CAM-A", {**_valid_cam_a_payload(), "stop_line": [80, 210, 560, 210]})
            allow_in_flight_finish.set()
            worker.join(timeout=3.0)
            trigger_midframe_update["active"] = False

            # In-flight frame MUST have completed with old immutable snapshot (y=260), NOT torn!
            self.assertEqual(seen_a[-1], (260, 260, "up"))

            # Next frame on CAM-A atomically picks up the reloaded snapshot (y=210)!
            proc_a(frame, "CAM-A")
            self.assertEqual(seen_a[-1], (210, 210, "up"))

            # CAM-B was NEVER disturbed (same config_version & generation)!
            proc_b(frame_b, "CAM-B")
            status_b_after = runtime.LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status("CAM-B")
            self.assertEqual(status_b_after["config_version"], status_b_before["config_version"])
            self.assertEqual(status_b_after["reload_generation"], status_b_before["reload_generation"])
            self.assertEqual(seen_b[-1], (640, 640, "left"))

            # Simulate corrupted DB row during explicit reload of CAM-A -> MUST keep previous valid snapshot (y=210)!
            corrupt_loader = lambda _cid: {
                "camera_id": "CAM-A",
                "stop_line_configured": True,
                "reference_width": 640,
                "reference_height": 360,
                "lane_roi": [100, 100, float("nan"), 100, 300, 300],
            }
            reload_res = runtime.LIVE_CAMERA_RUNTIME_MANAGER.reload_camera("CAM-A", zone_loader=corrupt_loader)
            self.assertFalse(reload_res["ok"])
            self.assertTrue(reload_res["kept_previous_valid"])
            st_a = runtime.LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status("CAM-A")
            self.assertIsNotNone(st_a["last_reload_error"])
            self.assertTrue(st_a["confirmed"])
            self.assertEqual(st_a["stop_line_enabled"], True)
            # CAM-A keeps running on valid y=210!
            self.assertEqual(runtime.LIVE_CAMERA_RUNTIME_MANAGER._bundles["CAM-A"].snapshot.stop_line.stop_line_y1, 210)

    # 14: Upload AutoGeometry NEVER leaks into Live Camera configuration or runtime
    def test_14_upload_geometry_never_leaks_into_live_camera(self):
        runtime.create_camera_zone("CAM-A", _valid_cam_a_payload())
        # Populate UPLOAD_JOB_CONTEXTS with completely different unconfirmed upload geometry
        runtime.UPLOAD_JOB_CONTEXTS["job-leak-test"] = MediaAnalysisContext(
            source_path="upload_video.mp4",
            width=640,
            height=360,
            fps=25.0,
            frame_count=100,
            vehicle_detection_roi=(0, 0, 200, 200),
            signal_roi=(10, 10, 50, 50),
            lane_roi=(10, 10, 190, 10, 190, 190, 10, 190),
            stop_line=(10, 150, 190, 150),
            allowed_direction="right",
            geometry_status={
                "vehicle_detection_roi": "estimated",
                "signal_roi": "candidate",
                "lane_roi": "candidate",
                "allowed_direction": "candidate",
                "stop_line": "candidate",
            },
            geometry_confidence={k: 0.4 for k in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
        )

        seen: list[dict] = []

        def fake_traffic_frame(frm, *args, **kwargs):
            seen.append({
                "direction": kwargs["stop_line_config"].direction,
                "stop_line_y1": kwargs["stop_line_config"].stop_line_y1,
                "signal_roi": kwargs["signal_roi"],
                "signal_roi_confirmed": kwargs["signal_roi_confirmed"],
            })
            return frm, []

        proc_a = runtime._live_camera_processor("CAM-A")
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        with patch.object(runtime, "process_traffic_frame", side_effect=fake_traffic_frame):
            proc_a(frame, "CAM-A")

        # Live camera strictly uses CAM-A's DB config (up, y=260, signal=[480,10,560,110]), NOT upload's!
        self.assertEqual(seen[0]["direction"], "up")
        self.assertEqual(seen[0]["stop_line_y1"], 260)
        self.assertEqual(seen[0]["signal_roi"], (480, 10, 560, 110))
        self.assertTrue(seen[0]["signal_roi_confirmed"])


if __name__ == "__main__":
    unittest.main()
