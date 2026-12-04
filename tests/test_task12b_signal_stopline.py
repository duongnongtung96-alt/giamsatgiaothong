"""Task 12B mandatory unit & integration tests: Traffic Signal ROI & Stop-Line Detection."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from unittest.mock import patch

import cv2
import numpy as np

from _test_support import app_module as runtime
from source.camera_config_service import validate_camera_geometry_payload
from source.media_analysis import (
    _evaluate_stop_line_candidate,
    draw_geometry_overlay,
    estimate_upload_context,
)
from source.stop_line_geometry import StopLineStabilizer, extract_stop_line_candidates


class _Tensor:
    def __init__(self, values):
        self._values = list(values)

    def tolist(self):
        return list(self._values)


class _Box:
    def __init__(self, cls_id: int, xyxy, conf: float = 0.90):
        self.cls = [cls_id]
        self.xyxy = [_Tensor(xyxy)]
        self.conf = [conf]


class _Result:
    def __init__(self, boxes, names=None, masks=None):
        self.boxes = boxes
        self.names = names or {0: "car", 1: "motorcycle"}
        self.masks = masks


def _write_scene_video(
    path: Path,
    *,
    width: int = 640,
    height: int = 360,
    frames: int = 16,
    stop_line_y: float | None = 0.78,
    crosswalk_y_range: tuple[float, float] | None = None,
    lane_lines_x: tuple[float, ...] = (0.30, 0.70),
) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (width, height))
    assert writer.isOpened(), "Could not create synthetic Task 12B video"
    try:
        for idx in range(frames):
            frame = np.full((height, width, 3), 65, dtype=np.uint8)
            frame[2:5, 2:5] = min(255, idx * 14)
            for xr in lane_lines_x:
                x = round(width * xr)
                cv2.line(frame, (x, round(height * 0.22)), (x, round(height * 0.95)), (230, 230, 230), 2)
            if crosswalk_y_range is not None:
                y_top = round(height * crosswalk_y_range[0])
                y_bot = round(height * crosswalk_y_range[1])
                for stripe_i in range(6):
                    sx1 = round(width * (0.28 + stripe_i * 0.075))
                    sx2 = round(width * (0.32 + stripe_i * 0.075))
                    cv2.rectangle(frame, (sx1, y_top), (sx2, y_bot), (245, 245, 245), -1)
            if stop_line_y is not None:
                sy = round(height * stop_line_y)
                cv2.line(frame, (round(width * 0.28), sy), (round(width * 0.72), sy), (250, 250, 250), 4)
            writer.write(frame)
    finally:
        writer.release()


class _FixedSignalDetector:
    """Emits configurable per-frame signal boxes (normalized xyxy, class_name, conf)."""

    def __init__(self, schedule_fn):
        self.schedule_fn = schedule_fn
        self.names = {0: "red", 1: "yellow", 2: "green"}
        self.name_to_id = {"red": 0, "yellow": 1, "green": 2}

    def predict(self, source, **kwargs):
        h, w = source.shape[:2]
        frame_idx = round(float(source[2:5, 2:5, 0].mean()) / 14)
        items = self.schedule_fn(frame_idx)
        boxes = [
            _Box(
                self.name_to_id.get(cls_name, 0),
                (x1 * w, y1 * h, x2 * w, y2 * h),
                conf=conf,
            )
            for (x1, y1, x2, y2, cls_name, conf) in items
        ]
        return [_Result(boxes, names=self.names)]


class _MovingUpVehicleDetector:
    """Emits 10 clean upward-moving vehicles so Task 12A primary corridor validates."""

    def __init__(self, *, count: int = 10, moving: bool = True):
        self.count = count
        self.moving = moving

    def predict(self, source, **kwargs):
        h, w = source.shape[:2]
        fi = round(float(source[2:5, 2:5, 0].mean()) / 14)
        boxes = []
        for idx in range(self.count):
            cx = 0.34 + (idx % 5) * 0.075
            if self.moving:
                start_f = (idx // 5) * 4
                local = fi - start_f
                if not (0 <= local <= 8):
                    continue
                cy = 0.88 - local * 0.075
            else:
                cy = 0.80 - (idx // 5) * 0.08
            boxes.append(_Box(1, ((cx - 0.025) * w, (cy - 0.05) * h, (cx + 0.025) * w, (cy + 0.05) * h), conf=0.90))
        return [_Result(boxes)]


class _FakeYoloDDetector:
    def __init__(self, polygon_fn):
        self.polygon_fn = polygon_fn

    def predict(self, source, **kwargs):
        h, w = source.shape[:2]
        fi = round(float(source[2:5, 2:5, 0].mean()) / 14)
        polys, confs = self.polygon_fn(fi, w, h)
        if not polys:
            return [SimpleNamespace(masks=None, boxes=None)]
        masks = SimpleNamespace(xy=[np.asarray(p, dtype=np.float32) for p in polys], data=None)
        boxes = SimpleNamespace(conf=confs)
        return [SimpleNamespace(masks=masks, boxes=boxes)]


class Task12BSignalStopLineTests(unittest.TestCase):
    def test_01_stable_multi_frame_signal_detection_validates_with_per_frame_dedup(self):
        # Two overlapping sub-boxes on the same stationary pole per frame (like cctv_6s_h264.mp4)
        # must deduplicate per frame so position_stability remains ~1.0 and signal_roi validates.
        def sched(fi):
            return [
                (0.87, 0.16, 0.90, 0.28, "red", 0.50),
                (0.87, 0.21, 0.90, 0.31, "red", 0.46),
            ]

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "stable_sig.mp4"
            _write_scene_video(vp, frames=16)
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=4, moving=False),
                conf=0.35,
                imgsz=640,
                signal_detector=_FixedSignalDetector(sched),
            )
        self.assertEqual(ctx.geometry_status["signal_roi"], "validated")
        self.assertIsNotNone(ctx.signal_roi)
        self.assertEqual(len(ctx.signal_clusters), 1)
        sig = ctx.signal_clusters[0]
        self.assertEqual(sig["signal_cluster_id"], "signal_01")
        self.assertEqual(sig["geometry_status"], "validated")
        self.assertGreaterEqual(sig["position_stability"], 0.95)
        self.assertEqual(sig["observed_states"], ["red"])

    def test_02_single_frame_noise_signal_is_rejected_and_status_is_unknown(self):
        # Single-frame detection on sky/logo must be rejected -> signal_roi=None, status=unknown.
        def sched(fi):
            if fi == 3:
                return [(0.75, 0.02, 0.85, 0.12, "green", 0.55)]
            return []

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "noise_sig.mp4"
            _write_scene_video(vp, frames=16)
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=4, moving=False),
                conf=0.35,
                imgsz=640,
                signal_detector=_FixedSignalDetector(sched),
            )
        self.assertIsNone(ctx.signal_roi)
        self.assertEqual(ctx.geometry_status["signal_roi"], "unknown")
        self.assertEqual(ctx.geometry_confidence["signal_roi"], 0.0)
        self.assertEqual(ctx.signal_candidates, ())
        self.assertEqual(ctx.signal_clusters[0]["geometry_status"], "rejected")
        self.assertIn("insufficient_temporal_support", ctx.signal_clusters[0]["rejection_reasons"])

    def test_03_two_distinct_signal_clusters_are_preserved_separately(self):
        # Two physically separated traffic lights (left x=0.15, right x=0.82) must NOT merge.
        def sched(fi):
            out = [(0.80, 0.12, 0.86, 0.28, "red", 0.92)]
            if fi % 2 == 0:
                out.append((0.14, 0.14, 0.20, 0.28, "green", 0.78))
            return out

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "two_sigs.mp4"
            _write_scene_video(vp, frames=16)
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=4, moving=False),
                conf=0.35,
                imgsz=640,
                signal_detector=_FixedSignalDetector(sched),
            )
        valid = [s for s in ctx.signal_clusters if s["geometry_status"] != "rejected"]
        self.assertEqual(len(valid), 2)
        ids = {s["signal_cluster_id"] for s in valid}
        self.assertEqual(ids, {"signal_01", "signal_02"})
        states = {tuple(s["observed_states"]) for s in valid}
        self.assertIn(("red",), states)
        self.assertIn(("green",), states)

    def test_04_signal_roi_validates_independently_of_lane_roi(self):
        # Stopped vehicles -> lane_roi=None, allowed_direction=None, yet stable signal_roi validates independently!
        def sched(fi):
            return [(0.84, 0.08, 0.91, 0.28, "red", 0.88)]

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "indep_sig.mp4"
            _write_scene_video(vp, frames=16)
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=4, moving=False),
                conf=0.35,
                imgsz=640,
                signal_detector=_FixedSignalDetector(sched),
            )
        self.assertIsNone(ctx.lane_roi)
        self.assertEqual(ctx.geometry_status["lane_roi"], "unknown")
        self.assertEqual(ctx.geometry_status["signal_roi"], "validated")
        self.assertIsNotNone(ctx.signal_roi)
        self.assertEqual(ctx.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(ctx.is_violation_ready)

    def test_05_insufficient_signal_data_stays_unknown_without_guessing_color(self):
        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "no_sig.mp4"
            _write_scene_video(vp, frames=12)
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=4, moving=False),
                conf=0.35,
                imgsz=640,
                signal_detector=_FixedSignalDetector(lambda fi: []),
            )
        self.assertIsNone(ctx.signal_roi)
        self.assertEqual(ctx.geometry_status["signal_roi"], "unknown")
        self.assertEqual(ctx.signal_clusters, ())

    def test_06_real_stop_line_detected_and_validated_with_full_metadata(self):
        def sched(fi):
            return [(0.48, 0.06, 0.54, 0.22, "red", 0.90)]

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "real_stopline.mp4"
            _write_scene_video(vp, frames=16, stop_line_y=0.72, crosswalk_y_range=None)
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=10, moving=True),
                conf=0.35,
                imgsz=640,
                signal_detector=_FixedSignalDetector(sched),
            )
        self.assertEqual(ctx.geometry_status["stop_line"], "validated")
        self.assertIsNotNone(ctx.stop_line)
        top = ctx.geometry_candidates["stop_line"][0]
        for key in (
            "stop_line_id",
            "endpoints_px",
            "orientation",
            "orientation_deg",
            "position_relative_to_corridor",
            "detection_method",
            "frame_support",
            "temporal_consistency",
            "crosswalk_likelihood",
            "confidence",
            "geometry_status",
        ):
            self.assertIn(key, top)
        self.assertEqual(top["geometry_status"], "validated")
        self.assertEqual(top["orientation"], "horizontal")
        self.assertLess(top["crosswalk_likelihood"], 0.35)

    def test_07_crosswalk_is_not_misclassified_as_stop_line_while_nearby_solid_stop_line_survives(self):
        # Crosswalk at y=[0.48, 0.62], solid white stop-line upstream at y=0.74.
        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "cw_and_sl.mp4"
            _write_scene_video(vp, frames=16, stop_line_y=0.74, crosswalk_y_range=(0.48, 0.62))
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=10, moving=True),
                conf=0.35,
                imgsz=640,
            )
        self.assertIsNotNone(ctx.stop_line)
        # Validated stop line must be near y=0.74 (266px), NOT inside the crosswalk band [173..223px].
        mid_y = (ctx.stop_line[1] + ctx.stop_line[3]) / 2.0 / 360.0
        self.assertAlmostEqual(mid_y, 0.74, delta=0.04)
        # Crosswalk-only scene must NOT validate a stop-line.
        with tempfile.TemporaryDirectory() as d:
            vp2 = Path(d) / "cw_only.mp4"
            _write_scene_video(vp2, frames=16, stop_line_y=None, crosswalk_y_range=(0.55, 0.72))
            ctx2 = estimate_upload_context(
                vp2,
                _MovingUpVehicleDetector(count=10, moving=True),
                conf=0.35,
                imgsz=640,
            )
        self.assertIsNone(ctx2.stop_line)
        self.assertNotEqual(ctx2.geometry_status["stop_line"], "validated")

    def test_08_lane_marking_parallel_to_travel_direction_is_rejected(self):
        lane = {"coordinates": [0.30, 0.25, 0.70, 0.25, 0.70, 0.90, 0.30, 0.90]}
        vertical_lane_divider = _evaluate_stop_line_candidate(
            [0.50, 0.30, 0.50, 0.85],
            source="opencv_hough",
            support_frames=16,
            sampled_frames=16,
            direction="up",
            lane_candidate=lane,
            target_tracks=[],
            all_tracks=[],
            road_y_min=0.22,
            crossing_clusters=[],
            cross_corridor=None,
        )
        self.assertIn("parallel_or_oblique_to_direction", vertical_lane_divider["rejection_reasons"])
        self.assertEqual(vertical_lane_divider["line_classification"], "lane_marking")
        self.assertEqual(vertical_lane_divider["geometry_status"], "rejected")
        self.assertFalse(vertical_lane_divider["sufficient_geometry_support"])

    def test_09_noisy_yolo_d_masks_are_rejected_by_geometry_and_stabilizer(self):
        # 1) Giant blob covering >20% of frame is rejected by extract_stop_line_candidates.
        giant_poly = np.array([[50, 50], [580, 50], [580, 320], [50, 320]], dtype=np.float32)
        giant_res = SimpleNamespace(masks=SimpleNamespace(xy=[giant_poly], data=None), boxes=SimpleNamespace(conf=[0.95]))
        self.assertEqual(extract_stop_line_candidates(giant_res, (360, 640, 3)), ())

        # 2) Jumping unstable YOLO-D masks reset stabilizer and fail to validate.
        stab = StopLineStabilizer(min_support=3, min_confidence=0.35)
        for fi, y in enumerate((120, 220, 140, 260)):
            poly = np.array([[150, y], [450, y], [450, y + 10], [150, y + 10]], dtype=np.float32)
            res = SimpleNamespace(masks=SimpleNamespace(xy=[poly], data=None), boxes=SimpleNamespace(conf=[0.80]))
            geom = stab.update(extract_stop_line_candidates(res, (360, 640, 3), frame_index=fi))
        self.assertIsNotNone(geom)
        self.assertNotEqual(geom.status, "validated")

    def test_10_hough_fallback_works_when_yolo_d_fails_or_is_noisy(self):
        # YOLO-D emits low-confidence sky line -> must be rejected and Hough fallback succeeds.
        def bad_yolod(fi, w, h):
            poly = [[0.20 * w, 0.05 * h], [0.60 * w, 0.05 * h], [0.60 * w, 0.07 * h], [0.20 * w, 0.07 * h]]
            return [poly], [0.05]

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "hough_fallback.mp4"
            _write_scene_video(vp, frames=16, stop_line_y=0.72, crosswalk_y_range=None)
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=10, moving=True),
                conf=0.35,
                imgsz=640,
                stop_line_detector=_FakeYoloDDetector(bad_yolod),
            )
        self.assertTrue(ctx.confidence_breakdown["stop_line"]["hough_fallback_used"])
        self.assertEqual(ctx.confidence_breakdown["stop_line"]["active_source"], "opencv_hough")
        self.assertIsNotNone(ctx.stop_line)
        self.assertEqual(ctx.geometry_status["stop_line"], "validated")

    def test_11_wrong_direction_or_oblique_stop_line_is_rejected(self):
        lane = {"coordinates": [0.25, 0.25, 0.75, 0.25, 0.75, 0.90, 0.25, 0.90]}
        oblique = _evaluate_stop_line_candidate(
            [0.35, 0.35, 0.55, 0.85],
            source="opencv_hough",
            support_frames=14,
            sampled_frames=16,
            direction="up",
            lane_candidate=lane,
            target_tracks=[],
            all_tracks=[],
            road_y_min=0.22,
            crossing_clusters=[],
            cross_corridor=None,
        )
        self.assertIn("parallel_or_oblique_to_direction", oblique["rejection_reasons"])
        self.assertEqual(oblique["geometry_status"], "rejected")
        self.assertFalse(oblique["sufficient_geometry_support"])

    def test_12_insufficient_geometry_data_stays_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "empty.mp4"
            _write_scene_video(vp, frames=10, stop_line_y=None, crosswalk_y_range=None, lane_lines_x=())
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=0, moving=False),
                conf=0.35,
                imgsz=640,
                signal_detector=_FixedSignalDetector(lambda fi: []),
            )
        self.assertEqual(ctx.decision_state, "INSUFFICIENT_DATA")
        self.assertFalse(ctx.is_violation_ready)
        self.assertIsNone(ctx.signal_roi)
        self.assertIsNone(ctx.stop_line)
        self.assertIsNone(ctx.lane_roi)

    def test_13_task12a_direction_and_lane_do_not_regress_and_overlay_renders(self):
        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "task12a_preserve.mp4"
            _write_scene_video(vp, frames=16, stop_line_y=0.72, crosswalk_y_range=(0.45, 0.58))
            ctx = estimate_upload_context(
                vp,
                _MovingUpVehicleDetector(count=10, moving=True),
                conf=0.35,
                imgsz=640,
                signal_detector=_FixedSignalDetector(lambda fi: [(0.48, 0.06, 0.54, 0.22, "red", 0.90)]),
            )
        self.assertEqual(ctx.allowed_direction, "up")
        self.assertEqual(ctx.geometry_status["allowed_direction"], "validated")
        self.assertEqual(ctx.geometry_status["lane_roi"], "validated")
        self.assertIsNotNone(ctx.direction_vector)
        payload = ctx.as_dict()
        json.dumps(payload)
        self.assertIn("signal_clusters", payload)
        self.assertIn("roi_definitions", payload)
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        rendered = draw_geometry_overlay(frame, ctx, frame_index=5)
        self.assertEqual(rendered.shape, frame.shape)
        self.assertGreater(int(rendered.sum()), 0)

    def test_14_upload_and_live_camera_config_isolation_preserved(self):
        payload = {
            "signal_roi": [500, 20, 560, 120],
            "stop_line": [120, 280, 520, 280],
            "lane_roi": [120, 140, 520, 140, 560, 350, 80, 350],
            "allowed_direction": "up",
            "direction_vector": [320, 300, 320, 180],
            "vehicle_detection_roi": [60, 100, 580, 355],
            "reference_width": 640,
            "reference_height": 360,
            "location": "Live Intersection 12B",
        }
        validated = validate_camera_geometry_payload("cam_live_12b", payload)
        self.assertEqual(validated["signal_roi"], [500, 20, 560, 120])
        self.assertEqual(
            [validated["stop_line_x1"], validated["stop_line_y1"], validated["stop_line_x2"], validated["stop_line_y2"]],
            [120, 280, 520, 280],
        )

        with tempfile.TemporaryDirectory() as d:
            db_path = Path(d) / "cam_test_12b.db"
            vp = Path(d) / "upload_12b.mp4"
            _write_scene_video(vp, frames=12, stop_line_y=0.72)
            with patch.object(runtime, "DB_PATH", db_path):
                runtime.LIVE_CAMERA_RUNTIME_MANAGER.reset_all()
                runtime.UPLOAD_JOB_CONTEXTS.clear()
                runtime.initialize_evidence_db()
                runtime.create_admin_account("admin_12b", "AdminPass12B!")
                runtime.app.config["TESTING"] = True
                client = runtime.app.test_client()
                res_login = client.post("/api/login", json={"username": "admin_12b", "password": "AdminPass12B!"})
                self.assertEqual(res_login.status_code, 200)
                res_create = client.post("/api/camera-zones", json={"camera_id": "cam_live_12b", **payload})
                self.assertEqual(res_create.status_code, 201)
                # Running upload AutoGeometry must NEVER overwrite or mutate live camera config.
                ctx = estimate_upload_context(
                    vp,
                    _MovingUpVehicleDetector(count=10, moving=True),
                    conf=0.35,
                    imgsz=640,
                    signal_detector=_FixedSignalDetector(lambda fi: [(0.48, 0.06, 0.54, 0.22, "red", 0.90)]),
                )
                res_get = client.get("/api/camera-zones/cam_live_12b")
                self.assertEqual(res_get.status_code, 200)
                loaded = res_get.get_json()["zone"]
            self.assertEqual(loaded["signal_roi"], [500, 20, 560, 120])
            self.assertEqual(loaded["stop_line"], [120, 280, 520, 280])
            self.assertNotEqual(list(ctx.signal_roi), loaded["signal_roi"])


if __name__ == "__main__":
    unittest.main()
