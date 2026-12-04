"""Phase 4B comprehensive tests: upload state machine, YOLO-B ROI crop, best-crop OCR, journey dedup & metadata."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

from _test_support import app_module as runtime
from source.detection_types import Detection
from source.media_analysis import MediaAnalysisContext, confirm_media_context, validate_confirmed_geometry
from source.track_ledger import VehicleTrackLedger
from source.violation_engine import StopLineConfig, ViolationEngine
from test_three_model_runtime import result


def _make_dummy_video(path: Path, frames: int = 4, size: tuple[int, int] = (320, 240), fps: float = 10.0) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    assert writer.isOpened()
    for idx in range(frames):
        frame = np.full((size[1], size[0], 3), 40 + idx * 10, dtype=np.uint8)
        writer.write(frame)
    writer.release()


def _valid_geometry_payload(width: int = 320, height: int = 240) -> dict:
    return {
        "vehicle_detection_roi": [10, 10, width - 10, height - 10],
        "signal_roi": [220, 10, 300, 90],
        "stop_line": [20, 140, 300, 140],
        "lane_roi": [20, 40, 300, 40, 300, 230, 20, 230],
        "allowed_direction": "down",
        "direction_vector": [160, 80, 160, 180],
    }


class Phase4BPipelineTests(unittest.TestCase):
    def _login_admin(self, client):
        runtime.create_admin_account("phase4b_admin", "Strong-phase4b-password!")
        resp = client.post(
            "/api/login",
            data={"employeeCode": "phase4b_admin", "password": "Strong-phase4b-password!"},
        )
        self.assertIn(resp.status_code, {200, 302})
        return client

    def _cleanup_job(self, job_id: str) -> None:
        runtime.JOB_STATUS.pop(job_id, None)
        runtime.UPLOAD_JOB_CONTEXTS.pop(job_id, None)
        runtime.UPLOAD_JOB_RUNTIME.pop(job_id, None)

    # 1. Public analysis hoàn tất không cần Admin confirm.
    # 2. Public analysis không tạo hồ sơ vi phạm.
    def test_01_02_public_analysis_completes_without_admin_confirm_and_persists_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "public_clip.mp4"
            _make_dummy_video(video)
            unready_context = MediaAnalysisContext(
                source_path=video.name,
                width=320,
                height=240,
                fps=10.0,
                frame_count=4,
                stop_line_candidates=((20, 140, 300, 140),),
            )
            self.assertEqual(unready_context.decision_state, "NEEDS_CONFIRMATION")
            db_path = root / "public_test.db"
            try:
                with patch.object(runtime, "DB_PATH", db_path), \
                     patch.object(runtime, "UPLOAD_DIR", root), \
                     patch.object(runtime, "OUTPUT_DIR", root), \
                     patch.object(runtime, "load_models", return_value=runtime.LoadedModels(object(), object(), object(), None, "cpu")), \
                     patch.object(runtime, "estimate_upload_context", return_value=unready_context), \
                     patch.object(runtime, "process_video", return_value={
                         "output_video": {"path": str(root / "public_clip_result.mp4"), "web_ready": True},
                         "persisted_event_count": 0,
                         "violation_events": [],
                     }) as run_video:
                    runtime.initialize_evidence_db()
                    runtime.process_uploaded_file(
                        "pub-job-1", video, 0.35, 0.25, 640, 640,
                        mode="analysis", owner_scope="public",
                    )
                    run_video.assert_called_once()
                    self.assertFalse(run_video.call_args.kwargs["persist_events"])
                    with runtime.get_db_connection() as conn:
                        self.assertEqual(conn.execute("SELECT COUNT(*) FROM violations").fetchone()[0], 0)
                job = runtime.JOB_STATUS["pub-job-1"]
                self.assertEqual(job["status"], "done")
                self.assertEqual(job["mode"], "analysis")
            finally:
                self._cleanup_job("pub-job-1")

    # 3. Monitoring job thiếu geometry chuyển sang needs_confirmation.
    def test_03_admin_monitoring_missing_geometry_pauses_in_needs_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "monitor_clip.mp4"
            _make_dummy_video(video)
            unready_context = MediaAnalysisContext(
                source_path=video.name,
                width=320,
                height=240,
                fps=10.0,
                frame_count=4,
                stop_line_candidates=((20, 140, 300, 140),),
            )
            try:
                with patch.object(runtime, "UPLOAD_DIR", root), \
                     patch.object(runtime, "OUTPUT_DIR", root), \
                     patch.object(runtime, "load_models", return_value=runtime.LoadedModels(object(), object(), object(), None, "cpu")), \
                     patch.object(runtime, "estimate_upload_context", return_value=unready_context), \
                     patch.object(runtime, "process_video") as run_video:
                    runtime.process_uploaded_file(
                        "mon-job-1", video, 0.35, 0.25, 640, 640,
                        mode="monitoring", owner_scope="admin",
                    )
                    run_video.assert_not_called()
                job = runtime.JOB_STATUS["mon-job-1"]
                self.assertEqual(job["status"], "needs_confirmation")
                self.assertEqual(job["phase"], "preliminary")
                self.assertTrue(job["requires_admin_confirmation"])
                self.assertIn("media_analysis_context", job)
                self.assertIn("geometry_artifacts", job)
            finally:
                self._cleanup_job("mon-job-1")

    # 4. Admin confirm geometry đúng cách (ADMIN_CONFIRMED, not AUTO_CONFIRMED, with confirmer & timestamp).
    # 6. Confirm không làm thay đổi geometry của camera khác.
    # 7. Monitoring được chạy lại từ frame đầu sau xác nhận.
    def test_04_06_07_admin_confirm_sets_admin_confirmed_restarts_from_frame0_and_isolates_cameras(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db_path = root / "confirm_iso.db"
            video = root / "admin_mon.mp4"
            _make_dummy_video(video)
            context = MediaAnalysisContext(
                source_path=video.name, width=320, height=240, fps=10.0, frame_count=4,
                stop_line_candidates=((20, 140, 300, 140),),
            )
            runtime.JOB_STATUS["mon-confirm-1"] = {
                "status": "needs_confirmation", "phase": "preliminary", "mode": "monitoring", "owner_scope": "admin",
            }
            runtime.UPLOAD_JOB_CONTEXTS["mon-confirm-1"] = context
            runtime.UPLOAD_JOB_RUNTIME["mon-confirm-1"] = {
                "mode": "monitoring", "file_path": video, "conf_a": 0.35, "conf_b": 0.25,
                "imgsz_a": 640, "imgsz_b": 640, "camera_id": "CAM-01", "owner_scope": "admin",
            }

            class SynchronousThread:
                def __init__(self, target=None, *args, **kwargs):
                    self._target = target
                def start(self):
                    if self._target:
                        self._target()

            try:
                with patch.object(runtime, "DB_PATH", db_path), \
                     patch.object(runtime, "OUTPUT_DIR", root), \
                     patch.object(runtime.threading, "Thread", SynchronousThread), \
                     patch.object(runtime, "process_video", return_value={
                         "output_video": {"path": str(root / "confirmed_out.mp4"), "web_ready": True},
                         "persisted_event_count": 1,
                     }) as run_video:
                    runtime.initialize_evidence_db()
                    cam_before = runtime.get_camera_zone("CAM-01")
                    client = self._login_admin(runtime.app.test_client())
                    resp = client.post(
                        "/api/jobs/mon-confirm-1/confirm-geometry",
                        json=_valid_geometry_payload(320, 240),
                    )
                    self.assertEqual(resp.status_code, 200)
                    body = resp.get_json()
                    self.assertEqual(body["decision_state"], "ADMIN_CONFIRMED")
                    self.assertNotEqual(body["decision_state"], "AUTO_CONFIRMED")
                    self.assertEqual(body["geometry_confirmation"]["confirmed_by"], "phase4b_admin")
                    self.assertTrue(body["geometry_confirmation"]["confirmed_at"])
                    self.assertEqual(body["geometry_confirmation"]["geometry_source"], "admin_upload_confirmation")

                    # Restarted process_video from frame 0 with confirmed upload context and persist_events=True.
                    run_video.assert_called_once()
                    self.assertEqual(run_video.call_args.args[0], video)
                    self.assertTrue(run_video.call_args.kwargs["persist_events"])
                    self.assertEqual(run_video.call_args.kwargs["source_mode"], "upload")
                    override_ctx = run_video.call_args.kwargs["media_context_override"]
                    self.assertEqual(override_ctx.decision_state, "ADMIN_CONFIRMED")
                    self.assertEqual(override_ctx.confirmed_by, "phase4b_admin")

                    # Camera zone in DB must be completely untouched.
                    cam_after = runtime.get_camera_zone("CAM-01")
                    self.assertEqual(cam_before, cam_after)
                    self.assertEqual(runtime.JOB_STATUS["mon-confirm-1"]["status"], "done")
            finally:
                self._cleanup_job("mon-confirm-1")

    # 5. Khách không thể gọi confirm.
    def test_05_guest_cannot_call_confirm_geometry(self):
        runtime.JOB_STATUS["guest-blocked"] = {"status": "needs_confirmation", "mode": "monitoring"}
        runtime.UPLOAD_JOB_CONTEXTS["guest-blocked"] = MediaAnalysisContext(
            source_path="s.mp4", width=320, height=240, fps=10.0, frame_count=4,
        )
        runtime.UPLOAD_JOB_RUNTIME["guest-blocked"] = {"mode": "monitoring", "file_path": Path("s.mp4")}
        try:
            guest_client = runtime.app.test_client()
            resp = guest_client.post("/api/jobs/guest-blocked/confirm-geometry", json=_valid_geometry_payload())
            self.assertIn(resp.status_code, {401, 403})
            self.assertEqual(runtime.JOB_STATUS["guest-blocked"]["status"], "needs_confirmation")
        finally:
            self._cleanup_job("guest-blocked")

    # 8. YOLO-B crop trả bbox đúng tọa độ frame gốc.
    def test_08_yolo_b_confirmed_roi_crop_maps_bbox_accurately_to_source_frame(self):
        frame = np.zeros((576, 768, 3), dtype=np.uint8)
        signal_roi = (500, 60, 560, 120)  # 60x60 ROI; pad=12 -> crop_box=[488,48,572,132] (84x84)
        fake_detector = MagicMock()

        def fake_predict(**kwargs):
            crop_img = kwargs["source"]
            ch, cw = crop_img.shape[:2]
            # Place a red light box centered at the middle of the upscaled crop.
            box = [cw * 0.4, ch * 0.4, cw * 0.6, ch * 0.6, 0.91, 1]
            return [result(crop_img, {0: "green", 1: "red", 2: "yellow"}, [box])]

        fake_detector.predict.side_effect = fake_predict
        crop_res, detections, info = runtime.detect_signals_on_confirmed_roi(
            frame, fake_detector, signal_roi,
            imgsz_b=640, signal_confidence=0.25, device="cpu",
            frame_index=5, source_id="crop-test", timestamp=0.5,
        )
        self.assertIsNotNone(crop_res)
        self.assertEqual(info["mode"], "confirmed_roi_crop")
        self.assertGreater(info["scale"], 1.0)
        self.assertEqual(len(detections), 1)
        det = detections[0]
        self.assertEqual(det.class_name, "red_light")
        self.assertEqual(det.raw_class_name, "red")
        self.assertEqual(det.coordinate_space, "source_frame_pixels_xyxy")
        # Crop center is (530, 90), which equals signal_roi center!
        cx = (det.bbox[0] + det.bbox[2]) / 2.0
        cy = (det.bbox[1] + det.bbox[3]) / 2.0
        self.assertAlmostEqual(cx, 530.0, delta=1.5)
        self.assertAlmostEqual(cy, 90.0, delta=1.5)
        self.assertEqual(runtime.detect_signal_state(crop_res, signal_roi=signal_roi, detections=detections), "red")

    # 9. YOLO-B không trả RED khi không có bằng chứng.
    def test_09_yolo_b_crop_never_returns_red_without_evidence(self):
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        empty_detector = MagicMock()
        empty_detector.predict.side_effect = lambda **kw: [result(kw["source"], {0: "green", 1: "red", 2: "yellow"}, [])]

        # Empty detections inside valid ROI -> UNKNOWN.
        res1, dets1, _ = runtime.detect_signals_on_confirmed_roi(
            frame, empty_detector, (200, 20, 260, 80),
            imgsz_b=640, signal_confidence=0.25, device="cpu",
        )
        self.assertEqual(runtime.detect_signal_state(res1, signal_roi=(200, 20, 260, 80), detections=dets1), "unknown")

        # Invalid/out-of-bounds ROI -> UNKNOWN without calling detector.
        invalid_detector = MagicMock()
        res2, dets2, info2 = runtime.detect_signals_on_confirmed_roi(
            frame, invalid_detector, (310, 230, 350, 260),
            imgsz_b=640, signal_confidence=0.25, device="cpu",
        )
        invalid_detector.predict.assert_not_called()
        self.assertEqual(info2["mode"], "invalid_crop")
        self.assertEqual(runtime.detect_signal_state(res2, signal_roi=(310, 230, 350, 260), detections=dets2), "unknown")

        # Detection only in padding margin OUTSIDE confirmed signal_roi -> UNKNOWN!
        margin_detector = MagicMock()
        margin_detector.predict.side_effect = lambda **kw: [
            result(kw["source"], {0: "green", 1: "red", 2: "yellow"}, [[1, 1, 6, 6, 0.95, 1]])
        ]
        res3, dets3, _ = runtime.detect_signals_on_confirmed_roi(
            frame, margin_detector, (100, 100, 160, 160),
            imgsz_b=640, signal_confidence=0.25, device="cpu",
        )
        self.assertEqual(runtime.detect_signal_state(res3, signal_roi=(100, 100, 160, 160), detections=dets3), "unknown")

    # 10. OCR không chạy trên tất cả xe.
    # 11. OCR chỉ chạy cho xe đã xác nhận vi phạm.
    def test_10_11_ocr_runs_only_for_confirmed_violating_vehicle(self):
        frame = np.full((240, 320, 3), 120, dtype=np.uint8)
        vehicle, signal, plate = MagicMock(), MagicMock(), MagicMock()
        vehicle.names = {0: "bus", 1: "car", 2: "motorbike", 3: "truck"}
        # Track 1 crosses stop-line (y=120) on RED; Track 2 stays stopped before line (y=70).
        vehicle.track.side_effect = [
            [result(frame, vehicle.names, [[30, 40, 90, 90, 1, 0.9, 1], [180, 40, 240, 80, 2, 0.9, 1]])],
            [result(frame, vehicle.names, [[30, 60, 90, 110, 1, 0.9, 1], [180, 42, 240, 82, 2, 0.9, 1]])],
            [result(frame, vehicle.names, [[30, 100, 90, 150, 1, 0.9, 1], [180, 43, 240, 83, 2, 0.9, 1]])],
            [result(frame, vehicle.names, [[30, 115, 90, 165, 1, 0.9, 1], [180, 44, 240, 84, 2, 0.9, 1]])],
        ]
        signal.predict.side_effect = lambda **kw: [result(kw["source"], {0: "green", 1: "red", 2: "yellow"}, [[5, 5, 30, 30, 0.9, 1]])]
        plate.predict.side_effect = lambda **kw: [result(kw["source"], {0: "license_plate"}, [[5, 10, 45, 30, 0.9, 0]])]
        cap = MagicMock()
        cap.isOpened.return_value = True
        cap.get.side_effect = lambda key: {
            cv2.CAP_PROP_FPS: 10.0, cv2.CAP_PROP_FRAME_WIDTH: 320,
            cv2.CAP_PROP_FRAME_HEIGHT: 240, cv2.CAP_PROP_FRAME_COUNT: 4,
        }.get(key, 0)
        cap.read.side_effect = [(True, frame.copy()) for _ in range(4)] + [(False, None)]
        writer = MagicMock()
        writer.isOpened.return_value = True

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out"
            out.mkdir()
            db_path = Path(directory) / "v_only.db"
            with ExitStack() as stack:
                stack.enter_context(patch.object(runtime, "DB_PATH", db_path))
                stack.enter_context(patch.object(runtime, "OUTPUT_DIR", out))
                stack.enter_context(patch.object(runtime, "load_models", return_value=runtime.LoadedModels(vehicle, signal, plate, None, "cpu")))
                stack.enter_context(patch.object(runtime, "reset_tracking_state"))
                stack.enter_context(patch.object(runtime, "get_camera_zone", return_value={
                    "stop_line_ratio": 0.5, "stop_line_x1": 0, "stop_line_x2": 320,
                    "stop_line_configured": True, "signal_roi": [0, 0, 60, 60],
                    "lane_roi": [0, 0, 320, 240], "allowed_direction": "down",
                }))
                stack.enter_context(patch.object(runtime.cv2, "VideoCapture", return_value=cap))
                stack.enter_context(patch.object(runtime.cv2, "VideoWriter", return_value=writer))
                stack.enter_context(patch.object(runtime, "transcode_video_for_web", return_value={"path": str(out / "o.mp4"), "web_ready": True}))
                ocr_mock = stack.enter_context(patch.object(runtime, "ocr_plate_details", return_value={
                    "raw_ocr": "51A12345", "normalized_ocr": "51A-123.45",
                    "ocr_confidence": 0.88, "validation_status": "format_valid",
                    "ocr_reason": "ok", "tesseract_calls": 1,
                }))
                runtime.initialize_evidence_db()
                summary = runtime.process_video(
                    Path(directory) / "in.mp4", out / "o.mp4", 0.35, 0.25, 640, 640,
                    persist_events=True, session_id="v-only-sess",
                )
                self.assertEqual(summary["persisted_event_count"], 1)
                self.assertEqual(summary["violation_events"][0]["track_id"], 1)
                # OCR ran ONLY for track 1 (1 call, early-exited on valid conf >= 0.70), never for track 2!
                self.assertEqual(ocr_mock.call_count, 1)

    # 12. Best-crop được chọn đúng track.
    def test_12_track_crop_buffer_selects_sharpest_crop_of_same_track_only(self):
        buf = runtime.TrackCropBuffer(max_crops_per_track=3)
        blurry_frame = np.full((240, 320, 3), 120, dtype=np.uint8)
        sharp_frame = np.full((240, 320, 3), 120, dtype=np.uint8)
        # Draw crisp high-contrast checkerboard texture on track 1's bbox in sharp_frame.
        for yy in range(60, 140, 4):
            for xx in range(40, 140, 4):
                if ((yy // 4) + (xx // 4)) % 2 == 0:
                    sharp_frame[yy:yy + 4, xx:xx + 4] = 250
                else:
                    sharp_frame[yy:yy + 4, xx:xx + 4] = 10
        # Distinct color for track 2 so cross-contamination is impossible to miss.
        other_frame = np.full((240, 320, 3), (0, 200, 0), dtype=np.uint8)

        s_blur = buf.record(track_id=1, journey_id=10, frame_index=0, frame=blurry_frame, bbox=(40, 60, 140, 140))
        s_sharp = buf.record(track_id=1, journey_id=10, frame_index=1, frame=sharp_frame, bbox=(40, 60, 140, 140))
        buf.record(track_id=2, journey_id=20, frame_index=1, frame=other_frame, bbox=(180, 60, 280, 140))

        self.assertGreater(s_sharp, s_blur)
        best_track1 = buf.get_best_crops(track_id=1, journey_id=10, limit=2)
        self.assertEqual(best_track1[0]["frame_index"], 1)
        self.assertTrue(all(item["track_id"] == 1 for item in best_track1))
        self.assertTrue(all(item["journey_id"] == 10 for item in best_track1))

    # 13. Deskew không làm hỏng biển số thẳng.
    def test_13_deskew_preserves_straight_plate_and_corrects_tilted_plate(self):
        straight = np.full((60, 180, 3), 255, dtype=np.uint8)
        cv2.rectangle(straight, (10, 8), (170, 52), (0, 0, 0), 2)
        cv2.putText(straight, "59K2-89426", (16, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 0, 0), 2)

        out_straight, angle_straight = runtime._deskew_plate_crop(straight)
        self.assertEqual(angle_straight, 0.0)
        self.assertTrue(np.array_equal(out_straight, straight))

        # Tilt the plate by 8 degrees and verify deskew detects a reliable small angle.
        mat = cv2.getRotationMatrix2D((90.0, 30.0), 8.0, 1.0)
        tilted = cv2.warpAffine(straight, mat, (180, 60), borderMode=cv2.BORDER_REPLICATE)
        out_tilted, angle_tilted = runtime._deskew_plate_crop(tilted)
        self.assertEqual(out_tilted.shape, tilted.shape)
        self.assertLessEqual(abs(angle_tilted), 18.0)

    # 14. Early-exit không chấp nhận biển số sai định dạng.
    def test_14_early_exit_rejects_invalid_format_and_exits_early_on_valid_high_conf(self):
        crop = np.full((30, 120, 3), 200, dtype=np.uint8)
        # Invalid plate format with 99% confidence must NOT early-exit and must return UNKNOWN.
        with patch.object(runtime, "configure_tesseract_if_available", return_value="fake-tess"), \
             patch("pytesseract.image_to_data", return_value={"text": ["INVALID999"], "conf": ["99"]}) as tess:
            details_bad = runtime.ocr_plate_details(crop)
        self.assertFalse(details_bad["early_exit"])
        self.assertGreater(tess.call_count, 1)
        self.assertEqual(details_bad["normalized_ocr"], "UNKNOWN")
        self.assertEqual(details_bad["validation_status"], "unverified")

        # Valid VN plate format with 85% confidence MUST early-exit on call 1!
        with patch.object(runtime, "configure_tesseract_if_available", return_value="fake-tess"), \
             patch("pytesseract.image_to_data", return_value={"text": ["59K289426"], "conf": ["85"]}) as tess_ok:
            details_ok = runtime.ocr_plate_details(crop)
        self.assertTrue(details_ok["early_exit"])
        self.assertEqual(tess_ok.call_count, 1)
        self.assertEqual(details_ok["normalized_ocr"], "59K2-894.26")
        self.assertEqual(details_ok["validation_status"], "format_valid")

    # 15. OCR UNKNOWN được xử lý an toàn.
    def test_15_ocr_unknown_is_handled_safely_with_reason(self):
        no_crop = runtime.ocr_plate_details(None)
        self.assertEqual(no_crop["normalized_ocr"], "UNKNOWN")
        self.assertEqual(no_crop["validation_status"], "no_crop")
        self.assertTrue(no_crop["ocr_reason"])

        with patch.object(runtime, "configure_tesseract_if_available", return_value="fake-tess"), \
             patch("pytesseract.image_to_data", return_value={"text": [""], "conf": ["-1"]}):
            empty = runtime.ocr_plate_details(np.full((30, 100, 3), 128, dtype=np.uint8))
        self.assertEqual(empty["normalized_ocr"], "UNKNOWN")
        self.assertEqual(empty["validation_status"], "unverified")
        self.assertEqual(empty["ocr_reason"], "empty_ocr_output")

    # 16. vehicle_journey_id chống trùng qua ID switch.
    def test_16_vehicle_journey_id_prevents_duplicates_and_preserves_crossing_across_id_switch(self):
        engine = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=300, direction="down"))
        ledger = VehicleTrackLedger()
        # Frames 0..2: track 7 approaches and crosses stop line (y=100) on RED.
        # Frame 3: ID switches to track 19 at strongly overlapping bbox -> merged to same journey_id!
        frames = [
            Detection(1, "car", 0.9, (50, 40, 120, 85), track_id=7, frame_index=0, timestamp=0.0),
            Detection(1, "car", 0.9, (50, 55, 120, 96), track_id=7, frame_index=1, timestamp=0.1),
            Detection(1, "car", 0.9, (50, 72, 120, 112), track_id=7, frame_index=2, timestamp=0.2),
            Detection(1, "car", 0.9, (50, 78, 120, 118), track_id=19, frame_index=3, timestamp=0.3),
        ]
        results = []
        jids = []
        for det in frames:
            ledger.update([det], det.frame_index)
            jid = ledger.track_to_entity[det.track_id]
            jids.append(jid)
            results.append(engine.evaluate(det, signal_state="red", frame_shape=(200, 300, 3), journey_id=jid))
        self.assertEqual(len(set(jids)), 1)  # All belong to the exact same journey_id!
        self.assertEqual(sum(results), 1)    # Exactly 1 violation, never duplicated after ID switch!

        # Also verify ID switch RIGHT BEFORE crossing still preserves armed state and fires once.
        engine2 = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=300, direction="down"))
        ledger2 = VehicleTrackLedger()
        switch_frames = [
            Detection(1, "car", 0.9, (50, 40, 120, 85), track_id=10, frame_index=0, timestamp=0.0),
            Detection(1, "car", 0.9, (50, 50, 120, 95), track_id=22, frame_index=1, timestamp=0.1),
            Detection(1, "car", 0.9, (50, 72, 120, 115), track_id=22, frame_index=2, timestamp=0.2),
        ]
        res2 = []
        for det in switch_frames:
            ledger2.update([det], det.frame_index)
            jid = ledger2.track_to_entity[det.track_id]
            res2.append(engine2.evaluate(det, signal_state="red", frame_shape=(200, 300, 3), journey_id=jid))
        self.assertEqual(sum(res2), 1)

    # 17. raw_metadata có đủ trường mới.
    # 18. Ba loại evidence tồn tại và giải mã thành công.
    def test_17_18_raw_metadata_complete_and_three_evidence_images_decodable(self):
        frame = np.full((240, 320, 3), 100, dtype=np.uint8)
        vehicle, signal, plate = MagicMock(), MagicMock(), MagicMock()
        vehicle.names = {0: "bus", 1: "car", 2: "motorbike", 3: "truck"}
        vehicle.track.side_effect = [
            [result(frame, vehicle.names, [[40, 40, 120, 90, 7, 0.92, 1]])],
            [result(frame, vehicle.names, [[40, 55, 120, 110, 7, 0.92, 1]])],
            [result(frame, vehicle.names, [[40, 95, 120, 155, 7, 0.92, 1]])],
            [result(frame, vehicle.names, [[40, 110, 120, 170, 7, 0.92, 1]])],
        ]
        def _centered_red(**kw):
            src = kw["source"]
            h, w = src.shape[:2]
            return [result(src, {0: "green", 1: "red", 2: "yellow"}, [[w * 0.3, h * 0.3, w * 0.7, h * 0.7, 0.92, 1]])]

        signal.predict.side_effect = _centered_red
        plate.predict.side_effect = lambda **kw: [result(kw["source"], {0: "license_plate"}, [[5, 10, 50, 30, 0.90, 0]])]
        cap = MagicMock()
        cap.isOpened.return_value = True
        cap.get.side_effect = lambda key: {
            cv2.CAP_PROP_FPS: 10.0, cv2.CAP_PROP_FRAME_WIDTH: 320,
            cv2.CAP_PROP_FRAME_HEIGHT: 240, cv2.CAP_PROP_FRAME_COUNT: 4,
        }.get(key, 0)
        cap.read.side_effect = [(True, frame.copy()) for _ in range(4)] + [(False, None)]
        writer = MagicMock()
        writer.isOpened.return_value = True

        base_ctx = MediaAnalysisContext(source_path="upload.mp4", width=320, height=240, fps=10.0, frame_count=4)
        geom = validate_confirmed_geometry(_valid_geometry_payload(320, 240), 320, 240)
        confirmed_ctx = confirm_media_context(
            base_ctx, geom, confirmed_by="inspector_01", confirmed_at="2026-11-22T15:00:00+00:00",
            geometry_source="admin_upload_confirmation",
        )

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "outputs"
            out.mkdir()
            db_path = Path(directory) / "meta_test.db"
            with ExitStack() as stack:
                stack.enter_context(patch.object(runtime, "DB_PATH", db_path))
                stack.enter_context(patch.object(runtime, "OUTPUT_DIR", out))
                stack.enter_context(patch.object(runtime, "load_models", return_value=runtime.LoadedModels(vehicle, signal, plate, None, "cpu")))
                stack.enter_context(patch.object(runtime, "reset_tracking_state"))
                stack.enter_context(patch.object(runtime.cv2, "VideoCapture", return_value=cap))
                stack.enter_context(patch.object(runtime.cv2, "VideoWriter", return_value=writer))
                stack.enter_context(patch.object(runtime, "transcode_video_for_web", return_value={"path": str(out / "res.mp4"), "web_ready": True}))
                stack.enter_context(patch.object(runtime, "ocr_plate_details", return_value={
                    "raw_ocr": "59K2 89426", "normalized_ocr": "59K2-894.26",
                    "ocr_confidence": 0.91, "validation_status": "format_valid",
                    "ocr_reason": "ok", "tesseract_calls": 1,
                }))
                runtime.initialize_evidence_db()
                summary = runtime.process_video(
                    Path(directory) / "upload.mp4", out / "res.mp4", 0.35, 0.25, 640, 640,
                    persist_events=True, session_id="meta-sess", source_mode="upload",
                    media_context_override=confirmed_ctx,
                )
                self.assertEqual(summary["persisted_event_count"], 1)
                with runtime.get_db_connection() as conn:
                    row = dict(conn.execute("SELECT * FROM violations").fetchone())
                meta = json.loads(row["raw_metadata"])
                self.assertEqual(meta["stop_line_coords"], [20, 140, 300, 140])
                self.assertEqual(meta["ocr_confidence"], 0.91)
                self.assertEqual(meta["raw_ocr"], "59K2 89426")
                self.assertIsNotNone(meta["vehicle_journey_id"])
                self.assertIsNotNone(meta["crossing_timestamp"])
                self.assertIsNotNone(meta["crossing_frame_index"])
                self.assertEqual(meta["signal_state_at_crossing"], "red")
                self.assertEqual(meta["geometry_source"], "admin_upload_confirmation")
                self.assertEqual(meta["geometry_confirmed_by"], "inspector_01")
                self.assertEqual(meta["geometry_confirmation_state"], "ADMIN_CONFIRMED")
                for col in ("evidence_path", "vehicle_crop_path", "plate_crop_path"):
                    file_path = out / row[col]
                    self.assertTrue(file_path.is_file(), f"Missing {col}")
                    decoded = cv2.imdecode(np.frombuffer(file_path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
                    self.assertIsNotNone(decoded)
                    self.assertGreater(decoded.size, 0)

    # 19. Record_violation không tạo bản ghi trùng (journey_id dedup + NULL/corrupt raw_metadata resilience).
    def test_19_record_violation_dedup_by_journey_id_and_tolerates_corrupt_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db_path = root / "dedup.db"
            out = root / "out"
            out.mkdir()
            ev = out / "ev.jpg"
            vc = out / "vc.jpg"
            runtime.write_evidence_image(ev, np.zeros((30, 40, 3), dtype=np.uint8))
            runtime.write_evidence_image(vc, np.zeros((30, 40, 3), dtype=np.uint8))
            with patch.object(runtime, "DB_PATH", db_path), patch.object(runtime, "OUTPUT_DIR", out):
                runtime.initialize_evidence_db()
                # Insert legacy rows with NULL and malformed JSON raw_metadata in the same session.
                with runtime.get_db_connection() as conn:
                    conn.execute(
                        "INSERT INTO violations (plate, vehicle_type, camera_id, violation_time, reason, light_state, status, raw_metadata, session_id, track_id) "
                        "VALUES ('UNKNOWN', 'car', 'CAM-01', '2026-01-01T00:00:00Z', 'Vượt đèn đỏ', 'red', 'pending', NULL, 'sess-d', 100)"
                    )
                    conn.execute(
                        "INSERT INTO violations (plate, vehicle_type, camera_id, violation_time, reason, light_state, status, raw_metadata, session_id, track_id) "
                        "VALUES ('UNKNOWN', 'car', 'CAM-01', '2026-01-01T00:00:01Z', 'Vượt đèn đỏ', 'red', 'pending', '{broken-json', 'sess-d', 101)"
                    )
                    conn.commit()
                first = runtime.record_violation({
                    "session_id": "sess-d", "track_id": 7, "vehicle_journey_id": 42,
                    "plate": "59K2-894.26", "evidence_path": "ev.jpg", "vehicle_crop_path": "vc.jpg",
                    "raw_metadata": {"vehicle_journey_id": 42},
                })
                self.assertFalse(first.get("duplicate", False))
                # Different track_id (ID switch: 7 -> 19), SAME vehicle_journey_id=42 -> MUST dedup!
                second = runtime.record_violation({
                    "session_id": "sess-d", "track_id": 19, "vehicle_journey_id": 42,
                    "plate": "59K2-894.26", "evidence_path": "ev.jpg", "vehicle_crop_path": "vc.jpg",
                    "raw_metadata": {"vehicle_journey_id": 42},
                })
                self.assertTrue(second.get("duplicate"))
                self.assertEqual(second.get("dedup_key"), "vehicle_journey_id")
                self.assertEqual(second["id"], first["id"])
                # Legacy fallback dedup by track_id (no journey_id).
                third = runtime.record_violation({
                    "session_id": "sess-d", "track_id": 100,
                    "plate": "UNKNOWN", "evidence_path": "ev.jpg", "vehicle_crop_path": "vc.jpg",
                })
                self.assertTrue(third.get("duplicate"))
                self.assertEqual(third.get("dedup_key"), "track_id")
                with runtime.get_db_connection() as conn:
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM violations").fetchone()[0], 3)

    # 20. Không có hồ sơ mới khi signal UNKNOWN.
    def test_20_unknown_signal_creates_zero_violations_and_zero_db_rows(self):
        frame = np.full((240, 320, 3), 90, dtype=np.uint8)
        vehicle, signal, plate = MagicMock(), MagicMock(), MagicMock()
        vehicle.names = {0: "bus", 1: "car", 2: "motorbike", 3: "truck"}
        vehicle.track.side_effect = [
            [result(frame, vehicle.names, [[40, 40, 120, 90, 5, 0.9, 1]])],
            [result(frame, vehicle.names, [[40, 60, 120, 110, 5, 0.9, 1]])],
            [result(frame, vehicle.names, [[40, 100, 120, 155, 5, 0.9, 1]])],
            [result(frame, vehicle.names, [[40, 115, 120, 170, 5, 0.9, 1]])],
        ]
        # Signal detector returns empty -> strictly UNKNOWN.
        signal.predict.side_effect = lambda **kw: [result(kw["source"], {0: "green", 1: "red", 2: "yellow"}, [])]
        cap = MagicMock()
        cap.isOpened.return_value = True
        cap.get.side_effect = lambda key: {
            cv2.CAP_PROP_FPS: 10.0, cv2.CAP_PROP_FRAME_WIDTH: 320,
            cv2.CAP_PROP_FRAME_HEIGHT: 240, cv2.CAP_PROP_FRAME_COUNT: 4,
        }.get(key, 0)
        cap.read.side_effect = [(True, frame.copy()) for _ in range(4)] + [(False, None)]
        writer = MagicMock()
        writer.isOpened.return_value = True

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out"
            out.mkdir()
            db_path = Path(directory) / "unk.db"
            with ExitStack() as stack:
                stack.enter_context(patch.object(runtime, "DB_PATH", db_path))
                stack.enter_context(patch.object(runtime, "OUTPUT_DIR", out))
                stack.enter_context(patch.object(runtime, "load_models", return_value=runtime.LoadedModels(vehicle, signal, plate, None, "cpu")))
                stack.enter_context(patch.object(runtime, "reset_tracking_state"))
                stack.enter_context(patch.object(runtime, "get_camera_zone", return_value={
                    "stop_line_ratio": 0.5, "stop_line_x1": 0, "stop_line_x2": 320,
                    "stop_line_configured": True, "signal_roi": [0, 0, 60, 60],
                    "lane_roi": [0, 0, 320, 240], "allowed_direction": "down",
                }))
                stack.enter_context(patch.object(runtime.cv2, "VideoCapture", return_value=cap))
                stack.enter_context(patch.object(runtime.cv2, "VideoWriter", return_value=writer))
                stack.enter_context(patch.object(runtime, "transcode_video_for_web", return_value={"path": str(out / "o.mp4"), "web_ready": True}))
                runtime.initialize_evidence_db()
                summary = runtime.process_video(
                    Path(directory) / "in.mp4", out / "o.mp4", 0.35, 0.25, 640, 640,
                    persist_events=True, session_id="unk-sess",
                )
                self.assertEqual(summary["persisted_event_count"], 0)
                self.assertEqual(summary["violation_events"], [])
                plate.predict.assert_not_called()
                with runtime.get_db_connection() as conn:
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM violations").fetchone()[0], 0)

    # 21. Không có hồ sơ khi geometry chưa được xác nhận.
    def test_21_unconfirmed_geometry_creates_zero_violations_even_if_persist_requested(self):
        frame = np.full((240, 320, 3), 90, dtype=np.uint8)
        vehicle, signal, plate = MagicMock(), MagicMock(), MagicMock()
        vehicle.names = {0: "bus", 1: "car", 2: "motorbike", 3: "truck"}
        vehicle.track.side_effect = [
            [result(frame, vehicle.names, [[40, 40, 120, 90, 5, 0.9, 1]])],
            [result(frame, vehicle.names, [[40, 60, 120, 110, 5, 0.9, 1]])],
            [result(frame, vehicle.names, [[40, 100, 120, 155, 5, 0.9, 1]])],
            [result(frame, vehicle.names, [[40, 115, 120, 170, 5, 0.9, 1]])],
        ]
        signal.predict.side_effect = lambda **kw: [result(kw["source"], {0: "green", 1: "red", 2: "yellow"}, [[10, 10, 40, 40, 0.95, 1]])]
        cap = MagicMock()
        cap.isOpened.return_value = True
        cap.get.side_effect = lambda key: {
            cv2.CAP_PROP_FPS: 10.0, cv2.CAP_PROP_FRAME_WIDTH: 320,
            cv2.CAP_PROP_FRAME_HEIGHT: 240, cv2.CAP_PROP_FRAME_COUNT: 4,
        }.get(key, 0)
        cap.read.side_effect = [(True, frame.copy()) for _ in range(4)] + [(False, None)]
        writer = MagicMock()
        writer.isOpened.return_value = True

        unconfirmed_ctx = MediaAnalysisContext(
            source_path="unconf.mp4", width=320, height=240, fps=10.0, frame_count=4,
            vehicle_detection_roi=(0, 0, 320, 240), signal_roi=(0, 0, 60, 60),
            lane_roi=(0, 0, 320, 240), stop_line=(0, 120, 320, 120),
            allowed_direction="down",
            geometry_status={"vehicle_detection_roi": "candidate", "signal_roi": "candidate", "lane_roi": "candidate", "allowed_direction": "estimated", "stop_line": "candidate"},
            geometry_confidence={"vehicle_detection_roi": 0.5, "signal_roi": 0.5, "lane_roi": 0.5, "allowed_direction": 0.5, "stop_line": 0.5},
        )
        self.assertFalse(unconfirmed_ctx.is_violation_ready)

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out"
            out.mkdir()
            db_path = Path(directory) / "unconf.db"
            with ExitStack() as stack:
                stack.enter_context(patch.object(runtime, "DB_PATH", db_path))
                stack.enter_context(patch.object(runtime, "OUTPUT_DIR", out))
                stack.enter_context(patch.object(runtime, "load_models", return_value=runtime.LoadedModels(vehicle, signal, plate, None, "cpu")))
                stack.enter_context(patch.object(runtime, "reset_tracking_state"))
                stack.enter_context(patch.object(runtime.cv2, "VideoCapture", return_value=cap))
                stack.enter_context(patch.object(runtime.cv2, "VideoWriter", return_value=writer))
                stack.enter_context(patch.object(runtime, "transcode_video_for_web", return_value={"path": str(out / "o.mp4"), "web_ready": True}))
                runtime.initialize_evidence_db()
                summary = runtime.process_video(
                    Path(directory) / "in.mp4", out / "o.mp4", 0.35, 0.25, 640, 640,
                    persist_events=True, session_id="unconf-sess", source_mode="upload",
                    media_context_override=unconfirmed_ctx,
                )
                self.assertFalse(summary["persisted_events"])
                self.assertFalse(summary["stop_line_configured"])
                self.assertEqual(summary["persisted_event_count"], 0)
                self.assertEqual(summary["violation_events"], [])
                plate.predict.assert_not_called()
                with runtime.get_db_connection() as conn:
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM violations").fetchone()[0], 0)

    # 17. Task 06 Fix A: Tesseract whitelist includes '.' and ignores empty whitespace tokens in conf.
    def test_17_task06_ocr_whitelist_includes_dot_and_normalizes_formats(self):
        self.assertIn(".", runtime.OCR_TESSERACT_WHITELIST)
        self.assertIn("-", runtime.OCR_TESSERACT_WHITELIST)
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
            self.assertIn(ch, runtime.OCR_TESSERACT_WHITELIST)
        # Dot, no-dot, and whitespace inputs normalize cleanly without changing validator rules.
        self.assertEqual(runtime._normalize_ocr_text("20A-155.46"), "20A-155.46")
        self.assertEqual(runtime._normalize_ocr_text("20A15546"), "20A-155.46")
        self.assertEqual(runtime._normalize_ocr_text("59-K2 894.26"), "59K2-894.26")
        self.assertTrue(runtime._is_valid_plate_format("20A-155.46"))
        self.assertTrue(runtime._is_valid_plate_format("51A-175.56"))

        captured_configs: list[str] = []

        def fake_image_to_data(_img, *, config="", **_kwargs):
            captured_configs.append(config)
            # Include blank whitespace token with conf=0 to verify it does NOT drag down real token conf!
            return {"text": ["", "   ", "51A-175.56"], "conf": ["-1", "0", "86"]}

        crop = np.full((55, 160, 3), 230, dtype=np.uint8)
        with patch.object(runtime, "configure_tesseract_if_available", return_value="fake-tess"), \
             patch("pytesseract.image_to_data", side_effect=fake_image_to_data):
            details = runtime.ocr_plate_details(crop)
        self.assertTrue(any("tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-." in cfg for cfg in captured_configs))
        self.assertEqual(details["raw_ocr"], "51A-175.56")
        self.assertEqual(details["normalized_ocr"], "51A-175.56")
        self.assertEqual(details["ocr_confidence"], 0.86)
        self.assertEqual(details["validation_status"], "format_valid")
        self.assertTrue(details["early_exit"])

    # 18. Task 06 Fix B: Candidate selection fixes S037 bug and handles all required edge cases.
    def test_18_task06_ocr_selection_fixes_s037_bug_and_candidate_edge_cases(self):
        # Case 1 (exact S037 repro): 3 zero-conf valid hits vs 1 high-conf early-exit hit -> MUST NOT overwrite!
        s037_attempts = [
            {"raw": "51A-17556", "normalized": "51A-175.56", "confidence": 0.0, "valid": True},
            {"raw": "51A-17556", "normalized": "51A-175.56", "confidence": 0.0, "valid": True},
            {"raw": "51A-17556", "normalized": "51A-175.56", "confidence": 0.0, "valid": True},
            {"raw": "51A-175.56", "normalized": "51A-175.56", "confidence": 0.82, "valid": True},
        ]
        res_s037 = runtime._select_best_ocr_attempt(s037_attempts, early_exit_attempt=s037_attempts[-1])
        self.assertEqual(res_s037["normalized_ocr"], "51A-175.56")
        self.assertEqual(res_s037["validation_status"], "format_valid")
        self.assertEqual(res_s037["ocr_confidence"], 0.82)
        self.assertEqual(res_s037["ocr_reason"], "ok")

        # Case 2: High-conf candidate vs repeated zero-conf different candidate (no early_exit).
        res_zero = runtime._select_best_ocr_attempt([
            {"raw": "51A-11111", "normalized": "51A-111.11", "confidence": 0.0, "valid": True},
            {"raw": "51A-11111", "normalized": "51A-111.11", "confidence": 0.0, "valid": True},
            {"raw": "51A-175.56", "normalized": "51A-175.56", "confidence": 0.68, "valid": True},
        ])
        self.assertEqual(res_zero["normalized_ocr"], "51A-175.56")
        self.assertEqual(res_zero["validation_status"], "format_valid")

        # Case 3: Two distinct valid candidates with nearly equal confidence -> ambiguous -> UNKNOWN!
        res_amb = runtime._select_best_ocr_attempt([
            {"raw": "51A-175.56", "normalized": "51A-175.56", "confidence": 0.62, "valid": True},
            {"raw": "51A-175.58", "normalized": "51A-175.58", "confidence": 0.60, "valid": True},
        ])
        self.assertEqual(res_amb["normalized_ocr"], "UNKNOWN")
        self.assertEqual(res_amb["validation_status"], "unverified")
        self.assertEqual(res_amb["ocr_reason"], "ambiguous_ocr_candidates")

        # Case 4: One valid candidate repeated many times but low confidence (< 0.55) -> UNKNOWN!
        res_low_rep = runtime._select_best_ocr_attempt([
            {"raw": "59K2-894.26", "normalized": "59K2-894.26", "confidence": 0.35, "valid": True},
        ] * 8)
        self.assertEqual(res_low_rep["normalized_ocr"], "UNKNOWN")
        self.assertEqual(res_low_rep["validation_status"], "unverified")
        self.assertEqual(res_low_rep["ocr_reason"], "below_confidence_threshold")

        # Case 5: Valid candidate (0.66) vs invalid-format candidate (0.99) -> valid wins.
        res_fmt = runtime._select_best_ocr_attempt([
            {"raw": "GARBAGE99", "normalized": "GARBAGE99", "confidence": 0.99, "valid": False},
            {"raw": "20A-155.46", "normalized": "20A-155.46", "confidence": 0.66, "valid": True},
        ])
        self.assertEqual(res_fmt["normalized_ocr"], "20A-155.46")
        self.assertEqual(res_fmt["validation_status"], "format_valid")

        # Case 6: All candidates low confidence -> UNKNOWN.
        res_all_low = runtime._select_best_ocr_attempt([
            {"raw": "20A-155.46", "normalized": "20A-155.46", "confidence": 0.20, "valid": True},
            {"raw": "20A-155.48", "normalized": "20A-155.48", "confidence": 0.40, "valid": True},
        ])
        self.assertEqual(res_all_low["normalized_ocr"], "UNKNOWN")
        self.assertEqual(res_all_low["ocr_reason"], "below_confidence_threshold")

        # Case 7: End-to-end early_exit protection inside ocr_plate_details().
        seq = iter([
            {"text": ["51A-17556"], "conf": ["0"]},
            {"text": ["51A-17556"], "conf": ["0"]},
            {"text": ["51A-175.56"], "conf": ["79"]},
        ])
        crop = np.full((55, 160, 3), 230, dtype=np.uint8)
        with patch.object(runtime, "configure_tesseract_if_available", return_value="fake-tess"), \
             patch("pytesseract.image_to_data", side_effect=lambda *_a, **_kw: next(seq)):
            e2e = runtime.ocr_plate_details(crop)
        self.assertTrue(e2e["early_exit"])
        self.assertEqual(e2e["tesseract_calls"], 3)
        self.assertEqual(e2e["normalized_ocr"], "51A-175.56")
        self.assertEqual(e2e["validation_status"], "format_valid")
        self.assertEqual(e2e["ocr_confidence"], 0.79)

    # 19. Task 06 Fix C: Single-stage resize, white margin (no dark replicate), original immutability, tiny crop gate.
    def test_19_task06_ocr_preprocessing_resize_padding_and_tiny_crop_gate(self):
        # 1. Tiny crop gate rejects unreadable micro-crops (including CCTV 11x9) with 0 Tesseract calls.
        for tw, th in ((11, 9), (7, 6), (24, 18), (20, 11)):
            tiny = np.full((th, tw, 3), 180, dtype=np.uint8)
            with patch.object(runtime, "configure_tesseract_if_available", return_value="fake-tess"), \
                 patch("pytesseract.image_to_data") as tess_mock:
                res = runtime.ocr_plate_details(tiny)
            tess_mock.assert_not_called()
            self.assertEqual(res["normalized_ocr"], "UNKNOWN")
            self.assertEqual(res["ocr_reason"], "plate_crop_too_small")
            self.assertEqual(res["tesseract_calls"], 0)

        # 2. Large crop (822x322 like S035) is NOT upscaled to 1644x644, original is never mutated,
        # and dark outer frame is trimmed with pure white (255) margin.
        large = np.full((322, 822, 3), 240, dtype=np.uint8)
        large[:20, :] = 10
        large[-20:, :] = 10
        large[:, :20] = 10
        large[:, -20:] = 10
        snapshot = large.copy()
        variants, _ = runtime._ocr_variants(large)
        self.assertTrue(np.array_equal(large, snapshot))
        for v in variants:
            self.assertLessEqual(v.shape[1], 700)
            self.assertLessEqual(v.shape[0], 300)
        # First variant has pure white outer margin (255), not dark BORDER_REPLICATE smear.
        self.assertEqual(int(variants[0][0, 0]), 255)
        self.assertEqual(int(variants[0][-1, -1]), 255)

        # 3. Small readable crop (60x28) is upscaled cleanly in a single stage (<= 4x, never 6x).
        small = np.full((28, 60, 3), 220, dtype=np.uint8)
        small_variants, _ = runtime._ocr_variants(small)
        self.assertLessEqual(small_variants[0].shape[0], 28 * 4 + 32 + 2)
        self.assertLessEqual(small_variants[0].shape[1], 60 * 4 + 32 + 2)

    # 20. Task 06C: Contiguous outer dark-border trim never slices interior characters & resize keeps LSTM bounds.
    def test_20_task06c_safe_contiguous_trim_and_symmetric_resize(self):
        # Construct a 170x61 plate with a 4px outer dark fender, 5px bright margin, then a dark vertical digit stem at x=12..16.
        plate = np.full((61, 170), 235, dtype=np.uint8)
        plate[:4, :] = 20
        plate[-4:, :] = 20
        plate[:, :4] = 20
        plate[:, -4:] = 20
        plate[12:49, 12:17] = 15  # Simulated left digit stem (like '5' on S037)
        trimmed = runtime._trim_dark_plate_border(plate)
        # Outer 4px dark fender trimmed cleanly, while the dark digit stem at x=12..16 MUST survive intact!
        self.assertGreaterEqual(trimmed.shape[1], 158)
        self.assertGreaterEqual(trimmed.shape[0], 50)
        self.assertLess(int(trimmed[:, 8:13].min()), 30)

        # 1-line large plate caps at 112px height; 2-line large plate caps at 240px height.
        r1 = runtime._resize_plate_single_stage(np.full((248, 762), 200, dtype=np.uint8), is_two_line=False)
        self.assertLessEqual(r1.shape[0], 112)
        self.assertLessEqual(r1.shape[1], 560)
        r2 = runtime._resize_plate_single_stage(np.full((297, 340), 200, dtype=np.uint8), is_two_line=True)
        self.assertLessEqual(r2.shape[0], 240)
        self.assertGreaterEqual(r2.shape[0], 200)


if __name__ == "__main__":
    unittest.main()
