"""Task 08B controlled AutoGeometry fix tests (P0-1..P0-4, P1, YOLO-D fallback)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

import app as runtime
from source.detection_types import Detection
from source.media_analysis import (
    MediaAnalysisContext,
    _compute_direction_vector_from_tracks,
    _evaluate_stop_line_candidate,
    confirm_media_context,
    estimate_upload_context,
    validate_confirmed_geometry,
)
from source.vehicle_zones import DetectionFilter


class _Box:
    def __init__(self, class_id: int, bbox: tuple[float, float, float, float], conf: float = 0.90):
        self.cls = [class_id]
        self.xyxy = [np.asarray(bbox, dtype=np.float32)]
        self.conf = [conf]


class _Result:
    def __init__(self, boxes, names: dict[int, str] | None = None):
        self.boxes = boxes
        self.names = names or {0: "car", 1: "red_light", 2: "motorbike", 3: "truck"}


def _write_blank_video(path: Path, frames: int = 16, width: int = 640, height: int = 360, stop_line_y: float | None = None) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8, (width, height))
    if not writer.isOpened():
        raise RuntimeError("Could not create test video")
    try:
        for idx in range(frames):
            frame = np.full((height, width, 3), 60, dtype=np.uint8)
            frame[2:5, 2:5] = (idx * 10) % 250
            if stop_line_y is not None:
                y = round(height * stop_line_y)
                cv2.line(frame, (round(width * 0.25), y), (round(width * 0.75), y), (245, 245, 245), 4)
            writer.write(frame)
    finally:
        writer.release()


def _make_track(
    points: list[tuple[float, float]],
    *,
    class_name: str = "car",
    half_w: float = 0.025,
    box_h: float = 0.08,
) -> dict:
    obs = []
    for idx, (cx, by) in enumerate(points):
        obs.append({
            "sample_index": idx,
            "bbox": [cx - half_w, by - box_h, cx + half_w, by],
        })
    return {"class_name": class_name, "observations": obs}


class Task08BAutoGeometryFixTests(unittest.TestCase):
    # ------------------------------------------------------------------
    # P0-1: Decoupled independent evaluation for Signal ROI & Stop-line
    # ------------------------------------------------------------------
    def test_p01_signal_roi_validates_independently_without_lane_roi_but_keeps_needs_confirmation(self):
        class _StoppedTrafficModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                # Stationary cars waiting at red light -> lane_roi remains None.
                return [_Result([
                    _Box(0, (0.28 * w, 0.55 * h, 0.42 * w, 0.78 * h)),
                    _Box(0, (0.52 * w, 0.56 * h, 0.66 * w, 0.79 * h)),
                ])]

        class _SteadyRedSignalModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                return [_Result([_Box(1, (0.58 * w, 0.06 * h, 0.64 * w, 0.22 * h), conf=0.92)])]

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "stationary_red.mp4"
            _write_blank_video(video, frames=16, stop_line_y=0.80)
            ctx = estimate_upload_context(
                video, _StoppedTrafficModel(), conf=0.35, imgsz=640, signal_detector=_SteadyRedSignalModel()
            )

        # Signal ROI validates independently on strong multi-frame/state/spatial evidence,
        # while lane_roi/direction remain unknown and overall decision MUST stay NEEDS_CONFIRMATION.
        self.assertIsNone(ctx.lane_roi)
        self.assertEqual(ctx.geometry_status["signal_roi"], "validated")
        self.assertTrue(ctx.confidence_breakdown["signal_roi"]["independent_validation_used"])
        self.assertEqual(ctx.confidence_breakdown["signal_roi"]["observed_classes"].get("red"), 16)
        self.assertEqual(ctx.geometry_status["stop_line"], "candidate")
        self.assertIsNone(ctx.stop_line)
        self.assertTrue(ctx.stop_line_candidates)
        self.assertEqual(ctx.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(ctx.is_violation_ready)

    def test_p01_competing_signal_clusters_and_implausible_box_are_not_validated(self):
        class _StoppedTrafficModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                return [_Result([
                    _Box(0, (0.25 * w, 0.55 * h, 0.40 * w, 0.80 * h)),
                    _Box(0, (0.55 * w, 0.55 * h, 0.70 * w, 0.80 * h)),
                ])]

        class _AmbiguousTwoSignalModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                # Two distinct equally strong signal clusters (e.g. different intersection arms).
                return [_Result([
                    _Box(1, (0.28 * w, 0.08 * h, 0.34 * w, 0.22 * h), conf=0.90),
                    _Box(1, (0.64 * w, 0.08 * h, 0.70 * w, 0.22 * h), conf=0.90),
                ])]

        class _GiantImplausibleSignalModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                # Giant spurious box on center rider (mirrors giao_thong_nga_tu false candidate).
                return [_Result([
                    _Box(1, (0.35 * w, 0.35 * h, 0.70 * w, 0.96 * h), conf=0.95),
                ])]

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "sig_reject.mp4"
            _write_blank_video(video, frames=16)
            ctx_ambig = estimate_upload_context(
                video, _StoppedTrafficModel(), conf=0.35, imgsz=640, signal_detector=_AmbiguousTwoSignalModel()
            )
            ctx_giant = estimate_upload_context(
                video, _StoppedTrafficModel(), conf=0.35, imgsz=640, signal_detector=_GiantImplausibleSignalModel()
            )

        self.assertNotEqual(ctx_ambig.geometry_status["signal_roi"], "validated")
        self.assertTrue(ctx_ambig.confidence_breakdown["signal_roi"]["ambiguous_competing_clusters"])
        self.assertIsNone(ctx_giant.signal_roi)
        self.assertNotEqual(ctx_giant.geometry_status["signal_roi"], "validated")

    def test_p01_and_h_frame_border_rejected_and_noisy_yolod_never_overrides_hough(self):
        # Frame-border artifact (y=0.999) must be rejected cleanly.
        border = _evaluate_stop_line_candidate(
            [0.20, 0.995, 0.80, 0.995],
            source="yoloD", support_frames=10, sampled_frames=12,
            direction="up", lane_candidate=None, target_tracks=[], all_tracks=[],
            road_y_min=0.25, crossing_clusters=[], cross_corridor=None,
            detector_confidence=0.80,
        )
        self.assertIn("frame_border_edge", border["rejection_reasons"])
        self.assertFalse(border["sufficient_geometry_support"])

        # Noisy YOLO-D (low confidence) must NEVER overwrite good Hough candidate,
        # and Hough candidate without direction stays candidate (not confirmed).
        class _StoppedTrafficModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                return [_Result([_Box(0, (0.30 * w, 0.55 * h, 0.65 * w, 0.82 * h))])]

        class _NoisyYoloD:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                poly = np.asarray(
                    [[0.10 * w, 0.12 * h], [0.40 * w, 0.12 * h], [0.40 * w, 0.15 * h], [0.10 * w, 0.15 * h]],
                    dtype=np.float32,
                )
                return [SimpleNamespace(
                    masks=SimpleNamespace(xy=[poly]),
                    boxes=SimpleNamespace(conf=np.asarray([0.04], dtype=np.float32)),
                )]

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "hough_safe.mp4"
            _write_blank_video(video, frames=16, stop_line_y=0.78)
            ctx = estimate_upload_context(
                video, _StoppedTrafficModel(), conf=0.35, imgsz=640, stop_line_detector=_NoisyYoloD()
            )

        self.assertEqual(ctx.confidence_breakdown["stop_line"]["active_source"], "opencv_hough")
        self.assertTrue(ctx.confidence_breakdown["stop_line"]["hough_fallback_used"])
        self.assertEqual(ctx.geometry_status["stop_line"], "candidate")
        self.assertIsNone(ctx.stop_line)
        self.assertTrue(ctx.stop_line_candidates)
        self.assertAlmostEqual(ctx.stop_line_candidates[0][1], round(0.78 * 360), delta=8)

    # ------------------------------------------------------------------
    # P0-2: Per-corridor direction (isolated denominator + weak stays pending)
    # ------------------------------------------------------------------
    def test_p02_per_corridor_direction_prevents_cross_branch_pollution_and_preserves_secondary(self):
        # Simulate Download.mp4 multi-branch traffic:
        # - Primary corridor (x=0.45..0.62, y=0.90->0.30): 9 tracks moving UP
        # - Secondary cross branch (y=0.22..0.28, x=0.85->0.25): 6 tracks moving LEFT
        # - Weak branch (x=0.85, y=0.50->0.80): 2 tracks moving DOWN
        # Global share of UP is 9/17 = 0.529 < 0.60, yet UP corridor local agreement is 1.0!
        class _MultiBranchModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                idx = round(float(source[2:5, 2:5, 0].mean()) / 10)
                boxes = []
                # 10 UP tracks across two waves so all 10 have >=4 frames inside x=[0.44..0.62]
                up_xs = (0.44, 0.48, 0.52, 0.56, 0.60) if idx < 8 else (0.45, 0.49, 0.53, 0.57, 0.61)
                step = idx if idx < 8 else (idx - 8)
                for cx in up_xs:
                    by = 0.92 - step * 0.055
                    boxes.append(_Box(2, ((cx - 0.02) * w, (by - 0.10) * h, (cx + 0.02) * w, by * h)))
                # 6 LEFT tracks in upper cross-road (separate physical zone y=0.20..0.28, smooth step=0.045)
                left_ys = (0.20, 0.24, 0.28) if idx < 8 else (0.21, 0.25, 0.29)
                for by in left_ys:
                    cx = 0.85 - step * 0.045
                    boxes.append(_Box(0, ((cx - 0.035) * w, (by - 0.06) * h, (cx + 0.035) * w, by * h)))
                # 2 weak DOWN tracks on far right (only in first 4 frames -> pending!)
                if idx < 4:
                    for cx in (0.86, 0.90):
                        by = 0.55 + idx * 0.06
                        boxes.append(_Box(0, ((cx - 0.02) * w, (by - 0.08) * h, (cx + 0.02) * w, by * h)))
                return [_Result(boxes)]

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "multi_branch.mp4"
            _write_blank_video(video, frames=16)
            ctx = estimate_upload_context(video, _MultiBranchModel(), conf=0.35, imgsz=640)

        # Primary UP corridor must be validated with local agreement >= 0.85 and valid direction_vector.
        self.assertEqual(ctx.allowed_direction, "up")
        self.assertEqual(ctx.geometry_status["allowed_direction"], "validated")
        self.assertIsNotNone(ctx.direction_vector)
        self.assertLess(ctx.direction_vector[3], ctx.direction_vector[1])  # moving UP => y2 < y1
        # Secondary LEFT and weak DOWN corridors MUST be preserved without being dropped or auto-confirmed.
        by_dir: dict[str, list[dict]] = {}
        for c in ctx.corridor_directions:
            by_dir.setdefault(c["direction"], []).append(c)
        self.assertIn("up", by_dir)
        self.assertIn("left", by_dir)
        self.assertIn("down", by_dir)
        self.assertEqual(by_dir["up"][0]["status"], "validated")
        self.assertEqual(by_dir["down"][0]["status"], "pending")  # strong UP corridor NEVER confirms weak DOWN!
        self.assertGreaterEqual(sum(c["track_count"] for c in by_dir["left"]), 6)
        self.assertGreaterEqual(by_dir["left"][0]["frame_count"], 4)
        # Still NEEDS_CONFIRMATION because signal_roi & stop_line are absent.
        self.assertEqual(ctx.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(ctx.is_violation_ready)

    def test_p02_chaotic_overlapping_directions_stay_unvalidated(self):
        # Overlapping LEFT and RIGHT traffic in the exact same spatial band must NOT validate.
        class _ChaoticModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                idx = round(float(source[2:5, 2:5, 0].mean()) / 10)
                step = idx if idx < 8 else (idx - 8)
                boxes = []
                for by in (0.55, 0.62, 0.69):
                    cx_l = 0.85 - step * 0.07
                    cx_r = 0.15 + step * 0.07
                    boxes.append(_Box(2, ((cx_l - 0.02) * w, (by - 0.06) * h, (cx_l + 0.02) * w, by * h)))
                    boxes.append(_Box(2, ((cx_r - 0.02) * w, (by - 0.06) * h, (cx_r + 0.02) * w, by * h)))
                return [_Result(boxes)]

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "chaotic.mp4"
            _write_blank_video(video, frames=16)
            ctx = estimate_upload_context(video, _ChaoticModel(), conf=0.35, imgsz=640)

        self.assertIsNone(ctx.allowed_direction)
        self.assertIsNone(ctx.direction_vector)
        self.assertNotEqual(ctx.geometry_status["allowed_direction"], "validated")
        self.assertEqual(ctx.decision_state, "NEEDS_CONFIRMATION")

    # ------------------------------------------------------------------
    # P0-3: direction_vector unit & consistency checks
    # ------------------------------------------------------------------
    def test_p03_direction_vector_valid_all_four_directions_and_rejects_bad_inputs(self):
        direction_paths = {
            "up": [[(0.50 + i * 0.02, 0.85 - s * 0.10) for s in range(5)] for i in range(4)],
            "down": [[(0.50 + i * 0.02, 0.25 + s * 0.10) for s in range(5)] for i in range(4)],
            "left": [[(0.85 - s * 0.10, 0.50 + i * 0.03) for s in range(5)] for i in range(4)],
            "right": [[(0.15 + s * 0.10, 0.50 + i * 0.03) for s in range(5)] for i in range(4)],
        }
        for direction, track_pts in direction_paths.items():
            tracks = [_make_track(pts) for pts in track_pts]
            vec, unit, consistency = _compute_direction_vector_from_tracks(tracks, direction, 640, 360)
            self.assertIsNotNone(vec, f"Expected valid vector for {direction}")
            self.assertIsNotNone(unit)
            self.assertGreaterEqual(consistency, 0.90)
            # Must pass validate_confirmed_geometry's exact coordinate & direction contract!
            validated = validate_confirmed_geometry({
                "vehicle_detection_roi": [10, 10, 630, 350],
                "signal_roi": [500, 10, 600, 100],
                "lane_roi": [100, 100, 500, 100, 500, 320, 100, 320],
                "stop_line": [100, 220, 500, 220] if direction in {"up", "down"} else [320, 100, 320, 320],
                "allowed_direction": direction,
                "direction_vector": list(vec),
            }, 640, 360)
            self.assertEqual(validated["direction_vector"], vec)

        # 1) Zero-displacement / static tracks -> None
        static_tracks = [_make_track([(0.50, 0.60)] * 5) for _ in range(4)]
        self.assertEqual(_compute_direction_vector_from_tracks(static_tracks, "up", 640, 360)[0], None)

        # 2) Insufficient tracks (< 3) -> None
        two_tracks = [_make_track([(0.50, 0.80 - s * 0.10) for s in range(5)]) for _ in range(2)]
        self.assertIsNone(_compute_direction_vector_from_tracks(two_tracks, "up", 640, 360)[0])

        # 3) Noisy zig-zag tracks (low straightness) -> None
        zigzag = [(0.50, 0.70), (0.65, 0.55), (0.35, 0.68), (0.65, 0.52), (0.50, 0.60)]
        noisy_tracks = [_make_track(zigzag) for _ in range(4)]
        self.assertIsNone(_compute_direction_vector_from_tracks(noisy_tracks, "up", 640, 360)[0])

        # 4) Label mismatch -> None
        up_tracks = [_make_track([(0.50, 0.85 - s * 0.10) for s in range(5)]) for _ in range(4)]
        self.assertIsNone(_compute_direction_vector_from_tracks(up_tracks, "down", 640, 360)[0])

    # ------------------------------------------------------------------
    # P0-4 & P1: Upload signal_roi_confirmed gating, edge-vehicle safety, and Live Camera preservation
    # ------------------------------------------------------------------
    def test_p04_and_p1_upload_unconfirmed_disables_signal_roi_confirmed_and_narrow_roi_filter(self):
        # Context has signal_roi='validated' (P0-1) AND a narrow vehicle_detection_roi=[0,0,400,360],
        # yet overall decision_state is NEEDS_CONFIRMATION -> MUST NOT set signal_roi_confirmed=True
        # and MUST NOT drop edge vehicles via unconfirmed vehicle_detection_roi!
        unconfirmed_ctx = MediaAnalysisContext(
            source_path="edge_test.mp4", width=640, height=360, fps=10.0, frame_count=2,
            vehicle_detection_roi=(0, 0, 400, 360),
            signal_roi=(500, 10, 560, 110),
            lane_roi=None,
            stop_line=None,
            allowed_direction=None,
            stop_line_candidates=((100, 280, 380, 280),),
            geometry_status={
                "vehicle_detection_roi": "validated",
                "signal_roi": "validated",  # Independently validated, NOT overall confirmed!
                "lane_roi": "unknown",
                "allowed_direction": "unknown",
                "stop_line": "candidate",
            },
            geometry_confidence={
                "vehicle_detection_roi": 1.0,
                "signal_roi": 0.95,
                "lane_roi": 0.0,
                "allowed_direction": 0.0,
                "stop_line": 0.55,
            },
        )
        self.assertEqual(unconfirmed_ctx.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(unconfirmed_ctx.is_violation_ready)

        confirmed_ctx = confirm_media_context(
            unconfirmed_ctx,
            validate_confirmed_geometry({
                "vehicle_detection_roi": [0, 0, 400, 360],
                "signal_roi": [500, 10, 560, 110],
                "lane_roi": [50, 80, 380, 80, 380, 340, 50, 340],
                "stop_line": [50, 280, 380, 280],
                "allowed_direction": "up",
                "direction_vector": [200, 300, 200, 160],
            }, 640, 360),
            confirmed_by="admin_08b",
        )
        self.assertEqual(confirmed_ctx.decision_state, "ADMIN_CONFIRMED")

        captured: list[dict] = []

        def fake_process_frame(frame, *args, **kwargs):
            captured.append({
                "signal_roi_confirmed": kwargs.get("signal_roi_confirmed"),
                "signal_roi": kwargs.get("signal_roi"),
                "detection_filter": kwargs.get("detection_filter"),
                "stop_line_enabled": kwargs["stop_line_config"].enabled,
            })
            return frame, []

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "sample.mp4"
            _write_blank_video(video, frames=2, width=640, height=360)
            fake_models = runtime.LoadedModels(object(), object(), object(), None, "cpu")
            with patch.object(runtime, "load_models", return_value=fake_models), \
                 patch.object(runtime, "reset_tracking_state"), \
                 patch.object(runtime, "process_traffic_frame", side_effect=fake_process_frame), \
                 patch.object(runtime, "transcode_video_for_web", side_effect=lambda p: {"path": str(p), "web_ready": True, "frames": 2, "width": 640, "height": 360}):
                runtime.process_video(
                    video, Path(directory) / "out_unconf.mp4", 0.35, 0.25, 640, 640,
                    persist_events=False, source_mode="upload", media_context_override=unconfirmed_ctx,
                )
                unconf_call = captured[-1]

                runtime.process_video(
                    video, Path(directory) / "out_conf.mp4", 0.35, 0.25, 640, 640,
                    persist_events=True, source_mode="upload", media_context_override=confirmed_ctx,
                )
                conf_call = captured[-1]

                # Live Camera (source_mode="camera") with Admin-configured zone must remain strictly enforced!
                cam_zone = {
                    "camera_id": "CAM-TEST-08B",
                    "stop_line_ratio": 0.78, "stop_line_x1": 50, "stop_line_x2": 380,
                    "stop_line_y1": 280, "stop_line_y2": 280, "stop_line_configured": True,
                    "direction": "up", "allowed_direction": "up",
                    "signal_roi": [500, 10, 560, 110],
                    "vehicle_detection_roi": [0, 0, 400, 360],
                    "lane_roi": [50, 80, 380, 80, 380, 340, 50, 340],
                    "reference_width": 640, "reference_height": 360,
                }
                with patch.object(runtime, "get_camera_zone", return_value=cam_zone):
                    runtime.process_video(
                        video, Path(directory) / "out_cam.mp4", 0.35, 0.25, 640, 640,
                        persist_events=True, source_mode="camera", camera_id="CAM-TEST-08B",
                    )
                cam_call = captured[-1]

        # 1) Unconfirmed upload: signal_roi_confirmed MUST be False, stop_line disabled,
        # and right-edge vehicle (x=540..620) MUST NOT be dropped by unconfirmed narrow ROI!
        self.assertFalse(unconf_call["signal_roi_confirmed"])
        self.assertIsNone(unconf_call["signal_roi"])
        self.assertFalse(unconf_call["stop_line_enabled"])
        edge_car = Detection(0, "car", 0.90, (540.0, 190.0, 620.0, 310.0), track_id=1)
        unconf_res = unconf_call["detection_filter"].filter([edge_car], (360, 640, 3))
        self.assertEqual(len(unconf_res.kept), 1)
        self.assertEqual(len(unconf_res.rejected), 0)

        # 2) Confirmed upload: signal_roi_confirmed=True, stop_line enabled,
        # and vehicle outside confirmed monitoring region MUST be rejected!
        self.assertTrue(conf_call["signal_roi_confirmed"])
        self.assertEqual(conf_call["signal_roi"], (500, 10, 560, 110))
        self.assertTrue(conf_call["stop_line_enabled"])
        conf_res = conf_call["detection_filter"].filter([edge_car], (360, 640, 3))
        self.assertEqual(len(conf_res.kept), 0)
        self.assertEqual(len(conf_res.rejected), 1)

        # 3) Live Camera Admin config: signal_roi_confirmed=True and ROI filtering strictly preserved!
        self.assertTrue(cam_call["signal_roi_confirmed"])
        self.assertEqual(cam_call["signal_roi"], (500, 10, 560, 110))
        cam_res = cam_call["detection_filter"].filter([edge_car], (360, 640, 3))
        self.assertEqual(len(cam_res.kept), 0)
        self.assertEqual(len(cam_res.rejected), 1)

    def test_p03_json_artifact_and_context_share_direction_vector_and_corridors(self):
        ctx = MediaAnalysisContext(
            source_path="serialize.mp4", width=640, height=360, fps=25.0, frame_count=100,
            direction_vector=(320, 280, 320, 140),
            corridor_directions=({
                "corridor_id": "corridor_up_01", "direction": "up",
                "direction_vector": [320, 280, 320, 140], "confidence": 0.88,
                "track_count": 12, "frame_count": 18, "corridor_agreement": 0.92, "status": "validated",
            },),
        )
        as_json = json.loads(json.dumps(ctx.as_dict()))
        self.assertEqual(as_json["direction_vector"], [320, 280, 320, 140])
        self.assertEqual(as_json["corridor_directions"][0]["status"], "validated")
        self.assertEqual(as_json["corridor_directions"][0]["direction_vector"], [320, 280, 320, 140])


if __name__ == "__main__":
    unittest.main()
