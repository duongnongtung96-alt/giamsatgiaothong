"""Task 12C mandatory unit & integration seam tests: Geometry Decision Gate & Pipeline Integration."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

import cv2
import numpy as np

from _test_support import app_module as runtime
from source.detection_types import Detection
from source.media_analysis import (
    MediaAnalysisContext,
    confirm_media_context,
    evaluate_geometry_decision,
)
from source.vehicle_zones import DetectionFilter
from source.violation_engine import StopLineConfig, ViolationEngine


def _make_full_context(
    *,
    status: str = "ready_for_detection_only",
    geometry_source: str = "auto_geometry",
    component_status: str = "validated",
    component_conf: float = 0.92,
    direction_vector: tuple[int, int, int, int] | None = (320, 300, 320, 180),
    allowed_direction: str | None = "up",
    signal_roi: tuple[int, int, int, int] | None = (480, 10, 560, 110),
    stop_line: tuple[int, int, int, int] | None = (120, 260, 520, 260),
    lane_roi: tuple[int, ...] | None = (120, 140, 520, 140, 560, 350, 80, 350),
    vehicle_detection_roi: tuple[int, int, int, int] | None = (60, 100, 580, 355),
    overrides_status: dict[str, str] | None = None,
    overrides_conf: dict[str, float] | None = None,
    confidence_breakdown: dict | None = None,
    corridor_directions: tuple[dict, ...] = (),
    signal_clusters: tuple[dict, ...] = (),
    geometry_candidates: dict | None = None,
    road_y_min_ratio: float | None = 0.35,
) -> MediaAnalysisContext:
    keys = ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")
    statuses = {k: component_status for k in keys}
    confs = {k: component_conf for k in keys}
    if overrides_status:
        statuses.update(overrides_status)
    if overrides_conf:
        confs.update(overrides_conf)
    return MediaAnalysisContext(
        source_path="seam_test.mp4",
        width=640,
        height=360,
        fps=10.0,
        frame_count=4,
        vehicle_detection_roi=vehicle_detection_roi,
        lane_roi=lane_roi,
        signal_roi=signal_roi,
        stop_line=stop_line,
        allowed_direction=allowed_direction,
        direction_vector=direction_vector,
        status=status,
        geometry_source=geometry_source,
        geometry_status=statuses,
        geometry_confidence=confs,
        confidence_breakdown=confidence_breakdown or {},
        corridor_directions=corridor_directions,
        signal_clusters=signal_clusters,
        geometry_candidates=geometry_candidates or {},
        road_y_min_ratio=road_y_min_ratio,
    )


def _write_tiny_video(path: Path, *, width: int = 640, height: int = 360, frames: int = 3) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (width, height))
    assert writer.isOpened(), "Failed to create synthetic video"
    try:
        for idx in range(frames):
            img = np.full((height, width, 3), 40 + idx * 10, dtype=np.uint8)
            writer.write(img)
    finally:
        writer.release()


class _BoxTensor:
    def __init__(self, vals):
        self._vals = list(vals)

    def tolist(self):
        return list(self._vals)


class _FakeBox:
    def __init__(self, cls_id: int, xyxy, conf: float = 0.90):
        self.cls = [cls_id]
        self.xyxy = [_BoxTensor(xyxy)]
        self.conf = [conf]


class _FakePredictResult:
    def __init__(self, boxes, names):
        self.boxes = boxes
        self.names = names
        self.speed = {"preprocess": 0.1, "inference": 0.1, "postprocess": 0.1}


class _StaticVehicleDetector:
    def __init__(self, boxes_per_frame):
        self.names = {0: "car", 1: "motorcycle"}
        self._boxes = boxes_per_frame
        self._call = 0

    def predict(self, **kwargs):
        idx = min(self._call, len(self._boxes) - 1)
        self._call += 1
        return [_FakePredictResult([_FakeBox(cls_id, xyxy, conf) for cls_id, xyxy, conf in self._boxes[idx]], self.names)]


class _StaticSignalDetector:
    def __init__(self, boxes=()):
        self.names = {0: "red", 1: "yellow", 2: "green"}
        self._boxes = list(boxes)

    def predict(self, **kwargs):
        return [_FakePredictResult([_FakeBox(cls_id, xyxy, conf) for cls_id, xyxy, conf in self._boxes], self.names)]


class Task12CGeometryIntegrationTests(unittest.TestCase):
    def test_01_auto_confirmed_with_all_valid_components_enables_gate_and_filters(self):
        ctx = _make_full_context(status="ready_for_detection_only", component_status="validated", component_conf=0.92)
        gate = evaluate_geometry_decision(ctx)
        self.assertEqual(gate.decision_state, "AUTO_CONFIRMED")
        self.assertTrue(gate.geometry_confirmed)
        self.assertEqual(gate.confirmation_source, "auto_geometry")
        self.assertTrue(gate.is_violation_ready)
        self.assertTrue(gate.signal_roi_confirmed)
        self.assertTrue(gate.detection_roi_enforced)
        self.assertTrue(gate.lane_roi_enforced)
        self.assertTrue(gate.stop_line_ready)
        self.assertTrue(gate.direction_ready)
        self.assertEqual(gate.blocking_reasons, ())
        serialized = ctx.as_dict()
        json.dumps(serialized)
        self.assertEqual(serialized["geometry_decision"]["decision_state"], "AUTO_CONFIRMED")

    def test_02_admin_confirmed_with_valid_geometry_enables_gate_distinct_from_auto(self):
        base = _make_full_context(overrides_status={"stop_line": "candidate"}, overrides_conf={"stop_line": 0.55}, stop_line=None)
        self.assertEqual(base.decision_state, "NEEDS_CONFIRMATION")
        approved = confirm_media_context(
            base,
            {
                "vehicle_detection_roi": [60, 100, 580, 355],
                "signal_roi": [480, 10, 560, 110],
                "lane_roi": [120, 140, 520, 140, 560, 350, 80, 350],
                "stop_line": [120, 260, 520, 260],
                "allowed_direction": "up",
                "direction_vector": [320, 300, 320, 180],
            },
            confirmed_by="admin_12c",
            geometry_source="admin_upload_confirmation",
        )
        gate = evaluate_geometry_decision(approved)
        self.assertEqual(gate.decision_state, "ADMIN_CONFIRMED")
        self.assertEqual(gate.confirmation_source, "admin_upload_confirmation")
        self.assertTrue(gate.geometry_confirmed)
        self.assertTrue(gate.is_violation_ready)
        self.assertTrue(gate.signal_roi_confirmed)
        self.assertTrue(gate.detection_roi_enforced)
        self.assertTrue(gate.stop_line_ready)

    def test_03_needs_confirmation_with_validated_signal_roi_blocks_signal_confirmation_and_violation(self):
        ctx = _make_full_context(
            overrides_status={"signal_roi": "validated", "lane_roi": "unknown", "allowed_direction": "candidate", "stop_line": "candidate"},
            overrides_conf={"signal_roi": 0.98, "lane_roi": 0.0, "allowed_direction": 0.0, "stop_line": 0.66},
            lane_roi=None,
            allowed_direction=None,
            direction_vector=None,
            stop_line=None,
        )
        gate = evaluate_geometry_decision(ctx)
        self.assertEqual(gate.decision_state, "NEEDS_CONFIRMATION")
        self.assertEqual(gate.component_statuses["signal_roi"], "validated")
        self.assertFalse(gate.geometry_confirmed)
        self.assertFalse(gate.signal_roi_confirmed)
        self.assertFalse(gate.is_violation_ready)
        self.assertIn("geometry_not_confirmed", gate.blocking_reasons)

    def test_04_signal_roi_candidate_never_confirms_or_enables_violation(self):
        ctx = _make_full_context(
            overrides_status={"signal_roi": "candidate"},
            overrides_conf={"signal_roi": 0.60},
        )
        gate = evaluate_geometry_decision(ctx)
        self.assertEqual(gate.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate.signal_roi_confirmed)
        self.assertFalse(gate.is_violation_ready)
        self.assertIn("missing_or_unvalidated_signal_roi", gate.blocking_reasons)

    def test_05_signal_roi_unknown_never_confirms_or_infers_signal_state(self):
        ctx = _make_full_context(
            signal_roi=None,
            overrides_status={"signal_roi": "unknown"},
            overrides_conf={"signal_roi": 0.0},
        )
        gate = evaluate_geometry_decision(ctx)
        self.assertEqual(gate.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate.signal_roi_confirmed)
        self.assertFalse(gate.is_violation_ready)
        self.assertEqual(runtime.detect_signal_state(None, signal_roi=None, detections=[]), "unknown")

    def test_06_stop_line_candidate_never_enables_violation_engine(self):
        ctx = _make_full_context(
            stop_line=None,
            overrides_status={"stop_line": "candidate"},
            overrides_conf={"stop_line": 0.68},
        )
        gate = evaluate_geometry_decision(ctx)
        self.assertEqual(gate.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate.stop_line_ready)
        self.assertFalse(gate.is_violation_ready)
        self.assertIn("missing_or_unvalidated_stop_line", gate.blocking_reasons)

    def test_07_stop_line_unknown_never_enables_violation_engine(self):
        ctx = _make_full_context(
            stop_line=None,
            overrides_status={"stop_line": "unknown"},
            overrides_conf={"stop_line": 0.0},
        )
        gate = evaluate_geometry_decision(ctx)
        self.assertEqual(gate.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate.stop_line_ready)
        self.assertFalse(gate.is_violation_ready)

    def test_08_unconfirmed_estimated_vehicle_detection_roi_does_not_drop_valid_vehicles(self):
        # Seam test through real process_video() + real DetectionFilter:
        # Unconfirmed context has a narrow estimated vehicle_detection_roi=[200, 180, 440, 350]
        # AND road_y_min_ratio=0.45. Valid vehicles at left edge (x=20..80) and upper road (y2=110)
        # MUST NOT be dropped when decision_state == NEEDS_CONFIRMATION!
        unconfirmed_ctx = _make_full_context(
            vehicle_detection_roi=(200, 180, 440, 350),
            lane_roi=None,
            stop_line=None,
            allowed_direction=None,
            direction_vector=None,
            road_y_min_ratio=0.45,
            overrides_status={
                "vehicle_detection_roi": "estimated",
                "signal_roi": "validated",
                "lane_roi": "unknown",
                "allowed_direction": "candidate",
                "stop_line": "candidate",
            },
            overrides_conf={
                "vehicle_detection_roi": 0.80,
                "signal_roi": 0.96,
                "lane_roi": 0.0,
                "allowed_direction": 0.0,
                "stop_line": 0.66,
            },
        )
        # Two valid vehicles: one at left edge outside [200..440], one in upper perspective region (y2=110 < 0.45*360=162).
        frame_boxes = [
            (0, (20, 200, 90, 280), 0.92),
            (1, (300, 75, 325, 110), 0.88),
        ]
        veh_model = _StaticVehicleDetector([frame_boxes, frame_boxes, frame_boxes])
        sig_model = _StaticSignalDetector([(0, (485, 15, 550, 100), 0.91)])
        fake_models = runtime.LoadedModels(veh_model, sig_model, object(), None, "cpu")

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "public_unconfirmed.mp4"
            outp = Path(d) / "out.mp4"
            _write_tiny_video(vp, frames=3)
            with patch.object(runtime, "load_models", return_value=fake_models), \
                 patch.object(runtime, "reset_tracking_state"), \
                 patch.object(runtime, "transcode_video_for_web", return_value={"path": str(outp), "web_ready": True}):
                res = runtime.process_video(
                    vp, outp, 0.35, 0.25, 640, 640,
                    persist_events=False,
                    source_mode="upload",
                    media_context_override=unconfirmed_ctx,
                )
        self.assertEqual(res["geometry_decision"]["decision_state"], "NEEDS_CONFIRMATION")
        self.assertFalse(res["geometry_decision"]["detection_roi_enforced"])
        self.assertFalse(res["geometry_decision"]["signal_roi_confirmed"])
        self.assertFalse(res["stop_line_configured"])
        self.assertIsNone(res["vehicle_detection_roi"])
        self.assertIsNone(res["signal_roi"])
        # ZERO valid vehicles rejected by unconfirmed ROI or unconfirmed perspective gate!
        rej = res["detection_filter"]["rejected_counts"]
        self.assertEqual(rej.get("outside_detection_roi", 0), 0)
        self.assertEqual(rej.get("outside_corridor_roi", 0), 0)
        self.assertEqual(rej.get("above_road_surface", 0), 0)
        self.assertEqual(rej.get("far_background_perspective", 0), 0)
        self.assertEqual(res["detection_filter"]["raw_vehicle_detections_total"], 6)
        self.assertEqual(res["violation_events"], [])

    def test_09_validated_lane_roi_alone_never_enforced_as_hard_detection_filter(self):
        # Like Download.mp4 after Task 12A/12B: lane_roi & allowed_direction are validated,
        # but signal_roi is unknown and stop_line is candidate -> MUST NOT enforce lane_roi as hard filter.
        ctx = _make_full_context(
            signal_roi=None,
            stop_line=None,
            overrides_status={
                "vehicle_detection_roi": "validated",
                "lane_roi": "validated",
                "allowed_direction": "validated",
                "signal_roi": "unknown",
                "stop_line": "candidate",
            },
            overrides_conf={
                "vehicle_detection_roi": 1.0,
                "lane_roi": 0.981,
                "allowed_direction": 0.955,
                "signal_roi": 0.0,
                "stop_line": 0.385,
            },
        )
        gate = evaluate_geometry_decision(ctx)
        self.assertEqual(gate.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate.lane_roi_enforced)
        self.assertFalse(gate.detection_roi_enforced)
        self.assertFalse(gate.is_violation_ready)

    def test_10_missing_direction_vector_blocks_auto_confirmed_and_violation_readiness(self):
        ctx = _make_full_context(
            status="ready_for_detection_only",
            component_status="validated",
            component_conf=0.95,
            direction_vector=None,
        )
        gate = evaluate_geometry_decision(ctx)
        self.assertEqual(gate.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate.direction_ready)
        self.assertFalse(gate.is_violation_ready)
        self.assertIn("missing_direction_vector", gate.blocking_reasons)

    def test_11_direction_conflict_blocks_auto_confirmed_and_violation_readiness(self):
        # 1) Conflicting direction_vector (points down while allowed_direction is up)
        vec_conflict = _make_full_context(
            component_status="validated",
            component_conf=0.95,
            allowed_direction="up",
            direction_vector=(320, 120, 320, 280),  # points DOWN!
        )
        gate1 = evaluate_geometry_decision(vec_conflict)
        self.assertEqual(gate1.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate1.is_violation_ready)
        self.assertIn("direction_vector_conflict", gate1.blocking_reasons)

        # 2) Opposing validated corridor conflict in corridor_directions
        opp_conflict = _make_full_context(
            component_status="validated",
            component_conf=0.95,
            allowed_direction="up",
            direction_vector=(320, 280, 320, 120),
            corridor_directions=(
                {"corridor_id": "corridor_up_01", "direction": "up", "is_primary_corridor": True, "status": "validated", "opposing_tracks_in_corridor": 4},
                {"corridor_id": "corridor_down_01", "direction": "down", "is_primary_corridor": False, "status": "validated", "opposing_tracks_in_corridor": 4},
            ),
        )
        gate2 = evaluate_geometry_decision(opp_conflict)
        self.assertEqual(gate2.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate2.is_violation_ready)
        self.assertIn("direction_conflict", gate2.blocking_reasons)

        # 3) Stop-line parallel to travel direction
        parallel_sl = _make_full_context(
            component_status="validated",
            component_conf=0.95,
            allowed_direction="up",
            stop_line=(320, 100, 320, 320),  # vertical line parallel to 'up'
        )
        gate3 = evaluate_geometry_decision(parallel_sl)
        self.assertEqual(gate3.decision_state, "NEEDS_CONFIRMATION")
        self.assertFalse(gate3.stop_line_ready)
        self.assertFalse(gate3.is_violation_ready)
        self.assertIn("stop_line_parallel_or_degenerate", gate3.blocking_reasons)

    def test_12_missing_signal_state_blocks_violation_even_when_geometry_is_confirmed(self):
        # Confirmed geometry + crossing vehicle, but YOLO-B returns ZERO detections -> signal_state='unknown' -> 0 violations!
        stop_cfg = StopLineConfig(stop_line_x1=100, stop_line_y1=220, stop_line_x2=540, stop_line_y2=220, direction="up", enabled=True)
        engine = ViolationEngine(stop_cfg)
        frame_shape = (360, 640, 3)
        for fi, y2 in enumerate((250, 230, 210, 190)):
            det = Detection(bbox=(280, y2 - 60, 340, y2), confidence=0.92, class_id=0, class_name="car", track_id=7, frame_index=fi, timestamp=fi * 0.1)
            engine.observe_signal(fi, "unknown")
            violated = engine.evaluate(det, signal_state="unknown", frame_shape=frame_shape, direction_allowed=True, direction_status="valid_direction")
            self.assertFalse(violated)

    def test_13_upload_geometry_never_affects_live_camera_config_or_runtime_snapshot(self):
        cam_payload = {
            "reference_width": 640,
            "reference_height": 360,
            "vehicle_detection_roi": [40, 60, 600, 350],
            "lane_roi": [100, 120, 540, 120, 580, 350, 60, 350],
            "signal_roi": [480, 10, 560, 110],
            "stop_line": [100, 260, 540, 260],
            "allowed_direction": "up",
            "direction_vector": [320, 310, 320, 160],
            "location": "Live Cam 12C",
        }
        upload_ctx = _make_full_context(
            signal_roi=(20, 10, 80, 90),
            stop_line=(20, 200, 200, 200),
            allowed_direction="down",
            direction_vector=(100, 120, 100, 260),
        )
        veh_model = _StaticVehicleDetector([[(0, (120, 180, 180, 250), 0.9)]] * 2)
        sig_model = _StaticSignalDetector()
        fake_models = runtime.LoadedModels(veh_model, sig_model, object(), None, "cpu")

        with tempfile.TemporaryDirectory() as d:
            db_path = Path(d) / "iso_12c.db"
            vp = Path(d) / "u.mp4"
            outp = Path(d) / "u_out.mp4"
            _write_tiny_video(vp, frames=2)
            with patch.object(runtime, "DB_PATH", db_path), \
                 patch.object(runtime, "load_models", return_value=fake_models), \
                 patch.object(runtime, "reset_tracking_state"), \
                 patch.object(runtime, "transcode_video_for_web", return_value={"path": str(outp), "web_ready": True}):
                runtime.LIVE_CAMERA_RUNTIME_MANAGER.reset_all()
                runtime.UPLOAD_JOB_CONTEXTS.clear()
                runtime.initialize_evidence_db()
                runtime.create_admin_account("admin_12c", "AdminPass12C!")
                runtime.app.config["TESTING"] = True
                client = runtime.app.test_client()
                self.assertEqual(client.post("/api/login", json={"username": "admin_12c", "password": "AdminPass12C!"}).status_code, 200)
                self.assertEqual(client.post("/api/camera-zones", json={"camera_id": "CAM-12C", **cam_payload}).status_code, 201)
                reload_before = runtime.LIVE_CAMERA_RUNTIME_MANAGER.reload_camera(
                    "CAM-12C", zone_loader=runtime.get_camera_zone, frame_shape=(360, 640)
                )
                self.assertTrue(reload_before["ok"])
                status_before = runtime.LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status("CAM-12C")
                snap_before = runtime.LIVE_CAMERA_RUNTIME_MANAGER._bundles["CAM-12C"].snapshot

                # Run upload analysis with completely different geometry
                runtime.UPLOAD_JOB_CONTEXTS["job-12c"] = upload_ctx
                runtime.process_video(
                    vp, outp, 0.35, 0.25, 640, 640,
                    persist_events=False,
                    source_mode="upload",
                    camera_id="CAM-12C",
                    media_context_override=upload_ctx,
                )
                status_after = runtime.LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status("CAM-12C")
                snap_after = runtime.LIVE_CAMERA_RUNTIME_MANAGER._bundles["CAM-12C"].snapshot
                zone_after = client.get("/api/camera-zones/CAM-12C").get_json()["zone"]
            self.assertEqual(status_before, status_after)
            self.assertEqual(snap_before.signal_roi, snap_after.signal_roi)
            self.assertEqual(snap_before.allowed_direction, "up")
            self.assertEqual(snap_after.allowed_direction, "up")
            self.assertTrue(status_after["signal_roi_confirmed"])
            self.assertEqual(zone_after["signal_roi"], [480, 10, 560, 110])
            self.assertEqual(zone_after["allowed_direction"], "up")

    def test_14_live_camera_config_never_leaks_into_upload_public_analysis(self):
        cam_payload = {
            "reference_width": 640,
            "reference_height": 360,
            "vehicle_detection_roi": [40, 60, 600, 350],
            "lane_roi": [100, 120, 540, 120, 580, 350, 60, 350],
            "signal_roi": [480, 10, 560, 110],
            "stop_line": [100, 260, 540, 260],
            "allowed_direction": "up",
            "direction_vector": [320, 310, 320, 160],
            "location": "Live Cam Leak Check",
        }
        unconfirmed_upload = _make_full_context(
            signal_roi=None,
            stop_line=None,
            lane_roi=None,
            allowed_direction=None,
            direction_vector=None,
            overrides_status={k: "unknown" for k in ("signal_roi", "stop_line", "lane_roi", "allowed_direction")},
            overrides_conf={k: 0.0 for k in ("signal_roi", "stop_line", "lane_roi", "allowed_direction")},
        )
        veh_model = _StaticVehicleDetector([[(0, (120, 180, 180, 250), 0.9)]] * 2)
        sig_model = _StaticSignalDetector([(0, (490, 20, 550, 100), 0.95)])
        fake_models = runtime.LoadedModels(veh_model, sig_model, object(), None, "cpu")

        with tempfile.TemporaryDirectory() as d:
            db_path = Path(d) / "leak_12c.db"
            vp = Path(d) / "u2.mp4"
            outp = Path(d) / "u2_out.mp4"
            _write_tiny_video(vp, frames=2)
            with patch.object(runtime, "DB_PATH", db_path), \
                 patch.object(runtime, "load_models", return_value=fake_models), \
                 patch.object(runtime, "reset_tracking_state"), \
                 patch.object(runtime, "transcode_video_for_web", return_value={"path": str(outp), "web_ready": True}):
                runtime.LIVE_CAMERA_RUNTIME_MANAGER.reset_all()
                runtime.initialize_evidence_db()
                runtime.create_admin_account("admin_12c", "AdminPass12C!")
                runtime.app.config["TESTING"] = True
                client = runtime.app.test_client()
                self.assertEqual(client.post("/api/login", json={"username": "admin_12c", "password": "AdminPass12C!"}).status_code, 200)
                self.assertEqual(client.post("/api/camera-zones", json={"camera_id": "CAM-LEAK", **cam_payload}).status_code, 201)

                res = runtime.process_video(
                    vp, outp, 0.35, 0.25, 640, 640,
                    persist_events=True,
                    source_mode="upload",
                    camera_id="CAM-LEAK",
                    media_context_override=unconfirmed_upload,
                )
        self.assertFalse(res["stop_line_configured"])
        self.assertIsNone(res["signal_roi"])
        self.assertFalse(res["persisted_events"])
        self.assertEqual(res["persisted_event_count"], 0)
        self.assertEqual(res["violation_events"], [])

    def test_15_violation_engine_never_receives_enabled_stop_line_from_unconfirmed_geometry_or_partial_camera(self):
        # 1) Unconfirmed upload with crossing vehicle + red signal -> StopLineConfig.enabled=False -> 0 violations!
        unconf_ctx = _make_full_context(
            stop_line=(100, 240, 540, 240),  # even if stop_line tuple is populated, status is 'candidate'!
            overrides_status={"stop_line": "candidate"},
            overrides_conf={"stop_line": 0.65},
        )
        crossing_frames = [
            [(0, (280, 220, 340, 280), 0.92)],
            [(0, (280, 190, 340, 250), 0.92)],
            [(0, (280, 150, 340, 210), 0.92)],
            [(0, (280, 120, 340, 180), 0.92)],
        ]
        veh_model = _StaticVehicleDetector(crossing_frames)
        sig_model = _StaticSignalDetector([(0, (490, 20, 550, 100), 0.95)])
        fake_models = runtime.LoadedModels(veh_model, sig_model, object(), None, "cpu")

        captured_calls: list[dict] = []
        orig_process_frame = runtime.process_traffic_frame

        def spy_process_frame(*args, **kwargs):
            captured_calls.append({
                "stop_enabled": bool(kwargs["stop_line_config"].enabled),
                "signal_roi_confirmed": bool(kwargs["signal_roi_confirmed"]),
                "signal_roi": kwargs["signal_roi"],
                "det_filter_perspective": bool(kwargs["detection_filter"].enable_perspective_filter),
            })
            return orig_process_frame(*args, **kwargs)

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "cross_unconf.mp4"
            outp = Path(d) / "cross_out.mp4"
            _write_tiny_video(vp, frames=4)
            with patch.object(runtime, "load_models", return_value=fake_models), \
                 patch.object(runtime, "reset_tracking_state"), \
                 patch.object(runtime, "process_traffic_frame", side_effect=spy_process_frame), \
                 patch.object(runtime, "transcode_video_for_web", return_value={"path": str(outp), "web_ready": True}):
                res_upload = runtime.process_video(
                    vp, outp, 0.35, 0.25, 640, 640,
                    persist_events=True,
                    source_mode="upload",
                    media_context_override=unconf_ctx,
                )
        self.assertTrue(captured_calls)
        self.assertTrue(all(not c["stop_enabled"] for c in captured_calls))
        self.assertTrue(all(not c["signal_roi_confirmed"] for c in captured_calls))
        self.assertTrue(all(c["signal_roi"] is None for c in captured_calls))
        self.assertTrue(all(not c["det_filter_perspective"] for c in captured_calls))
        self.assertEqual(res_upload["violation_events"], [])
        self.assertEqual(res_upload["persisted_event_count"], 0)

        # 2) Partial Live Camera zone (has signal_roi, but stop_line_configured=False) MUST fail-closed!
        partial_zone = {
            "reference_width": 640,
            "reference_height": 360,
            "stop_line_configured": False,
            "signal_roi": [480, 10, 560, 110],
            "lane_roi": None,
            "allowed_direction": None,
        }
        captured_cam: list[dict] = []

        def spy_cam_frame(*args, **kwargs):
            captured_cam.append({
                "stop_enabled": bool(kwargs["stop_line_config"].enabled),
                "signal_roi_confirmed": bool(kwargs["signal_roi_confirmed"]),
                "signal_roi": kwargs["signal_roi"],
            })
            return args[0], []

        with tempfile.TemporaryDirectory() as d:
            vp = Path(d) / "cam_partial.mp4"
            outp = Path(d) / "cam_partial_out.mp4"
            _write_tiny_video(vp, frames=2)
            with patch.object(runtime, "load_models", return_value=fake_models), \
                 patch.object(runtime, "get_camera_zone", return_value=partial_zone), \
                 patch.object(runtime, "reset_tracking_state"), \
                 patch.object(runtime, "process_traffic_frame", side_effect=spy_cam_frame), \
                 patch.object(runtime, "transcode_video_for_web", return_value={"path": str(outp), "web_ready": True}):
                res_cam = runtime.process_video(
                    vp, outp, 0.35, 0.25, 640, 640,
                    persist_events=True,
                    source_mode="camera",
                    camera_id="CAM-PARTIAL",
                )
        self.assertTrue(captured_cam)
        self.assertTrue(all(not c["stop_enabled"] for c in captured_cam))
        self.assertTrue(all(not c["signal_roi_confirmed"] for c in captured_cam))
        self.assertTrue(all(c["signal_roi"] is None for c in captured_cam))
        self.assertFalse(res_cam["geometry_decision"]["is_violation_ready"])


if __name__ == "__main__":
    unittest.main()
