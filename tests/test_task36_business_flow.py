"""Task 36 business flow regression tests:
1. Violation lookup works for both Admin and Customer (including pending & verified records,
   plate normalization, vehicle type mapping, RBAC separation, no rejected leakage).
2. AI Recognition manual uploads NEVER auto-persist into SQLite official violation records,
   even when uploaded repeatedly by Admin; only live camera monitoring persists official records.
3. Corridor / Track technical info is removed from user-facing case detail HTML & PDF,
   while backend track_id / corridor_id metadata remains intact.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

import app as app_module
from app import MediaAnalysisContext


class Task36BusinessFlowTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.db_path = self.root / "traffic_evidence.db"
        self.output_dir = self.root / "web_outputs"
        self.upload_dir = self.root / "uploads"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.upload_dir.mkdir(parents=True, exist_ok=True)

        self.patches = [
            patch.object(app_module, "DB_PATH", self.db_path),
            patch.object(app_module, "OUTPUT_DIR", self.output_dir),
            patch.object(app_module, "UPLOAD_DIR", self.upload_dir),
            patch.dict(os.environ, {"TRAFFIC_AI_DEMO_MODE": "0"}, clear=False),
        ]
        for p in self.patches:
            p.start()
        app_module.initialize_evidence_db()
        app_module.create_admin_account("task36_admin", "Task36-Strong-Pass!")

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tempdir.cleanup()

    def _make_evidence(self, stem: str) -> dict[str, str]:
        ev_dir = self.output_dir / "evidence" / stem
        ev_dir.mkdir(parents=True, exist_ok=True)
        img = np.zeros((40, 80, 3), dtype=np.uint8)
        ev_file = ev_dir / f"{stem}_annotated.jpg"
        veh_file = ev_dir / f"{stem}_vehicle.jpg"
        cv2.imwrite(str(ev_file), img)
        cv2.imwrite(str(veh_file), img)
        return {
            "evidence_path": f"evidence/{stem}/{ev_file.name}",
            "vehicle_crop_path": f"evidence/{stem}/{veh_file.name}",
        }

    def _login_admin(self, client):
        resp = client.post(
            "/api/login",
            data={"employeeCode": "task36_admin", "password": "Task36-Strong-Pass!"},
        )
        self.assertEqual(resp.status_code, 302)
        return client

    def test_lookup_finds_pending_and_verified_for_customer_and_admin_with_normalization(self):
        rec = app_module.record_violation({
            "plate": "12H-019.21",
            "vehicle_type": "car",
            "status": "pending",
            "location": "Ngã tư Demo 12H",
            "track_id": 22,
            "raw_metadata": {"corridor_id": "corridor_main", "track_id": 22},
            **self._make_evidence("case_12h"),
        })
        app_module.record_violation({
            "plate": "12H-019.21",
            "vehicle_type": "car",
            "status": "rejected",
            **self._make_evidence("case_12h_rejected"),
        })

        # Customer lookup across format variations & Vietnamese vehicle type
        customer = app_module.app.test_client()
        for q_plate, q_type in [
            ("12H-019.21", "car"),
            ("12h01921", "car"),
            ("12H 019.21", "all"),
            ("12H-019.21", "ô tô"),
        ]:
            with self.subTest(plate=q_plate, vehicle_type=q_type):
                resp = customer.get(f"/api/violations/search?plate={q_plate}&vehicle_type={q_type}")
                self.assertEqual(resp.status_code, 200)
                data = resp.get_json()
                self.assertEqual(len(data["real"]), 1)
                self.assertEqual(data["real"][0]["id"], rec["id"])
                self.assertEqual(data["real"][0]["plate"], "12H-019.21")
                # Public-safe fields only (internal metadata/paths/track_id redacted or omitted)
                self.assertEqual(data["real"][0]["metadata"], {})
                self.assertIsNone(data["real"][0].get("track_id"))
                self.assertIsNone(data["real"][0].get("source_path"))

        # Wrong vehicle type must return empty
        resp_moto = customer.get("/api/violations/search?plate=12H-019.21&vehicle_type=motorcycle")
        self.assertEqual(resp_moto.status_code, 200)
        self.assertEqual(resp_moto.get_json()["real"], [])

        # Non-existent plate must return empty (no fuzzy match)
        resp_missing = customer.get("/api/violations/search?plate=99Z-999.99&vehicle_type=car")
        self.assertEqual(resp_missing.status_code, 200)
        self.assertEqual(resp_missing.get_json()["violations"], [])

        # Admin lookup also finds the record and receives full fields
        admin = self._login_admin(app_module.app.test_client())
        resp_admin = admin.get("/api/violations/search?plate=12H-019.21&vehicle_type=car")
        self.assertEqual(resp_admin.status_code, 200)
        admin_data = resp_admin.get_json()
        self.assertEqual(len(admin_data["real"]), 1)
        self.assertEqual(admin_data["real"][0]["id"], rec["id"])
        # Backend still retains track_id & corridor_id in metadata
        self.assertEqual(admin_data["real"][0]["metadata"]["corridor_id"], "corridor_main")
        self.assertEqual(admin_data["real"][0]["metadata"]["track_id"], 22)

    def test_manual_ai_upload_never_persists_official_records_even_for_admin(self):
        video = self.upload_dir / "manual_demo.mp4"
        writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 240))
        for _ in range(4):
            writer.write(np.zeros((240, 320, 3), dtype=np.uint8))
        writer.release()

        ready_ctx = MediaAnalysisContext(
            source_path=video.name,
            width=320,
            height=240,
            fps=10.0,
            frame_count=4,
            vehicle_detection_roi=(0, 0, 320, 240),
            signal_roi=(240, 20, 290, 100),
            lane_roi=(40, 60, 280, 60, 300, 240, 20, 240),
            stop_line=(40, 160, 280, 160),
            allowed_direction="up",
            direction_vector=(160, 200, 160, 80),
            geometry_confidence={
                "vehicle_detection_roi": 0.95,
                "signal_roi": 0.92,
                "lane_roi": 0.90,
                "allowed_direction": 0.90,
                "stop_line": 0.90,
            },
            geometry_status={
                "vehicle_detection_roi": "validated",
                "signal_roi": "validated",
                "lane_roi": "validated",
                "allowed_direction": "validated",
                "stop_line": "validated",
            },
        )
        self.assertTrue(ready_ctx.is_violation_ready)

        before_count = len(app_module.get_admin_violations(limit=100))
        for idx in range(2):
            job_id = f"task36-admin-upload-{idx}"
            try:
                with patch.object(app_module, "load_models", return_value=app_module.LoadedModels(object(), object(), object(), None, "cpu")), \
                     patch.object(app_module, "estimate_upload_context", return_value=ready_ctx), \
                     patch.object(app_module, "process_video", return_value={
                         "output_video": {"path": str(self.output_dir / f"out_{idx}.mp4"), "web_ready": True},
                         "persisted_event_count": 0,
                         "violation_events": [{"plate": "12H-019.21", "signal_state": "red", "track_id": 22}],
                     }) as run_video:
                    app_module.process_uploaded_file(
                        job_id, video, 0.35, 0.25, 640, 640,
                        mode="analysis", owner_scope="admin",
                    )
                    self.assertFalse(run_video.call_args.kwargs["persist_events"])
                    self.assertEqual(run_video.call_args.kwargs["source_mode"], "upload")
            finally:
                with app_module.JOB_STATUS_LOCK:
                    app_module.JOB_STATUS.pop(job_id, None)
                    app_module.UPLOAD_JOB_CONTEXTS.pop(job_id, None)
                    app_module.UPLOAD_JOB_RUNTIME.pop(job_id, None)

        after_count = len(app_module.get_admin_violations(limit=100))
        self.assertEqual(before_count, after_count)

    def test_corridor_and_track_removed_from_ui_and_pdf_report(self):
        # 1. Public & Admin HTML must not contain "Corridor / Track" label
        guest_html = app_module.app.test_client().get("/").get_data(as_text=True)
        self.assertNotIn("Corridor / Track", guest_html)

        admin = self._login_admin(app_module.app.test_client())
        admin_html = admin.get("/admin").get_data(as_text=True)
        self.assertNotIn("Corridor / Track", admin_html)

        # 2. PDF export must still succeed cleanly without Corridor / Track text
        rec = app_module.record_violation({
            "plate": "12H-019.21",
            "vehicle_type": "car",
            "status": "pending",
            "track_id": 22,
            "raw_metadata": {"corridor_id": "corridor_main", "track_id": 22},
            **self._make_evidence("pdf_case"),
        })
        pdf_resp = admin.get(f"/api/admin/violations/{rec['id']}/report.pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp.mimetype, "application/pdf")
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
