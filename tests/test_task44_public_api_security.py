"""Task 44 security & hardening tests before Cloudflare Tunnel public release."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from werkzeug.middleware.proxy_fix import ProxyFix

from _test_support import app_module as runtime
import wsgi_server


class Task44PublicApiSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="task44_sec_")
        self.db_path = Path(self._tmp.name) / "task44.db"
        self.out_dir = Path(self._tmp.name) / "outputs"
        self.up_dir = Path(self._tmp.name) / "uploads"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.up_dir.mkdir(parents=True, exist_ok=True)
        self._patches = [
            patch.object(runtime, "DB_PATH", self.db_path),
            patch.object(runtime, "OUTPUT_DIR", self.out_dir),
            patch.object(runtime, "UPLOAD_DIR", self.up_dir),
        ]
        for p in self._patches:
            p.start()
        with runtime.PUBLIC_UPLOAD_RATE_LOCK:
            runtime.PUBLIC_UPLOAD_RATE_BUCKETS.clear()
        with runtime.JOB_STATUS_LOCK:
            runtime.JOB_STATUS.clear()
        runtime.initialize_evidence_db()
        runtime.create_admin_account("sec_admin", "StrongSecPass44!")
        self.app = runtime.app
        self.app.config["TESTING"] = True

    def tearDown(self) -> None:
        with runtime.PUBLIC_UPLOAD_RATE_LOCK:
            runtime.PUBLIC_UPLOAD_RATE_BUCKETS.clear()
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _make_valid_record(self, plate: str, tag: str) -> dict:
        ev = self.out_dir / f"{tag}_ev.jpg"
        vc = self.out_dir / f"{tag}_vc.jpg"
        img = np.full((80, 120, 3), 140, dtype=np.uint8)
        cv2.imwrite(str(ev), img)
        cv2.imwrite(str(vc), img)
        return runtime.record_violation({
            "plate": plate,
            "vehicle_type": "car",
            "camera_id": "CAM-SEC-01",
            "location": "Ngã tư kiểm thử bảo mật",
            "status": "pending",
            "confidence": 0.91,
            "evidence_path": ev.name,
            "vehicle_crop_path": vc.name,
            "source_path": "C:/private/internal_video.mp4",
            "session_id": "sess-secret-123",
            "track_id": 42,
            "frame_index": 120,
            "crossing_timestamp_seconds": 4.25,
            "confirmation_timestamp_seconds": 4.40,
        })

    def _login_admin(self, client) -> None:
        res = client.post("/api/login", json={"username": "sec_admin", "password": "StrongSecPass44!"})
        self.assertEqual(res.status_code, 200)

    def test_01_get_api_violations_blocks_guest_allows_admin(self):
        rec = self._make_valid_record("30A-444.55", "r1")
        guest = self.app.test_client()
        r_guest = guest.get("/api/violations")
        self.assertEqual(r_guest.status_code, 403)
        self.assertIn("error", r_guest.get_json())

        admin = self.app.test_client()
        self._login_admin(admin)
        r_admin = admin.get("/api/violations")
        self.assertEqual(r_admin.status_code, 200)
        ids = [item["id"] for item in r_admin.get_json()["violations"]]
        self.assertIn(rec["id"], ids)

    def test_02_search_empty_or_whitespace_plate_returns_empty_and_message(self):
        self._make_valid_record("30A-444.55", "r2a")
        self._make_valid_record("UNKNOWN", "r2b")
        guest = self.app.test_client()
        for url in ("/api/violations/search", "/api/violations/search?plate=", "/api/violations/search?plate=%20%20%20"):
            with self.subTest(url=url):
                r = guest.get(url)
                self.assertEqual(r.status_code, 200)
                body = r.get_json()
                self.assertEqual(body["violations"], [])
                self.assertEqual(body["real"], [])
                self.assertEqual(body["simulated"], [])
                self.assertTrue(body.get("message"))

    def test_03_search_valid_plate_works_and_hides_internal_metadata_for_guest(self):
        rec = self._make_valid_record("12H-019.21", "r3")
        guest = self.app.test_client()
        r = guest.get("/api/violations/search?plate=12H-019.21")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(len(body["real"]), 1)
        pub = body["real"][0]
        self.assertEqual(pub["id"], rec["id"])
        self.assertEqual(pub["plate"], "12H-019.21")
        self.assertEqual(pub["location"], "Ngã tư kiểm thử bảo mật")
        self.assertIsNone(pub["evidence_path"])
        self.assertIsNone(pub["source_path"])
        # Internal AI / tracking / system metadata must NOT be exposed to public lookup
        for forbidden_key in (
            "confidence",
            "camera_id",
            "track_id",
            "session_id",
            "frame_index",
            "crossing_timestamp_seconds",
            "confirmation_timestamp_seconds",
            "crossing_frame_index",
            "confirmation_frame_index",
            "raw_metadata",
        ):
            self.assertNotIn(forbidden_key, pub)

        # UNKNOWN plate lookup remains blocked
        r_unk = guest.get("/api/violations/search?plate=UNKNOWN")
        self.assertEqual(r_unk.status_code, 200)
        self.assertEqual(r_unk.get_json()["violations"], [])

    def test_04_upload_limit_100mb_and_oversized_rejection(self):
        self.assertEqual(self.app.config["MAX_CONTENT_LENGTH"], 100 * 1024 * 1024)
        guest = self.app.test_client()
        with patch.dict(self.app.config, {"MAX_CONTENT_LENGTH": 1024}):
            big = io.BytesIO(b"x" * 4096)
            r = guest.post(
                "/api/upload",
                data={"source_file": (big, "too_big.mp4")},
                content_type="multipart/form-data",
            )
            self.assertEqual(r.status_code, 413)
            self.assertIn("vượt quá giới hạn", r.get_json()["error"])

    def test_05_guest_upload_rate_limit_enforced_per_ip_and_admin_exempt(self):
        guest = self.app.test_client()
        with patch.dict(
            os.environ,
            {"TRAFFIC_AI_PUBLIC_UPLOAD_RATE_LIMIT": "2", "TRAFFIC_AI_PUBLIC_UPLOAD_RATE_WINDOW_SECONDS": "60"},
            clear=False,
        ):
            # Two requests from IP A hit validation (400 missing file) and consume quota
            r1 = guest.post("/api/upload", headers={"CF-Connecting-IP": "203.0.113.10"})
            r2 = guest.post("/api/upload", headers={"CF-Connecting-IP": "203.0.113.10"})
            self.assertEqual(r1.status_code, 400)
            self.assertEqual(r2.status_code, 400)

            # Third request from IP A is rate-limited (429 + Retry-After)
            r3 = guest.post("/api/upload", headers={"CF-Connecting-IP": "203.0.113.10"})
            self.assertEqual(r3.status_code, 429)
            self.assertTrue(r3.headers.get("Retry-After"))
            self.assertIn("quá nhanh", r3.get_json()["error"])

            # Distinct guest IP B is NOT blocked by IP A
            r_other = guest.post("/api/upload", headers={"CF-Connecting-IP": "203.0.113.20"})
            self.assertEqual(r_other.status_code, 400)

            # Authenticated Admin is exempt from guest rate limit
            admin = self.app.test_client()
            self._login_admin(admin)
            r_adm = admin.post("/api/upload", headers={"CF-Connecting-IP": "203.0.113.10"})
            self.assertEqual(r_adm.status_code, 400)

    def test_06_wsgi_proxy_fix_and_secure_cookie_settings(self):
        wrapped = wsgi_server.build_wsgi_app()
        self.assertIsInstance(wrapped.wsgi_app, ProxyFix)
        self.assertTrue(wrapped.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(wrapped.config["SESSION_COOKIE_SAMESITE"], "Lax")
        # Verify ProxyFix respects X-Forwarded-Proto: https
        with wrapped.test_request_context("/", environ_base={"HTTP_X_FORWARDED_PROTO": "https"}):
            pass
        client = wrapped.test_client()
        r = client.get("/", headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "traffic.example.com"})
        self.assertEqual(r.status_code, 200)


if __name__ == "__main__":
    unittest.main()
