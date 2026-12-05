import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from _test_support import app_module
from werkzeug.security import check_password_hash


class AdminAndDemoTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_admin.db"
        self.output_dir = Path(self.temp_dir.name) / "outputs"
        self.output_dir.mkdir()
        self.db_patch = patch.object(app_module, "DB_PATH", self.db_path)
        self.db_patch.start()
        self.output_patch = patch.object(app_module, "OUTPUT_DIR", self.output_dir)
        self.output_patch.start()
        self.demo_patch = patch.dict(os.environ, {"TRAFFIC_AI_DEMO_MODE": "0"}, clear=False)
        self.demo_patch.start()
        app_module.initialize_evidence_db()

    def tearDown(self):
        self.demo_patch.stop()
        self.output_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def make_evidence(self, stem):
        evidence = f"evidence/{stem}.jpg"
        vehicle = f"evidence/{stem}_vehicle.jpg"
        app_module.write_evidence_image(self.output_dir / evidence, np.zeros((24, 48, 3), dtype=np.uint8))
        app_module.write_evidence_image(self.output_dir / vehicle, np.ones((24, 48, 3), dtype=np.uint8))
        return {"evidence_path": evidence, "vehicle_crop_path": vehicle}

    def test_cli_creates_hashed_admin_without_plaintext(self):
        runner = app_module.app.test_cli_runner()
        result = runner.invoke(
            args=["admin-create", "--username", "admin_local"],
            input="Strong-local-password!\nStrong-local-password!\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        account = app_module.get_admin_account("admin_local")
        self.assertIsNotNone(account)
        self.assertNotEqual(account["password_hash"], "Strong-local-password!")
        self.assertTrue(check_password_hash(account["password_hash"], "Strong-local-password!"))

    def test_admin_password_reset_keeps_role_and_active_state(self):
        self.assertTrue(app_module.create_admin_account("reset_admin", "Old-Strong-password!"))
        self.assertTrue(app_module.reset_admin_password("reset_admin", "New-Strong-password-2026!"))
        self.assertTrue(app_module.verify_admin_credentials("reset_admin", "New-Strong-password-2026!"))
        self.assertFalse(app_module.verify_admin_credentials("reset_admin", "Old-Strong-password!"))
        account = app_module.get_admin_account("reset_admin")
        self.assertEqual(account["role"], "admin")
        self.assertEqual(account["is_active"], 1)
        self.assertFalse(app_module.reset_admin_password("missing_admin", "New-Strong-password-2026!"))

    def test_login_wrong_password_logout_and_admin_zone_permission(self):
        self.assertTrue(app_module.create_admin_account("admin_local", "Strong-local-password!"))
        client = app_module.app.test_client()

        wrong = client.post("/api/login", data={"employeeCode": "admin_local", "password": "wrong-password"})
        self.assertEqual(wrong.status_code, 302)
        self.assertIn("admin_login=required", wrong.headers["Location"])
        self.assertIn("auth_error=1", wrong.headers["Location"])
        wrong_page = client.get(wrong.headers["Location"])
        self.assertEqual(wrong_page.status_code, 200)
        wrong_html = wrong_page.get_data(as_text=True)
        self.assertIn('data-admin-login="1"', wrong_html)
        self.assertIn('data-auth-error="1"', wrong_html)
        self.assertIn("Sai tài khoản hoặc mật khẩu Admin.", wrong_html)
        self.assertNotIn("admin_local", wrong_html.split('id="authError"')[1].split("</div>")[0])
        self.assertEqual(client.get("/api/camera-zones/CAM-01").status_code, 403)

        wrong_json = client.post("/api/login", json={"employeeCode": "admin_local", "password": "wrong-password"})
        self.assertEqual(wrong_json.status_code, 401)
        self.assertEqual(wrong_json.get_json().get("error"), "Sai tài khoản hoặc mật khẩu Admin.")

        login = client.post("/api/login", data={"employeeCode": "admin_local", "password": "Strong-local-password!"})
        self.assertEqual(login.status_code, 302)
        self.assertTrue(login.headers["Location"].endswith("/admin"))
        admin_page = client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        admin_html = admin_page.get_data(as_text=True)
        self.assertIn('id="publicHomeLink"', admin_html)
        self.assertIn('href="/api/logout"', admin_html)
        self.assertEqual(client.get("/api/camera-zones/CAM-01").status_code, 200)
        self.assertEqual(client.get("/api/admin/overview").status_code, 200)

        # Authenticated Admin visiting "/" retains links to /admin and logout without exposing ROI editor on "/".
        admin_on_root = client.get("/")
        self.assertEqual(admin_on_root.status_code, 200)
        admin_root_html = admin_on_root.get_data(as_text=True)
        self.assertIn('id="adminDashboardLink"', admin_root_html)
        self.assertIn('href="/admin"', admin_root_html)
        self.assertIn('href="/api/logout"', admin_root_html)
        self.assertNotIn('id="officerLogin"', admin_root_html)
        self.assertNotIn('id="roiCanvas"', admin_root_html)
        self.assertNotIn('Cấu hình vùng giám sát CAM-01', app_module.app.test_client().get("/").get_data(as_text=True))

        logout = client.get("/api/logout")
        self.assertEqual(logout.status_code, 302)
        self.assertEqual(client.get("/admin").status_code, 302)
        self.assertEqual(client.get("/api/camera-zones/CAM-01").status_code, 403)
        self.assertEqual(client.get("/api/admin/overview").status_code, 403)

    def test_live_camera_controls_require_admin_and_validate_source(self):
        client = app_module.app.test_client()
        self.assertEqual(client.post("/api/live-camera/start", json={"source": "webcam"}).status_code, 403)
        self.assertEqual(client.get("/api/live-camera/status").status_code, 403)
        self.assertTrue(app_module.create_admin_account("camera_admin", "Strong-camera-password!"))
        client.post("/api/login", data={"employeeCode": "camera_admin", "password": "Strong-camera-password!"})
        invalid = client.post("/api/live-camera/start", json={"camera_id": "CAM-01", "source": "file:///etc/passwd"})
        self.assertEqual(invalid.status_code, 400)

    def test_permission_matrix_for_customer_and_admin(self):
        self.assertTrue(app_module.create_admin_account("permission_admin", "Strong-permission-password!"))
        customer = app_module.app.test_client()

        self.assertEqual(customer.get("/api/violations/search").status_code, 200)
        public_page = customer.get("/")
        self.assertEqual(public_page.status_code, 200)
        public_html = public_page.get_data(as_text=True)
        # Revised unified layout: lookup, public AI analysis (analysis-only), read-only cameras, guide, and officer login.
        self.assertIn('data-page="lookup"', public_html)
        self.assertIn('data-page="analysis"', public_html)
        self.assertIn('data-page="cameras"', public_html)
        self.assertIn('data-page="guide"', public_html)
        self.assertIn('id="uploadForm"', public_html)
        self.assertIn('id="mediaFile"', public_html)
        self.assertIn('<input type="hidden" name="mode" value="analysis">', public_html)
        self.assertIn('id="officerLogin"', public_html)
        self.assertIn('id="publicCameraEmpty"', public_html)
        self.assertIn("Chưa có dữ liệu camera công cộng", public_html)
        # Admin dashboard, monitoring mode selector, live camera controls, and ROI editor remain hidden on public "/".
        self.assertNotIn('data-page="admin"', public_html)
        self.assertNotIn('id="processingMode"', public_html)
        self.assertNotIn('id="liveStart"', public_html)
        self.assertNotIn('id="roiCanvas"', public_html)
        self.assertNotIn('id="saveZoneButton"', public_html)
        self.assertIn("if (!adminView && id === 'admin') id = 'lookup';", public_html)
        admin_entry = customer.get("/admin")
        self.assertEqual(admin_entry.status_code, 302)
        self.assertIn("admin_login=required", admin_entry.headers["Location"])
        login_page = customer.get(admin_entry.headers["Location"])
        self.assertEqual(login_page.status_code, 200)
        self.assertIn('data-admin-login="1"', login_page.get_data(as_text=True))
        self.assertIn('id="officerLogin"', login_page.get_data(as_text=True))
        self.assertEqual(customer.post("/api/camera-zones/CAM-01", json={"stop_line_ratio": 0.5}).status_code, 403)
        self.assertEqual(customer.post("/api/upload", data={"mode": "monitoring"}).status_code, 403)
        self.assertEqual(customer.post("/api/upload", data={"mode": "analysis"}).status_code, 400)
        self.assertEqual(customer.post("/api/plate-ocr-test", data={}).status_code, 403)
        self.assertEqual(customer.get("/api/jobs/fake-job").status_code, 403)
        self.assertEqual(customer.post("/api/jobs/fake-job/confirm-geometry", json={}).status_code, 403)
        self.assertEqual(customer.post("/api/jobs/fake-job/cancel-geometry", json={}).status_code, 403)
        self.assertEqual(customer.post("/api/violations", json={"plate": "51A-175.56"}).status_code, 403)
        self.assertEqual(customer.delete("/api/admin/violations/1").status_code, 403)
        self.assertEqual(customer.get("/uploads/internal.jpg").status_code, 403)
        self.assertEqual(customer.get("/results/evidence.jpg").status_code, 403)
        self.assertEqual(customer.get("/results/evidence/internal/frame.jpg").status_code, 403)
        self.assertEqual(customer.get("/results/recognition_debug/job1/plate.jpg").status_code, 403)
        self.assertEqual(customer.get("/results/geometry/job1/clip_geometry.json").status_code, 403)

        with customer.session_transaction() as session:
            session["admin_username"] = "permission_admin"
            session["role"] = "customer"
        self.assertEqual(customer.get("/admin").status_code, 403)
        self.assertEqual(customer.get("/api/admin/overview").status_code, 403)

        admin = app_module.app.test_client()
        login = admin.post("/api/login", data={
            "employeeCode": "permission_admin",
            "password": "Strong-permission-password!",
        })
        self.assertEqual(login.status_code, 302)
        self.assertEqual(admin.get("/admin").status_code, 200)

        zone = admin.post("/api/camera-zones/CAM-01", json={
            "stop_line_ratio": 0.5,
            "stop_line_x1": 10,
            "stop_line_x2": 300,
            "stop_line_y1": 200,
            "stop_line_y2": 220,
            "reference_width": 640,
            "reference_height": 480,
            "direction": "down",
        })
        self.assertEqual(zone.status_code, 200)

        created = app_module.record_violation({
            "plate": "51A-175.56",
            "status": "pending",
            **self.make_evidence("review_delete"),
        })
        review = admin.post(
            f"/api/admin/violations/{created['id']}/review",
            json={"status": "verified"},
        )
        self.assertEqual(review.status_code, 200)
        delete = admin.delete(f"/api/admin/violations/{created['id']}")
        self.assertEqual(delete.status_code, 200)

        admin.get("/api/logout")
        self.assertEqual(admin.get("/admin").status_code, 302)
        self.assertEqual(admin.get("/api/admin/overview").status_code, 403)

    def test_business_record_requires_decodable_evidence_and_vehicle_crop(self):
        with self.assertRaisesRegex(ValueError, "thiếu ảnh chứng cứ"):
            app_module.record_violation({"plate": "51A-175.56", "status": "pending"})
        self.assertEqual(app_module.get_admin_violations(10), [])

        self.assertTrue(app_module.create_admin_account("evidence_guard_admin", "Strong-evidence-guard-password!"))
        client = app_module.app.test_client()
        client.post("/api/login", data={"employeeCode": "evidence_guard_admin", "password": "Strong-evidence-guard-password!"})
        response = client.post("/api/violations", json={"plate": "51A-175.56", "status": "pending"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(app_module.get_admin_violations(10), [])

    def test_demo_seed_is_idempotent_visible_only_when_enabled(self):
        with patch.dict(os.environ, {"TRAFFIC_AI_DEMO_MODE": "1"}, clear=False):
            self.assertEqual(app_module.seed_demo_records(), 2)
            self.assertEqual(app_module.seed_demo_records(), 0)
            client = app_module.app.test_client()
            first_response = client.get("/api/violations/search?plate=30H-892.34")
            second_response = client.get("/api/violations/search?plate=29D1-567.89")
            self.assertEqual(first_response.status_code, 200)
            self.assertEqual(second_response.status_code, 200)
            first = first_response.get_json()["violations"]
            second = second_response.get_json()["violations"]
            self.assertEqual(len(first), 1)
            self.assertEqual(len(second), 1)
            self.assertTrue(first[0]["test_only"])
            self.assertEqual(first[0]["status"], "test_pending")
            self.assertEqual(first[0]["plate"], "30H-892.34")
            self.assertEqual(second[0]["plate"], "29D1-567.89")

        with patch.dict(os.environ, {"TRAFFIC_AI_DEMO_MODE": "0"}, clear=False):
            rows = app_module.get_violations_for_plate("30H-892.34")
            self.assertEqual(len(rows), 1)
            self.assertTrue(rows[0]["test_only"])

        with patch.dict(os.environ, {"TRAFFIC_AI_DEMO_MODE": "1"}, clear=False):
            self.assertEqual(app_module.clear_demo_records(), 2)
            self.assertEqual(app_module.get_violations_for_plate("30H-892.34"), [])

    def test_demo_record_cannot_be_verified_as_real_violation(self):
        self.assertTrue(app_module.create_admin_account("demo_reviewer", "Strong-demo-review-password!"))
        app_module.seed_demo_records()
        demo = app_module.get_admin_violations(10)[0]
        self.assertTrue(demo["test_only"])
        client = app_module.app.test_client()
        client.post("/api/login", data={"employeeCode": "demo_reviewer", "password": "Strong-demo-review-password!"})
        response = client.post(
            f"/api/admin/violations/{demo['id']}/review",
            json={"status": "verified"},
        )
        self.assertEqual(response.status_code, 403)

    def test_plate_lookup_accepts_all_required_written_formats(self):
        with patch.dict(os.environ, {"TRAFFIC_AI_DEMO_MODE": "1"}, clear=False):
            app_module.seed_demo_records()
        for plate in ("30H-892.34", "30H89234", "30H 892.34"):
            with self.subTest(plate=plate):
                rows = app_module.get_violations_for_plate(plate)
                self.assertEqual(len(rows), 1)
                self.assertTrue(rows[0]["test_only"])
        for plate in ("29D1-567.89", "29D156789", "29D1 567.89"):
            with self.subTest(plate=plate):
                rows = app_module.get_violations_for_plate(plate)
                self.assertEqual(len(rows), 1)
                self.assertTrue(rows[0]["test_only"])

    def test_public_lookup_exposes_pending_and_verified_hides_rejected_and_exposes_demo_illustration(self):
        pending = app_module.record_violation({"plate": "51A-175.56", "status": "pending", **self.make_evidence("pending")})
        verified = app_module.record_violation({"plate": "51A-175.56", "status": "verified", **self.make_evidence("verified")})
        app_module.record_violation({"plate": "51A-175.56", "status": "rejected", **self.make_evidence("rejected")})

        with patch.dict(os.environ, {"TRAFFIC_AI_DEMO_MODE": "0"}, clear=False):
            public_rows = app_module.get_violations_for_plate("51A17556")
            self.assertEqual([row["id"] for row in public_rows], [verified["id"], pending["id"]])

        with patch.dict(os.environ, {"TRAFFIC_AI_DEMO_MODE": "1"}, clear=False):
            self.assertEqual(app_module.seed_demo_records(), 2)
            demo_rows = app_module.get_violations_for_plate("30H89234")
            self.assertEqual(len(demo_rows), 1)
            self.assertIn("Ngã tư mô phỏng B", demo_rows[0]["location"])
            self.assertEqual(demo_rows[0]["reason"], "Vượt đèn đỏ")
            self.assertEqual(demo_rows[0]["demo_illustration_url"], "/static/demo-illustration.svg")
            self.assertTrue(demo_rows[0]["test_only"])

    def test_public_analysis_has_no_admin_zone_controls(self):
        response = app_module.app.test_client().get("/")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('id="saveZoneButton"', html)
        self.assertNotIn('id="roiCanvas"', html)

    def test_admin_analysis_retains_video_controls(self):
        self.assertTrue(app_module.create_admin_account("admin_local", "Strong-local-password!"))
        client = app_module.app.test_client()
        login = client.post("/api/login", data={"employeeCode": "admin_local", "password": "Strong-local-password!"})
        self.assertEqual(login.status_code, 302)
        html = client.get("/admin").get_data(as_text=True)
        self.assertIn("Hồ sơ vi phạm", html)
        self.assertNotIn("Quản trị hệ thống đồ án", html)
        self.assertNotIn('id="adminDemo"', html)
        admin_section = html.split('id="admin"', 1)[1].split("</section>", 1)[0]
        self.assertEqual(admin_section.count('class="admin-stat"'), 4)
        self.assertIn("Vi phạm thực tế", admin_section)
        self.assertIn("Chờ xác minh", admin_section)
        self.assertIn("Đã xác minh", admin_section)
        self.assertIn("Đã bác bỏ", admin_section)
        self.assertIn('id="adminRejected"', admin_section)
        self.assertNotIn("Hồ sơ mô phỏng", admin_section)
        self.assertEqual(html.count("Trang công khai"), 1)
        self.assertEqual(html.count("Đăng xuất"), 1)
        self.assertNotIn("Trang công khai", admin_section)
        self.assertNotIn("Đăng xuất", admin_section)
        self.assertIn('id="processingMode"', html)
        self.assertIn("video/*", html)
        self.assertIn("recognition-table", html)
        self.assertIn('id="liveStart"', html)
        self.assertIn('value="vehicle_detection_roi"', html)
        self.assertIn("fullscreen-media-button", html)

    def test_task40_admin_overview_excludes_demo_and_counts_real_only(self):
        self.assertTrue(app_module.create_admin_account("admin_t40", "Strong-t40-password!"))
        app_module.seed_demo_records()
        real_pending = app_module.record_violation(
            {"plate": "30A-123.45", "status": "pending", **self.make_evidence("t40_pending")}
        )
        real_verified = app_module.record_violation(
            {"plate": "30A-678.90", "status": "verified", **self.make_evidence("t40_verified")}
        )
        client = app_module.app.test_client()
        login = client.post("/api/login", json={"username": "admin_t40", "password": "Strong-t40-password!"})
        self.assertEqual(login.status_code, 200)

        resp = client.get("/api/admin/overview")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        ov = body["overview"]
        self.assertEqual(ov["real_total"], 2)
        self.assertEqual(ov["total"], 2)
        self.assertEqual(ov["pending"], 1)
        self.assertEqual(ov["verified"], 1)
        returned_ids = {row["id"] for row in body["violations"]}
        self.assertEqual(returned_ids, {real_pending["id"], real_verified["id"]})
        self.assertTrue(all(not row.get("test_only") for row in body["violations"]))
        self.assertTrue(all(row.get("demo_event_code") != "DEMO-29D1-56789" for row in body["violations"]))

    def test_slanted_stop_line_round_trips_both_endpoints(self):
        saved = app_module.save_camera_zone(
            "CAM-SLANTED",
            {
                "stop_line_ratio": 0.5,
                "stop_line_x1": 100,
                "stop_line_y1": 180,
                "stop_line_x2": 500,
                "stop_line_y2": 260,
                "direction": "down",
                "reference_width": 640,
                "reference_height": 480,
            },
        )
        self.assertEqual(saved["stop_line_y1"], 180)
        self.assertEqual(saved["stop_line_y2"], 260)

    def test_public_analysis_session_isolation_whitelist_and_no_db_writes(self):
        import io
        import cv2

        upload_dir = Path(self.temp_dir.name) / "uploads"
        upload_dir.mkdir()
        ok, png_bytes = cv2.imencode(".png", np.zeros((32, 48, 3), dtype=np.uint8))
        self.assertTrue(ok)
        raw_png = png_bytes.tobytes()

        # Prepare internal files that guests must never read.
        for rel in (
            "evidence/internal_session/frame.jpg",
            "recognition_debug/internal_session/plate.jpg",
            "geometry/internal_session/clip_geometry.json",
        ):
            target = self.output_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"internal-secret-artifact")

        captured_calls = []

        def fake_worker(job_id, file_path, conf_a, conf_b, imgsz_a, imgsz_b, mode="analysis", camera_id="CAM-01", owner_scope="admin"):
            captured_calls.append({
                "job_id": job_id,
                "file_path": file_path,
                "mode": mode,
                "camera_id": camera_id,
                "owner_scope": owner_scope,
            })
            result_path = self.output_dir / f"{file_path.stem}_result.png"
            result_path.write_bytes(raw_png)
            app_module._set_job_status(job_id, {
                "status": "done",
                "progress": 100,
                "message": "Xử lý ảnh hoàn tất.",
                "source_url": f"/uploads/{file_path.name}",
                "result_url": f"/results/{result_path.name}",
                "download_url": f"/results/{result_path.name}?download=1",
                "source_filename": file_path.name,
                "result_filename": result_path.name,
                "owner_scope": owner_scope,
                "mode": "analysis" if owner_scope != "admin" else mode,
                "stats": {
                    "width": 48,
                    "height": 32,
                    "fps": "N/A",
                    "total_frames": 1,
                    "detection_counts": {"vehicle": 1, "signal": 1, "plate": 1},
                    "signal_state_counts": {"red": 1},
                    "models": {"mode": "three_models", "roles": {"vehicle_detector": {"checkpoint": "C:/secret/best.pt"}}},
                    "output_video": {"path": str(result_path), "web_ready": True},
                    "geometry_artifacts": {"json": str(self.output_dir / "geometry/internal_session/clip_geometry.json")},
                    "recognition_results": [{
                        "track_id": 7,
                        "vehicle_type": "car",
                        "plate": "30H-892.34",
                        "normalized_ocr": "30H-892.34",
                        "raw_ocr": "RAW-INTERNAL-30H89234",
                        "validation_status": "format_valid",
                        "detection_status": "plate_detected_associated",
                        "plate_detection_confidence": 0.91,
                        "best_plate_crop_path": "recognition_debug/internal_session/plate.jpg",
                        "source_id": "internal_source_id",
                    }],
                },
            })

        class ImmediateThread:
            def __init__(self, target, args=(), daemon=True):
                self._target = target
                self._args = args

            def start(self):
                self._target(*self._args)

        self.assertTrue(app_module.create_admin_account("iso_admin", "Strong-iso-password-2026!"))
        guest_a = app_module.app.test_client()
        guest_b = app_module.app.test_client()
        admin = app_module.app.test_client()
        admin.post("/api/login", data={"employeeCode": "iso_admin", "password": "Strong-iso-password-2026!"})

        with patch.object(app_module, "UPLOAD_DIR", upload_dir), \
             patch.object(app_module, "run_uploaded_job", side_effect=fake_worker), \
             patch.object(app_module.threading, "Thread", ImmediateThread), \
             patch.dict(app_module.JOB_STATUS, {}, clear=True):
            # Guest A tries monitoring -> 403 and no job created.
            blocked_mon = guest_a.post(
                "/api/upload",
                data={"source_file": (io.BytesIO(raw_png), "sample.png"), "mode": "monitoring"},
                content_type="multipart/form-data",
            )
            self.assertEqual(blocked_mon.status_code, 403)
            self.assertEqual(len(captured_calls), 0)
            self.assertEqual(len(app_module.JOB_STATUS), 0)

            # Guest A uploads in analysis mode while attempting to spoof camera_id & persist_events.
            up_a = guest_a.post(
                "/api/upload",
                data={
                    "source_file": (io.BytesIO(raw_png), "guest_a.png"),
                    "mode": "analysis",
                    "camera_id": "CAM-01",
                    "persist_events": "true",
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(up_a.status_code, 200)
            job_a_id = up_a.get_json()["job_id"]
            self.assertEqual(captured_calls[-1]["camera_id"], app_module.PUBLIC_UPLOAD_CAMERA_ID)
            self.assertEqual(captured_calls[-1]["owner_scope"], "public")
            self.assertEqual(captured_calls[-1]["mode"], "analysis")

            # Guest A polls own job and receives strict public whitelist without internal/debug paths.
            poll_a = guest_a.get(f"/api/jobs/{job_a_id}")
            self.assertEqual(poll_a.status_code, 200)
            job_a_json = poll_a.get_json()
            self.assertEqual(job_a_json["status"], "done")
            self.assertNotIn("geometry_artifacts", job_a_json["stats"])
            self.assertNotIn("path", job_a_json["stats"]["output_video"])
            self.assertNotIn("roles", job_a_json["stats"]["models"])
            rec_row = job_a_json["stats"]["recognition_results"][0]
            self.assertEqual(rec_row["plate"], "30H-892.34")
            self.assertNotIn("raw_ocr", rec_row)
            self.assertNotIn("best_plate_crop_path", rec_row)
            self.assertNotIn("source_id", rec_row)

            # Guest A can read own uploaded input & result output.
            with guest_a.get(job_a_json["source_url"]) as resp_src_a:
                self.assertEqual(resp_src_a.status_code, 200)
            with guest_a.get(job_a_json["result_url"]) as resp_res_a:
                self.assertEqual(resp_res_a.status_code, 200)

            # Guest B cannot read Guest A's job, source file, or result file.
            self.assertEqual(guest_b.get(f"/api/jobs/{job_a_id}").status_code, 403)
            self.assertEqual(guest_b.get(job_a_json["source_url"]).status_code, 403)
            self.assertEqual(guest_b.get(job_a_json["result_url"]).status_code, 403)

            # Neither Guest A nor Guest B can read internal evidence, debug crops, geometry, or traversal paths.
            for forbidden_url in (
                "/results/evidence/internal_session/frame.jpg",
                "/results/recognition_debug/internal_session/plate.jpg",
                "/results/geometry/internal_session/clip_geometry.json",
                "/uploads/../app.py",
                "/results/../app.py",
            ):
                self.assertIn(guest_a.get(forbidden_url).status_code, {403, 404})
                self.assertIn(guest_b.get(forbidden_url).status_code, {403, 404})

            # Admin uploads its own monitoring job -> Guest A & Guest B cannot read Admin's job or files; Admin can.
            up_admin = admin.post(
                "/api/upload",
                data={"source_file": (io.BytesIO(raw_png), "admin_clip.png"), "mode": "monitoring", "camera_id": "CAM-01"},
                content_type="multipart/form-data",
            )
            self.assertEqual(up_admin.status_code, 200)
            admin_job_id = up_admin.get_json()["job_id"]
            self.assertEqual(captured_calls[-1]["owner_scope"], "admin")
            self.assertEqual(captured_calls[-1]["camera_id"], "CAM-01")
            admin_poll = admin.get(f"/api/jobs/{admin_job_id}")
            self.assertEqual(admin_poll.status_code, 200)
            admin_job_json = admin_poll.get_json()
            self.assertEqual(admin_job_json["stats"]["recognition_results"][0]["raw_ocr"], "RAW-INTERNAL-30H89234")
            self.assertEqual(guest_a.get(f"/api/jobs/{admin_job_id}").status_code, 403)
            self.assertEqual(guest_a.get(admin_job_json["source_url"]).status_code, 403)
            self.assertEqual(guest_a.get(admin_job_json["result_url"]).status_code, 403)

            # Session job list is capped at MAX_PUBLIC_SESSION_JOBS (10).
            with patch.dict(os.environ, {"TRAFFIC_AI_PUBLIC_UPLOAD_RATE_LIMIT": "50"}, clear=False):
                for index in range(12):
                    resp = guest_b.post(
                        "/api/upload",
                        data={"source_file": (io.BytesIO(raw_png), f"cap_{index}.png"), "mode": "analysis"},
                        content_type="multipart/form-data",
                    )
                    self.assertEqual(resp.status_code, 200)
            with app_module.PUBLIC_UPLOAD_RATE_LOCK:
                app_module.PUBLIC_UPLOAD_RATE_BUCKETS.clear()
            with guest_b.session_transaction() as sess:
                self.assertEqual(len(sess.get("public_job_ids", [])), app_module.MAX_PUBLIC_SESSION_JOBS)

            # No business violations written to DB by public uploads.
            self.assertEqual(app_module.get_admin_violations(50), [])

    def test_public_owner_scope_forces_persist_events_false_in_process_uploaded_file(self):
        import cv2

        video_path = Path(self.temp_dir.name) / "public_clip.mp4"
        writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 5, (64, 48))
        self.assertTrue(writer.isOpened())
        writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
        writer.release()

        from source.media_analysis import MediaAnalysisContext
        confirmed_ctx = MediaAnalysisContext(
            source_path=video_path.name,
            width=64,
            height=48,
            fps=5.0,
            frame_count=1,
            geometry_status={k: "confirmed" for k in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
            geometry_confidence={k: 0.99 for k in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
        )
        fake_models = app_module.LoadedModels(object(), object(), object(), object(), "cpu")
        with patch.object(app_module, "load_models", return_value=fake_models), \
             patch.object(app_module, "estimate_upload_context", return_value=confirmed_ctx), \
             patch.object(app_module, "write_geometry_artifacts", return_value={"status": "skipped"}), \
             patch.object(app_module, "process_video", return_value={"output_video": {"path": str(self.output_dir / "out.mp4"), "web_ready": True}}) as run_video:
            # Even if mode="monitoring" and context is AUTO_CONFIRMED, owner_scope="public" MUST force persist_events=False.
            app_module.process_uploaded_file("pub-persist-guard", video_path, 0.35, 0.25, 640, 640, mode="monitoring", camera_id="CAM-01", owner_scope="public")
            run_video.assert_called_once()
            self.assertFalse(run_video.call_args.kwargs["persist_events"])
            self.assertEqual(run_video.call_args.kwargs["camera_id"], app_module.PUBLIC_UPLOAD_CAMERA_ID)
            self.assertEqual(run_video.call_args.kwargs["source_mode"], "upload")
        app_module.JOB_STATUS.pop("pub-persist-guard", None)
        app_module.UPLOAD_JOB_CONTEXTS.pop("pub-persist-guard", None)
        app_module.UPLOAD_JOB_RUNTIME.pop("pub-persist-guard", None)
        self.assertEqual(app_module.get_admin_violations(50), [])


if __name__ == "__main__":
    unittest.main()
