"""Task 39 regression & unit tests for Local Webcam Live Camera flow."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from _test_support import app_module as runtime
from source.live_camera import LiveCameraStream, _encode_side_by_side_jpeg


class _FakeCapture:
    def __init__(self, frame: np.ndarray, *, opened: bool = True) -> None:
        self._frame = frame
        self._opened = opened
        self.released = False

    def isOpened(self) -> bool:
        return self._opened and not self.released

    def set(self, *_args, **_kwargs) -> bool:
        return True

    def read(self):
        if self.released or not self._opened:
            return False, None
        return True, self._frame.copy()

    def getBackendName(self) -> str:
        return "FAKE_DSHOW"

    def release(self) -> None:
        self.released = True
        self._opened = False


class Task39WebcamLiveCameraTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="task39_cam_")
        self.db_path = Path(self._tmp.name) / "task39.db"
        self._db_patch = patch.object(runtime, "DB_PATH", self.db_path)
        self._db_patch.start()
        runtime.LIVE_CAMERA_RUNTIME_MANAGER.reset_all()
        with runtime.JOB_STATUS_LOCK:
            runtime.JOB_STATUS.clear()
        runtime.initialize_evidence_db()
        runtime.create_admin_account("admin_39", "AdminPass39!")
        self.app = runtime.app
        self.app.config["TESTING"] = True
        self._ensure_stopped()

    def tearDown(self) -> None:
        self._ensure_stopped()
        runtime.LIVE_CAMERA_RUNTIME_MANAGER.reset_all()
        self._db_patch.stop()
        self._tmp.cleanup()

    def _ensure_stopped(self) -> None:
        with runtime.LIVE_CAMERA_LOCK:
            if runtime.LIVE_CAMERA_STREAM is not None:
                runtime.LIVE_CAMERA_STREAM.stop()
                runtime.LIVE_CAMERA_STREAM = None
            runtime.LIVE_CAMERA_STREAMS.clear()

    def _login_admin(self, client) -> None:
        res = client.post("/api/login", json={"username": "admin_39", "password": "AdminPass39!"})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))

    def test_devices_endpoint_requires_admin_and_returns_devices(self):
        guest = self.app.test_client()
        self.assertEqual(guest.get("/api/live-camera/devices").status_code, 403)

        admin = self.app.test_client()
        self._login_admin(admin)
        fake_devices = [
            {"index": 0, "name": "BYOM-Media", "label": "Webcam #0 — BYOM-Media (ảo, khung đen)", "available": True, "in_use_by_app": False, "is_virtual": True, "is_blank": True, "width": 640, "height": 480, "backend": "DSHOW", "recommended": False},
            {"index": 1, "name": "Integrated Webcam", "label": "Webcam #1 — Integrated Webcam", "available": True, "in_use_by_app": False, "is_virtual": False, "is_blank": False, "width": 640, "height": 480, "backend": "DSHOW", "recommended": True},
        ]
        with patch.object(runtime, "enumerate_webcam_devices", return_value=fake_devices):
            resp = admin.get("/api/live-camera/devices")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["count"], 2)
        self.assertEqual(body["recommended_index"], 1)

    def test_invalid_device_index_and_missing_camera_error(self):
        admin = self.app.test_client()
        self._login_admin(admin)

        bad_idx = admin.post("/api/live-camera/start", json={"camera_id": "CAM-01", "source": "webcam", "device_index": -1})
        self.assertEqual(bad_idx.status_code, 400)

        bad_str = admin.post("/api/live-camera/start", json={"camera_id": "CAM-01", "source": "webcam:abc"})
        self.assertEqual(bad_str.status_code, 400)

        with patch("source.live_camera._open_webcam_capture", return_value=(None, None, None)):
            missing = admin.post("/api/live-camera/start", json={"camera_id": "CAM-01", "source": "webcam", "device_index": 7})
        self.assertEqual(missing.status_code, 503)
        body = missing.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["status"]["ui_state"], "error")
        self.assertIn("Không thể mở thiết bị", body["error"])
        self.assertIsNone(runtime.LIVE_CAMERA_STREAM)

    def test_start_dedup_stream_stop_restart_and_fail_closed_warning(self):
        admin = self.app.test_client()
        self._login_admin(admin)
        frame = np.full((240, 320, 3), 120, dtype=np.uint8)
        frame[40:120, 60:180] = 220
        opened_caps: list[_FakeCapture] = []

        def fake_open(_idx: int):
            cap = _FakeCapture(frame)
            opened_caps.append(cap)
            return cap, "FAKE_DSHOW", frame.copy()

        with (
            patch("source.live_camera._open_webcam_capture", side_effect=fake_open),
            patch.object(runtime, "_live_camera_processor", return_value=lambda img, _cid: img.copy()),
            patch.object(runtime, "load_models", return_value=type("M", (), {"vehicle_detector": object()})()),
            patch.object(runtime, "reset_tracking_state", return_value=None),
        ):
            r1 = admin.post("/api/live-camera/start", json={"camera_id": "CAM-01", "source": "webcam", "device_index": 1, "device_label": "Webcam #1 — Integrated Webcam"})
            self.assertEqual(r1.status_code, 200, r1.get_data(as_text=True))
            st1 = r1.get_json()["status"]
            self.assertEqual(st1["ui_state"], "active")
            self.assertEqual(st1["device_index"], 1)
            self.assertEqual(st1["resolution"], [320, 240])
            self.assertFalse(st1["zone_summary"]["configured"])
            self.assertTrue(st1["zone_summary"]["warning"])
            self.assertEqual(len(opened_caps), 1)

            # Duplicate start on same camera + device must NOT open a second VideoCapture
            r_dup = admin.post("/api/live-camera/start", json={"camera_id": "CAM-01", "source": "webcam", "device_index": 1})
            self.assertEqual(r_dup.status_code, 200)
            self.assertTrue(r_dup.get_json().get("already_running"))
            self.assertEqual(len(opened_caps), 1)

            # Stream returns valid MJPEG with anti-buffering headers
            r_stream = admin.get("/api/live-camera/stream", buffered=False)
            self.assertEqual(r_stream.status_code, 200)
            self.assertIn("multipart/x-mixed-replace", r_stream.mimetype)
            self.assertIn("no-store", r_stream.headers.get("Cache-Control", ""))
            self.assertEqual(r_stream.headers.get("X-Accel-Buffering"), "no")
            first_chunk = next(r_stream.response)
            r_stream.close()
            self.assertIn(b"\xff\xd8", first_chunk)

            # Stop must release VideoCapture cleanly
            r_stop = admin.post("/api/live-camera/stop")
            self.assertEqual(r_stop.status_code, 200)
            self.assertTrue(opened_caps[0].released)
            self.assertIsNone(runtime.LIVE_CAMERA_STREAM)
            self.assertEqual(admin.get("/api/live-camera/stream").status_code, 404)

            # Restart after stop must succeed cleanly
            r2 = admin.post("/api/live-camera/start", json={"camera_id": "CAM-01", "source": "webcam:1"})
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(len(opened_caps), 2)
            self.assertEqual(admin.post("/api/live-camera/stop").status_code, 200)
            self.assertTrue(opened_caps[1].released)

    def test_admin_ui_contains_required_vietnamese_live_camera_controls(self):
        admin = self.app.test_client()
        self._login_admin(admin)
        html = admin.get("/admin").get_data(as_text=True)
        for token in (
            'id="liveDeviceIndex"',
            'id="refreshLiveDevices"',
            'id="liveStart"',
            'id="liveStop"',
            'id="liveStateBadge"',
            'id="liveActiveInfo"',
            'id="liveCalibrationWarning"',
            'id="livePreview"',
            "Bắt đầu camera",
            "Dừng camera",
            "Chưa kết nối",
            "Đang kết nối",
            "Đang hoạt động",
        ):
            self.assertIn(token, html)

    def test_encode_side_by_side_jpeg_produces_valid_jpeg(self):
        a = np.zeros((100, 120, 3), dtype=np.uint8)
        b = np.full((100, 120, 3), 255, dtype=np.uint8)
        encoded = _encode_side_by_side_jpeg(a, b)
        self.assertIsNotNone(encoded)
        assert encoded is not None
        self.assertTrue(encoded.startswith(b"\xff\xd8"))


if __name__ == "__main__":
    unittest.main()
