"""Task 13B runtime seam integration tests: proving Spatial Intelligence drives real runtime decisions."""

from __future__ import annotations

from unittest.mock import patch
import unittest

import numpy as np

from _test_support import app_module as runtime
from source.media_analysis import MediaAnalysisContext
from source.spatial_intelligence import (
    build_spatial_model_from_upload_context,
)
from source.track_ledger import VehicleTrackLedger
from source.vehicle_zones import DetectionFilter, VehicleZoneFilter
from source.violation_engine import StopLineConfig, ViolationEngine


class _Tensor:
    def __init__(self, vals):
        self._v = list(vals)

    def tolist(self):
        return list(self._v)


class _Box:
    def __init__(self, cls_id, xyxy, conf=0.92, tid=None):
        self.cls = [cls_id]
        self.xyxy = [_Tensor(xyxy)]
        self.conf = [conf]
        self.id = [tid] if tid is not None else None


class _Res:
    def __init__(self, boxes, names):
        self.boxes = boxes
        self.names = names
        self.speed = {"preprocess": 0.1, "inference": 0.1, "postprocess": 0.1}


class _SeqVehDetector:
    """Feeds exact per-frame tracked boxes directly into process_traffic_frame."""

    names = {0: "car", 1: "motorcycle"}

    def __init__(self, frames_boxes):
        self._frames = frames_boxes
        self._i = 0

    def track(self, **kwargs):
        idx = min(self._i, len(self._frames) - 1)
        self._i += 1
        return [_Res([_Box(c, b, conf, tid=tid) for (c, b, conf, tid) in self._frames[idx]], self.names)]

    predict = None


class _RedSigDetector:
    names = {0: "red", 1: "yellow", 2: "green"}

    def __init__(self, roi=(280, 20, 320, 70)):
        self._roi = roi

    def predict(self, **kwargs):
        src = kwargs.get("source")
        if src is not None and hasattr(src, "shape") and (src.shape[1] < 400 or src.shape[0] < 300):
            # When running on an expanded confirmed signal_roi crop, emit the red light at crop center!
            h, w = src.shape[:2]
            return [_Res([_Box(0, (w * 0.35, h * 0.35, w * 0.65, h * 0.65), 0.95)], self.names)]
        return [_Res([_Box(0, self._roi, 0.95)], self.names)]


class _SpyPlateDetector:
    names = {0: "plate"}

    def __init__(self):
        self.calls = 0

    def predict(self, **kwargs):
        self.calls += 1
        return [_Res([], self.names)]


def _confirmed_dual_context() -> MediaAnalysisContext:
    return MediaAnalysisContext(
        source_path="runtime_dual.mp4",
        width=640,
        height=360,
        fps=10.0,
        frame_count=10,
        vehicle_detection_roi=(40, 80, 600, 355),
        lane_roi=(180, 100, 420, 100, 460, 350, 140, 350),
        signal_roi=(270, 10, 330, 85),
        stop_line=(160, 240, 440, 240),
        allowed_direction="up",
        direction_vector=(300, 300, 300, 160),
        road_y_min_ratio=0.22,
        status="confirmed_by_admin",
        geometry_source="admin_upload_confirmation",
        confirmed_by="admin_13b",
        geometry_status={k: "confirmed" for k in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
        geometry_confidence={k: 1.0 for k in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
        corridor_directions=(
            {
                "corridor_id": "corridor_up_01",
                "corridor_role": "primary",
                "direction": "up",
                "status": "validated",
                "is_primary_corridor": True,
                "lane_confidence": 0.96,
                "polygon_px": [180, 100, 420, 100, 460, 350, 140, 350],
            },
            {
                "corridor_id": "corridor_left_01",
                "corridor_role": "crossing",
                "direction": "left",
                "status": "validated",
                "is_primary_corridor": False,
                "lane_confidence": 0.88,
                "polygon_px": [40, 110, 600, 110, 600, 170, 40, 170],
            },
        ),
        signal_clusters=(
            {
                "signal_cluster_id": "signal_01",
                "roi_px": [270, 10, 330, 85],
                "geometry_status": "validated",
                "corridor_association_status": "linked",
                "associated_corridor_ids": ["corridor_up_01"],
            },
        ),
        geometry_candidates={
            "stop_line": (
                {
                    "stop_line_id": "stopline_01",
                    "endpoints_px": [160, 240, 440, 240],
                    "geometry_status": "validated",
                    "line_type": "validated_stop_line",
                    "line_classification": "stop_line",
                },
            ),
        },
    )


def _run_seq(
    frames_boxes,
    ctx: MediaAnalysisContext,
    *,
    signal_roi_override=None,
    stop_line_override=None,
    zone_filter_override=None,
):
    model = build_spatial_model_from_upload_context(ctx)
    veh_det = _SeqVehDetector(frames_boxes)
    sig_det = _RedSigDetector()
    plate_det = _SpyPlateDetector()
    fake_models = runtime.LoadedModels(veh_det, sig_det, plate_det, None, "cpu")
    stop_cfg = stop_line_override or StopLineConfig(
        stop_line_x1=160, stop_line_y1=240, stop_line_x2=440, stop_line_y2=240,
        direction="up", enabled=ctx.is_violation_ready,
    )
    engine = ViolationEngine(stop_cfg)
    ledger = VehicleTrackLedger(fps=10.0)
    zone_filter = (
        zone_filter_override
        if zone_filter_override is not None
        else VehicleZoneFilter(ctx.lane_roi if ctx.is_violation_ready else None, ctx.allowed_direction if ctx.is_violation_ready else None)
    )
    track_history = {}
    frame = np.zeros((360, 640, 3), dtype=np.uint8)
    all_events = []
    metas = []
    with patch.object(runtime, "load_models", return_value=fake_models):
        for fi in range(len(frames_boxes)):
            meta = {}
            _, events = runtime.process_traffic_frame(
                frame, 0.35, 0.25, 640, 640,
                track_history=track_history,
                frame_index=fi,
                timestamp_seconds=fi * 0.1,
                stop_line_config=stop_cfg,
                signal_roi=signal_roi_override if signal_roi_override is not None else (ctx.signal_roi if ctx.is_violation_ready else None),
                signal_roi_confirmed=ctx.is_violation_ready,
                vehicle_zone_filter=zone_filter,
                spatial_model=model,
                track_ledger=ledger,
                violation_engine=engine,
                use_tracking=True,
                analysis_mode=False,
                run_ocr=False,
                frame_metadata=meta,
            )
            all_events.extend(events)
            metas.append(meta)
    return all_events, metas, ledger, plate_det


class Task13BSpatialRuntimeAuditTests(unittest.TestCase):
    def test_01_cross_traffic_blocked_from_track_ledger_and_enforcement(self):
        ctx = _confirmed_dual_context()
        # Track 101 moves horizontally RIGHT across primary UP corridor
        frames = [
            [(0, (200 + i * 30, 200, 260 + i * 30, 260), 0.92, 101)]
            for i in range(4)
        ]
        events, metas, ledger, plate_det = _run_seq(frames, ctx)
        self.assertEqual(events, [])
        self.assertEqual(plate_det.calls, 0)
        # Once cross-traffic direction is observed, it is rejected from enforcement and ViolationEngine inputs!
        self.assertEqual(sum(m["spatial_runtime"]["violation_engine_inputs_count"] for m in metas), 0)
        self.assertTrue(any(m["spatial_runtime"]["category_counts"].get("cross_traffic", 0) > 0 for m in metas))

    def test_02_opposing_lane_blocked_from_enforcement_and_ocr(self):
        ctx = _confirmed_dual_context()
        # Track 102 moves DOWN (opposite of UP) straight across stop-line y=240
        frames = [
            [(0, (260, 170 + i * 30, 330, 220 + i * 30), 0.93, 102)]
            for i in range(4)
        ]
        events, metas, ledger, plate_det = _run_seq(frames, ctx)
        self.assertEqual(events, [])
        self.assertEqual(plate_det.calls, 0)
        self.assertEqual(sum(m["spatial_runtime"]["violation_engine_inputs_count"] for m in metas), 0)
        self.assertTrue(any(m["spatial_runtime"]["category_counts"].get("opposing_lane", 0) > 0 for m in metas))

    def test_03_off_road_sidewalk_never_enters_track_ledger_or_enforcement(self):
        ctx = _confirmed_dual_context()
        # Track 103 parked on sidewalk (x=2..34, y=20..70, outside road_roi)
        frames = [
            [(1, (2, 20, 34, 70), 0.90, 103)]
            for _ in range(4)
        ]
        events, metas, ledger, plate_det = _run_seq(frames, ctx)
        self.assertEqual(events, [])
        self.assertEqual(plate_det.calls, 0)
        self.assertNotIn(103, ledger.seen_track_ids)
        self.assertEqual(sum(m["spatial_runtime"]["tracking_eligible_count"] for m in metas), 0)
        self.assertEqual(sum(m["spatial_runtime"]["violation_engine_inputs_count"] for m in metas), 0)

    def test_04_distant_valid_vehicle_is_retained_in_runtime_tracking(self):
        ctx = _confirmed_dual_context()
        # Small distant motorbike moving UP inside upper part of corridor (y2=140..115)
        frames = [
            [(1, (290, 118 - i * 8, 308, 138 - i * 8), 0.85, 104)]
            for i in range(4)
        ]
        events, metas, ledger, _ = _run_seq(frames, ctx)
        self.assertIn(104, ledger.seen_track_ids)
        self.assertTrue(any(m["spatial_runtime"]["category_counts"].get("distant_valid", 0) > 0 for m in metas))

    def test_05_corridor_edge_valid_vehicle_is_retained_in_runtime_tracking(self):
        ctx = _confirmed_dual_context()
        # Car straddling right edge of corridor moving UP
        frames = [
            [(0, (400, 270 - i * 15, 470, 330 - i * 15), 0.90, 105)]
            for i in range(4)
        ]
        _, metas, ledger, _ = _run_seq(frames, ctx)
        self.assertIn(105, ledger.seen_track_ids)
        self.assertGreater(sum(m["spatial_runtime"]["tracking_eligible_count"] for m in metas), 0)

    def test_06_occlusion_and_edge_grace_preserve_track_without_false_violation(self):
        ctx = _confirmed_dual_context()
        # Vehicle inside corridor for 2 frames, then briefly slips outside edge on frame 2 (grace active!), returns frame 3
        frames = [
            [(0, (260, 260, 330, 320), 0.91, 106)],
            [(0, (260, 240, 330, 300), 0.91, 106)],
            [(0, (90, 230, 135, 290), 0.91, 106)],  # briefly outside left edge -> grace!
            [(0, (260, 210, 330, 270), 0.91, 106)],
        ]
        events, metas, ledger, _ = _run_seq(frames, ctx)
        self.assertIn(106, ledger.seen_track_ids)
        self.assertEqual(events, [])

    def test_07_corridor_pending_never_creates_violation(self):
        # Unconfirmed context (NEEDS_CONFIRMATION): vehicles are corridor_pending -> 0 ViolationEngine inputs!
        unconf = MediaAnalysisContext(
            source_path="pending_test.mp4",
            width=640, height=360, fps=10.0, frame_count=5,
            vehicle_detection_roi=(40, 80, 600, 355),
            road_y_min_ratio=0.22,
            geometry_status={"vehicle_detection_roi": "validated", "signal_roi": "unknown", "lane_roi": "unknown", "allowed_direction": "candidate", "stop_line": "candidate"},
            geometry_confidence={"vehicle_detection_roi": 1.0, "signal_roi": 0.0, "lane_roi": 0.0, "allowed_direction": 0.0, "stop_line": 0.68},
        )
        frames = [
            [(0, (260, 250 - i * 25, 330, 310 - i * 25), 0.92, 107)]
            for i in range(4)
        ]
        events, metas, ledger, plate_det = _run_seq(frames, unconf)
        self.assertEqual(events, [])
        self.assertEqual(plate_det.calls, 0)
        self.assertIn(107, ledger.seen_track_ids)
        self.assertEqual(sum(m["spatial_runtime"]["enforcement_eligible_count"] for m in metas), 0)
        self.assertEqual(sum(m["spatial_runtime"]["violation_engine_inputs_count"] for m in metas), 0)

    def test_08_wrong_corridor_signal_roi_blocks_violation_engine(self):
        ctx = _confirmed_dual_context()
        # Vehicle crosses UP in primary corridor_up_01 (bound to signal_roi [270, 10, 330, 85]),
        # but runtime passes a DIFFERENT signal_roi [10, 10, 60, 80] -> binding mismatch blocks ViolationEngine!
        frames = [
            [(0, (260, 250 - i * 25, 330, 310 - i * 25), 0.92, 108)]
            for i in range(4)
        ]
        events, metas, _, plate_det = _run_seq(frames, ctx, signal_roi_override=(10, 10, 60, 80))
        self.assertEqual(events, [])
        self.assertEqual(plate_det.calls, 0)
        self.assertEqual(sum(m["spatial_runtime"]["violation_engine_inputs_count"] for m in metas), 0)

    def test_09_wrong_corridor_without_bound_stopline_blocks_violation_engine(self):
        # Track moving LEFT inside corridor_left_01 (which has NO bound stop-line and NO bound signal)
        ctx = _confirmed_dual_context()
        zf = VehicleZoneFilter(
            None, "left",
            corridor_rois=((40, 110, 600, 110, 600, 170, 40, 170),),
        )
        frames = [
            [(0, (480 - i * 35, 115, 530 - i * 35, 165), 0.92, 109)]
            for i in range(4)
        ]
        events, metas, _, plate_det = _run_seq(frames, ctx, zone_filter_override=zf)
        self.assertEqual(events, [])
        self.assertEqual(plate_det.calls, 0)
        self.assertEqual(sum(m["spatial_runtime"]["violation_engine_inputs_count"] for m in metas), 0)

    def test_10_valid_confirmed_corridor_crossing_triggers_violation_and_ocr_only_when_eligible(self):
        # Positive control! Track 110 moves UP inside confirmed corridor_up_01, crosses y=240 during red light
        # with exact matching signal_roi & stop_line -> ViolationEngine fires ONCE and OCR runs ONCE!
        ctx = _confirmed_dual_context()
        frames = [
            [(0, (260, 230, 330, 290), 0.95, 110)],
            [(0, (260, 200, 330, 260), 0.95, 110)],
            [(0, (260, 170, 330, 230), 0.95, 110)],
            [(0, (260, 140, 330, 200), 0.95, 110)],
        ]
        events, metas, ledger, plate_det = _run_seq(frames, ctx)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["track_id"], 110)
        self.assertEqual(plate_det.calls, 1)
        self.assertGreater(sum(m["spatial_runtime"]["enforcement_eligible_count"] for m in metas), 0)
        self.assertGreater(sum(m["spatial_runtime"]["violation_engine_inputs_count"] for m in metas), 0)

    def test_11_track_ledger_not_polluted_by_mixed_sidewalk_and_corridor_vehicles(self):
        ctx = _confirmed_dual_context()
        # Frame contains BOTH valid corridor track 201 AND off-road sidewalk track 202 + opposing track 203!
        frames = [
            [
                (0, (260, 250 - i * 15, 330, 310 - i * 15), 0.92, 201),  # valid UP in corridor
                (1, (2, 20, 34, 70), 0.90, 202),                          # off-road sidewalk
                (0, (260, 150 + i * 25, 330, 210 + i * 25), 0.92, 203),  # opposing DOWN
            ]
            for i in range(4)
        ]
        events, metas, ledger, _ = _run_seq(frames, ctx)
        self.assertIn(201, ledger.seen_track_ids)
        self.assertNotIn(202, ledger.seen_track_ids)
        # Opposing track 203 never reaches ViolationEngine once direction is observed
        self.assertFalse(any(ev.get("track_id") in {202, 203} for ev in events))

    def test_12_noise_box_never_reaches_track_ledger_or_violation_engine(self):
        ctx = _confirmed_dual_context()
        # Extreme aspect ratio needle artifact inside corridor
        frames = [
            [(0, (220, 230, 390, 240), 0.88, 204)]
            for _ in range(3)
        ]
        events, metas, ledger, plate_det = _run_seq(frames, ctx)
        self.assertEqual(events, [])
        self.assertEqual(plate_det.calls, 0)
        self.assertNotIn(204, ledger.seen_track_ids)
        # Rejected either at Layer 1 DetectionFilter (extreme_aspect_noise) or Layer 2 Spatial Assessment (noise_box).
        caught = any(
            (m.get("detection_filter_counts") or {}).get("extreme_aspect_noise", 0) > 0
            or (m.get("spatial_runtime") or {}).get("category_counts", {}).get("noise_box", 0) > 0
            for m in metas
        )
        self.assertTrue(caught)


if __name__ == "__main__":
    unittest.main()
