"""Task 51 compatibility tests for Cloudflare Pages static build, /api/auth/status, and optional CORS."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from _test_support import app_module as runtime
from scripts.build_cloudflare_pages import build_cloudflare_pages


class Task51CloudflareCompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="task51_cf_")
        self.db_path = Path(self._tmp.name) / "task51.db"
        self._db_patch = patch.object(runtime, "DB_PATH", self.db_path)
        self._db_patch.start()
        runtime.initialize_evidence_db()
        runtime.create_admin_account("cf_admin", "StrongCFPass51!")
        self.app = runtime.app
        self.app.config["TESTING"] = True

    def tearDown(self) -> None:
        self._db_patch.stop()
        self._tmp.cleanup()

    def test_01_auth_status_reflects_guest_and_admin_sessions(self):
        client = self.app.test_client()
        r_guest = client.get("/api/auth/status")
        self.assertEqual(r_guest.status_code, 200)
        self.assertIn("no-store", r_guest.headers.get("Cache-Control", ""))
        self.assertEqual(r_guest.get_json(), {"authenticated": False, "username": "", "role": "guest"})

        r_login = client.post("/api/login", json={"username": "cf_admin", "password": "StrongCFPass51!"})
        self.assertEqual(r_login.status_code, 200)
        r_admin = client.get("/api/auth/status")
        self.assertEqual(r_admin.status_code, 200)
        self.assertEqual(r_admin.get_json(), {"authenticated": True, "username": "cf_admin", "role": "admin"})

    def test_02_optional_cors_allowlist_disabled_by_default_and_works_when_configured(self):
        client = self.app.test_client()
        with patch.dict(os.environ, {"TRAFFIC_AI_CORS_ORIGINS": ""}, clear=False):
            r_no_cors = client.get("/api/auth/status", headers={"Origin": "https://giamsatgiaothong.pages.dev"})
            self.assertNotIn("Access-Control-Allow-Origin", r_no_cors.headers)

        with patch.dict(os.environ, {"TRAFFIC_AI_CORS_ORIGINS": "https://giamsatgiaothong.pages.dev"}, clear=False):
            r_ok = client.get("/api/auth/status", headers={"Origin": "https://giamsatgiaothong.pages.dev"})
            self.assertEqual(r_ok.headers.get("Access-Control-Allow-Origin"), "https://giamsatgiaothong.pages.dev")
            self.assertEqual(r_ok.headers.get("Access-Control-Allow-Credentials"), "true")

            r_pre = client.open("/api/login", method="OPTIONS", headers={"Origin": "https://giamsatgiaothong.pages.dev"})
            self.assertEqual(r_pre.status_code, 204)
            self.assertEqual(r_pre.headers.get("Access-Control-Allow-Origin"), "https://giamsatgiaothong.pages.dev")

            r_bad = client.get("/api/auth/status", headers={"Origin": "https://evil.example.com"})
            self.assertNotIn("Access-Control-Allow-Origin", r_bad.headers)

    def test_03_cloudflare_pages_static_build_is_clean_and_self_contained(self):
        with tempfile.TemporaryDirectory(prefix="cf_dist_") as out_td:
            out_dir = Path(out_td) / "dist"
            summary = build_cloudflare_pages(out_dir)
            self.assertGreater(summary["index_bytes"], 20000)
            self.assertGreater(summary["admin_bytes"], 20000)
            self.assertGreaterEqual(summary["static_files"], 1)
            for rel in ("index.html", "admin/index.html", "config.js", "_headers", "static/demo-illustration.svg"):
                self.assertTrue((out_dir / rel).is_file(), f"Missing {rel}")
            for html_rel in ("index.html", "admin/index.html"):
                text = (out_dir / html_rel).read_text(encoding="utf-8")
                self.assertNotIn("{{", text)
                self.assertNotIn("{%", text)
                self.assertNotIn("127.0.0.1", text)
                self.assertNotIn("trycloudflare.com", text)
                self.assertIn('/config.js', text)
                self.assertIn('/api/auth/status', text)


if __name__ == "__main__":
    unittest.main()
