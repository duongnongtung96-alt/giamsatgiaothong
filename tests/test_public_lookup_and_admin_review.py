"""Isolated tests for Fix A (Public Lookup), Fix B (Verify & Cross-Platform Paths), and Fix C (Reject & Dashboard Stats).

Uses only temporary SQLite databases and temporary output directories.
Never touches production database, real violation records, or Modal production.
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import app as app_module


def _write_test_jpeg(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = np.full((64, 96, 3), (40, 120, 200), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buf.tobytes())


class PublicLookupVerifyRejectTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="traffic_fix_abc_")
        self.tmp_root = Path(self._tmp.name)
        self.db_path = self.tmp_root / "test_evidence.db"
        self.out_dir = self.tmp_root / "web_outputs"
        self.up_dir = self.tmp_root / "uploads"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.up_dir.mkdir(parents=True, exist_ok=True)

        self._patches = [
            mock.patch.object(app_module, "DB_PATH", self.db_path),
            mock.patch.object(app_module, "OUTPUT_DIR", self.out_dir),
            mock.patch.object(app_module, "UPLOAD_DIR", self.up_dir),
        ]
        for p in self._patches:
            p.start()
        app_module.initialize_evidence_db()
        app_module.create_admin_account("audit_admin", "Strong-audit-pass!2026")
        app_module.app.config["SESSION_COOKIE_SECURE"] = False

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _insert_raw_violation(
        self,
        *,
        plate: str,
        status: str,
        vehicle_type: str = "car",
        evidence_path: str | None = None,
        vehicle_crop_path: str | None = None,
        plate_crop_path: str | None = None,
        test_only: int = 0,
    ) -> int:
        con = sqlite3.connect(self.db_path)
        try:
            cur = con.execute(
                """
                INSERT INTO violations (
                    plate, vehicle_type, camera_id, location, violation_time,
                    reason, light_state, status, evidence_path, vehicle_crop_path,
                    plate_crop_path, test_only, raw_metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plate,
                    vehicle_type,
                    "CAM-01",
                    "Test Intersection",
                    "2026-12-05T10:00:00+00:00",
                    "Vượt đèn đỏ",
                    "red",
                    status,
                    evidence_path,
                    vehicle_crop_path,
                    plate_crop_path,
                    test_only,
                    '{"internal_secret": "do_not_expose"}',
                ),
            )
            con.commit()
            return int(cur.lastrowid)
        finally:
            con.close()

    def _login_admin(self, client) -> None:
        resp = client.post(
            "/api/login",
            json={"username": "audit_admin", "password": "Strong-audit-pass!2026"},
        )
        self.assertEqual(resp.status_code, 200)

    # ------------------------------------------------------------------
    # FIX A: Public Lookup
    # ------------------------------------------------------------------
    def test_public_lookup_visibility_normalization_and_acl(self) -> None:
        self._insert_raw_violation(plate="12H-019.21", status="pending", evidence_path="evidence/j1/a.jpg")
        self._insert_raw_violation(plate="51A-123.45", status="verified", evidence_path="evidence/j2/a.jpg")
        self._insert_raw_violation(plate="30A-999.99", status="rejected")
        self._insert_raw_violation(plate="29B-111.11", status="deleted")
        self._insert_raw_violation(plate="29C-222.22", status="cancelled")
        self._insert_raw_violation(plate="UNKNOWN", status="pending")

        guest = app_module.app.test_client()

        # Pending & verified visible; lowercase/spaces/no punctuation match
        for query in ("12H-019.21", "12h01921", " 12h 019.21 "):
            r = guest.get(f"/api/violations/search?plate={query}&vehicle_type=all")
            self.assertEqual(r.status_code, 200)
            body = r.get_json()
            self.assertEqual(len(body["violations"]), 1, f"Failed query={query!r}")
            item = body["violations"][0]
            self.assertEqual(item["plate"], "12H-019.21")
            self.assertIsNone(item["evidence_path"])
            self.assertIsNone(item["source_path"])
            self.assertNotIn("internal_secret", item.get("metadata") or {})

        r_ver = guest.get("/api/violations/search?plate=51A-123.45&vehicle_type=all")
        self.assertEqual(r_ver.status_code, 200)
        self.assertEqual(len(r_ver.get_json()["violations"]), 1)

        # Rejected, deleted, cancelled, UNKNOWN, non-existent -> hidden
        for hidden_plate in ("30A-999.99", "29B-111.11", "29C-222.22", "UNKNOWN", "99Z-999.99"):
            r_h = guest.get(f"/api/violations/search?plate={hidden_plate}&vehicle_type=all")
            self.assertEqual(r_h.status_code, 200)
            self.assertEqual(r_h.get_json()["violations"], [], f"Should hide {hidden_plate}")

        # Guest cannot access admin APIs
        self.assertEqual(guest.get("/api/violations").status_code, 403)
        self.assertEqual(guest.get("/api/admin/overview").status_code, 403)

    # ------------------------------------------------------------------
    # FIX B: Verify + Cross-Platform Path Normalization & Traversal Guard
    # ------------------------------------------------------------------
    def test_safe_output_path_normalizes_backslashes_and_blocks_traversal(self) -> None:
        win_rel = r"evidence\job_win\frame_01.jpg"
        posix_rel = "evidence/job_win/frame_01.jpg"
        resolved_win = app_module.safe_output_path(win_rel)
        resolved_posix = app_module.safe_output_path(posix_rel)
        self.assertIsNotNone(resolved_win)
        self.assertEqual(resolved_win, resolved_posix)

        for bad in ("../secret.jpg", r"..\secret.jpg", "evidence/../../etc/passwd", "/etc/passwd", r"C:\Windows\win.ini"):
            self.assertIsNone(app_module.safe_output_path(bad), f"Traversal should be blocked: {bad!r}")

    def test_verify_succeeds_with_windows_backslash_paths_and_blocks_missing_or_duplicate(self) -> None:
        ev_file = self.out_dir / "evidence" / "job_legacy" / "annotated.jpg"
        veh_file = self.out_dir / "evidence" / "job_legacy" / "vehicle.jpg"
        _write_test_jpeg(ev_file)
        _write_test_jpeg(veh_file)

        # Store Windows-style backslash paths in DB (simulating legacy Windows DB on Linux/Modal)
        vid_ok = self._insert_raw_violation(
            plate="12H-019.21",
            status="pending",
            evidence_path=r"evidence\job_legacy\annotated.jpg",
            vehicle_crop_path=r"evidence\job_legacy\vehicle.jpg",
        )
        vid_missing = self._insert_raw_violation(
            plate="30H-892.34",
            status="pending",
            evidence_path=r"evidence\job_missing\annotated.jpg",
            vehicle_crop_path=r"evidence\job_missing\vehicle.jpg",
        )

        # Guest -> 403
        guest = app_module.app.test_client()
        self.assertEqual(
            guest.post(f"/api/admin/violations/{vid_ok}/review", json={"status": "verified"}).status_code,
            403,
        )

        admin = app_module.app.test_client()
        self._login_admin(admin)

        # Invalid status -> 400
        self.assertEqual(
            admin.post(f"/api/admin/violations/{vid_ok}/review", json={"status": "invalid_state"}).status_code,
            400,
        )

        # Missing evidence -> 400 with clear error
        r_miss = admin.post(f"/api/admin/violations/{vid_missing}/review", json={"status": "verified"})
        self.assertEqual(r_miss.status_code, 400)
        self.assertIn("bằng chứng", r_miss.get_json().get("error", "").lower())

        # Valid evidence -> 200 verified
        r_ok = admin.post(f"/api/admin/violations/{vid_ok}/review", json={"status": "verified"})
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.get_json()["status"], "verified")

        # Duplicate verified -> 400 (no duplicate transition)
        r_dup = admin.post(f"/api/admin/violations/{vid_ok}/review", json={"status": "verified"})
        self.assertEqual(r_dup.status_code, 400)

        # Missing evidence record: pending -> rejected works, then rejected -> verified MUST fail (400) & stay rejected
        r_miss_rej = admin.post(f"/api/admin/violations/{vid_missing}/review", json={"status": "rejected"})
        self.assertEqual(r_miss_rej.status_code, 200)
        r_miss_rej_to_ver = admin.post(f"/api/admin/violations/{vid_missing}/review", json={"status": "verified"})
        self.assertEqual(r_miss_rej_to_ver.status_code, 400)
        con = sqlite3.connect(self.db_path)
        try:
            st_after = con.execute("SELECT status FROM violations WHERE id = ?", (vid_ok,)).fetchone()[0]
            st_miss = con.execute("SELECT status FROM violations WHERE id = ?", (vid_missing,)).fetchone()[0]
        finally:
            con.close()
        self.assertEqual(st_after, "verified")
        self.assertEqual(st_miss, "rejected")

    # ------------------------------------------------------------------
    # FIX C: Reject & 4-Card Dashboard Overview Consistency
    # ------------------------------------------------------------------
    def test_reject_updates_status_blocks_duplicates_and_keeps_overview_consistent(self) -> None:
        ev1 = self.out_dir / "evidence" / "j_r1" / "a.jpg"
        v1 = self.out_dir / "evidence" / "j_r1" / "v.jpg"
        _write_test_jpeg(ev1)
        _write_test_jpeg(v1)

        id_p1 = self._insert_raw_violation(
            plate="51A-111.11",
            status="pending",
            evidence_path="evidence/j_r1/a.jpg",
            vehicle_crop_path="evidence/j_r1/v.jpg",
        )
        id_p2 = self._insert_raw_violation(
            plate="51A-222.22",
            status="pending",
            evidence_path="evidence/j_r1/a.jpg",
            vehicle_crop_path="evidence/j_r1/v.jpg",
        )

        admin = app_module.app.test_client()
        self._login_admin(admin)

        # Non-existent ID -> 404
        self.assertEqual(
            admin.post("/api/admin/violations/999999/review", json={"status": "rejected"}).status_code,
            404,
        )

        # Before: real_total=2, pending=2, verified=0, rejected=0
        ov0 = admin.get("/api/admin/overview").get_json()["overview"]
        self.assertEqual((ov0["real_total"], ov0["pending"], ov0["verified"], ov0["rejected"]), (2, 2, 0, 0))

        # pending -> rejected
        r_rej = admin.post(f"/api/admin/violations/{id_p1}/review", json={"status": "rejected"})
        self.assertEqual(r_rej.status_code, 200)
        self.assertEqual(r_rej.get_json()["status"], "rejected")

        # Duplicate rejected -> 400
        r_rej_dup = admin.post(f"/api/admin/violations/{id_p1}/review", json={"status": "rejected"})
        self.assertEqual(r_rej_dup.status_code, 400)

        # After reject: real_total=2, pending=1, verified=0, rejected=1; hidden from public lookup
        ov1 = admin.get("/api/admin/overview").get_json()["overview"]
        self.assertEqual((ov1["real_total"], ov1["pending"], ov1["verified"], ov1["rejected"]), (2, 1, 0, 1))
        self.assertEqual(ov1["pending"] + ov1["verified"] + ov1["rejected"], ov1["real_total"])
        guest = app_module.app.test_client()
        self.assertEqual(guest.get("/api/violations/search?plate=51A-111.11").get_json()["violations"], [])

        # Bidirectional: rejected -> verified (with valid evidence) -> 200 & reappears in public lookup!
        r_rej_to_ver = admin.post(f"/api/admin/violations/{id_p1}/review", json={"status": "verified"})
        self.assertEqual(r_rej_to_ver.status_code, 200)
        self.assertEqual(r_rej_to_ver.get_json()["status"], "verified")
        self.assertEqual(len(guest.get("/api/violations/search?plate=51A-111.11").get_json()["violations"]), 1)
        ov_rv = admin.get("/api/admin/overview").get_json()["overview"]
        self.assertEqual((ov_rv["real_total"], ov_rv["pending"], ov_rv["verified"], ov_rv["rejected"]), (2, 1, 1, 0))

        # Bidirectional: verified -> rejected -> 200 & disappears from public lookup!
        r_ver_to_rej = admin.post(f"/api/admin/violations/{id_p1}/review", json={"status": "rejected"})
        self.assertEqual(r_ver_to_rej.status_code, 200)
        self.assertEqual(r_ver_to_rej.get_json()["status"], "rejected")
        self.assertEqual(guest.get("/api/violations/search?plate=51A-111.11").get_json()["violations"], [])
        ov_vr = admin.get("/api/admin/overview").get_json()["overview"]
        self.assertEqual((ov_vr["real_total"], ov_vr["pending"], ov_vr["verified"], ov_vr["rejected"]), (2, 1, 0, 1))

        # pending -> verified on second record
        r_ver = admin.post(f"/api/admin/violations/{id_p2}/review", json={"status": "verified"})
        self.assertEqual(r_ver.status_code, 200)
        self.assertEqual(len(guest.get("/api/violations/search?plate=51A-222.22").get_json()["violations"]), 1)

        # Final stats: real_total=2, pending=0, verified=1, rejected=1
        ov2 = admin.get("/api/admin/overview").get_json()["overview"]
        self.assertEqual((ov2["real_total"], ov2["pending"], ov2["verified"], ov2["rejected"]), (2, 0, 1, 1))
        self.assertEqual(ov2["pending"] + ov2["verified"] + ov2["rejected"], ov2["real_total"])


if __name__ == "__main__":
    unittest.main()
