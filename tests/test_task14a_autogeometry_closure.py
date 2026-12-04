"""Task 14A — AutoGeometry Closure & Spatial Enforcement Zone Validation Tests.

Covers:
  - 4-Zone Per-Corridor Geometry Architecture (Detection Corridor, Stop-Line Search Region,
    Small Post-Line Violation Region, Warning Region) across all 4 cardinal directions
  - Full CorridorEnforcementBinding metadata schema
  - All 12 mandatory negative scenarios (no false violations)
  - Positive synthetic end-to-end violation flow (clearly separated from real videos)
  - 4-zone diagnostic overlay rendering & confirmed violation visual/evidence contract
"""

from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import app as app_module
from source.detection_types import Detection
from source.media_analysis import MediaAnalysisContext, confirm_media_context
from source.spatial_intelligence import (
    assess_vehicle_spatial_context,
    build_spatial_model_from_camera_zone,
    build_spatial_model_from_upload_context,
    compute_post_line_violation_region,
    compute_stop_line_search_region,
    compute_warning_region,
    draw_spatial_intelligence_overlay,
)
from source.track_ledger import VehicleTrackLedger
from source.vehicle_zones import VehicleZoneFilter, point_in_roi
from source.violation_engine import SignalStateSmoother, StopLineConfig, ViolationEngine


def _poly_area(poly: tuple[int, ...] | list[int]) -> float:
    pts = list(zip(poly[::2], poly[1::2]))
    n = len(pts)
    return 0.5 * abs(sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n)))


def _make_det(
    track_id: int,
    bbox: tuple[float, float, float, float],
    *,
    frame_index: int,
    timestamp: float,
    class_name: str = "motorcycle",
    conf: float = 0.88,
) -> Detection:
    return Detection(
        class_id=3 if class_name == "motorcycle" else 2,
        class_name=class_name,
        confidence=conf,
        bbox=bbox,
        track_id=track_id,
        frame_index=frame_index,
        source_id="synthetic_14a",
        timestamp=timestamp,
        raw_class_name=class_name,
        model_type="vehicle_detector",
    )


class _FakeTensor:
    def __init__(self, data):
        self._data = data

    def tolist(self):
        return list(self._data)

    def __len__(self):
        return len(self._data)

    def __getitem__(self, idx):
        return self._data[idx]


class _FakeBox:
    def __init__(self, xyxy, conf=0.90, cls_id=0, track_id=None):
        self.xyxy = [_FakeTensor(xyxy)]
        self.conf = _FakeTensor([conf])
        self.cls = _FakeTensor([cls_id])
        self.id = _FakeTensor([track_id]) if track_id is not None else None


class _FakeResult:
    def __init__(self, boxes, names):
        self.boxes = boxes
        self.names = names
        self.speed = {"preprocess": 0.1, "inference": 0.5, "postprocess": 0.1}


class _SeqDetector:
    def __init__(self, per_call_boxes, names):
        self.per_call_boxes = list(per_call_boxes)
        self.names = names
        self.calls = 0

    def predict(self, **kwargs):
        idx = min(self.calls, len(self.per_call_boxes) - 1)
        self.calls += 1
        src = kwargs.get("source")
        boxes = self.per_call_boxes[idx]
        # Adapt signal detections when confirmed-ROI crop mode is used
        if callable(boxes):
            boxes = boxes(src)
        return [_FakeResult(boxes, self.names)]

    def track(self, **kwargs):
        return self.predict(**kwargs)


class TestFourZoneCorridorArchitecture(unittest.TestCase):
    def test_four_zones_computed_and_bounded_all_directions(self) -> None:
        w, h = 800, 600
        cases = [
            ("up", (220, 140, 520, 140, 580, 560, 180, 560), (190, 440, 560, 440)),
            ("down", (180, 80, 580, 80, 520, 520, 220, 520), (200, 180, 560, 180)),
            ("left", (120, 160, 680, 180, 680, 420, 120, 400), (500, 170, 500, 410)),
            ("right", (120, 160, 680, 180, 680, 420, 120, 400), (260, 170, 260, 410)),
        ]
        for direction, corridor, stop_line in cases:
            with self.subTest(direction=direction):
                z2 = compute_stop_line_search_region(corridor, direction, w, h)
                z3 = compute_post_line_violation_region(stop_line, corridor, direction, w, h)
                z4 = compute_warning_region(z3, corridor, direction, w, h)
                self.assertIsNotNone(z2)
                self.assertIsNotNone(z3)
                self.assertIsNotNone(z4)
                assert z2 is not None and z3 is not None and z4 is not None
                # Zone 2 must be strictly smaller than full frame
                self.assertLess(_poly_area(z2), 0.70 * w * h)
                # Zone 3 must be a SMALL local post-line polygon (never full intersection)
                self.assertLess(_poly_area(z3), 0.30 * _poly_area(corridor))
                # Zone 3 must NOT cross into an opposing lane outside corridor bounds
                opposing_pt = (60.0, 420.0) if direction in {"up", "down"} else (380.0, 60.0)
                self.assertFalse(point_in_roi(z3, opposing_pt[0], opposing_pt[1]))
                # Zone 4 must be distinct downstream from Zone 3
                z3_cy = sum(z3[1::2]) / 4.0
                z4_cy = sum(z4[1::2]) / 4.0
                z3_cx = sum(z3[::2]) / 4.0
                z4_cx = sum(z4[::2]) / 4.0
                if direction == "up":
                    self.assertLess(z4_cy, z3_cy)
                elif direction == "down":
                    self.assertGreater(z4_cy, z3_cy)
                elif direction == "left":
                    self.assertLess(z4_cx, z3_cx)
                elif direction == "right":
                    self.assertGreater(z4_cx, z3_cx)

    def test_corridor_binding_schema_and_overlay_rendering(self) -> None:
        zone = {
            "location": "Ngã tư test",
            "allowed_direction": "up",
            "updated_at": "2026-11-24T12:00:00Z",
            "config_version": 2,
        }
        sl = StopLineConfig(
            stop_line_ratio=0.75,
            stop_line_x1=220,
            stop_line_x2=560,
            stop_line_y1=450,
            stop_line_y2=450,
            direction="up",
            enabled=True,
        )
        model = build_spatial_model_from_camera_zone(
            "cam_14a",
            zone,
            800,
            600,
            scaled_stop_line=sl,
            scaled_signal_roi=(620, 60, 680, 180),
            scaled_lane_roi=(240, 160, 520, 160, 580, 560, 200, 560),
            scaled_detection_roi=(150, 120, 620, 580),
        )
        self.assertEqual(len(model.corridor_bindings), 1)
        b_dict = model.corridor_bindings[0].as_dict()
        required_keys = {
            "corridor_id",
            "road_roi",
            "lane_roi",
            "detection_corridor",
            "allowed_direction",
            "signal_cluster_id",
            "stop_line_id",
            "stop_line_segment",
            "stop_line_search_region",
            "post_line_violation_region",
            "warning_region",
            "association_status",
            "geometry_status",
            "confidence",
            "source",
            "evidence_frames",
        }
        self.assertTrue(required_keys.issubset(set(b_dict.keys())))
        self.assertIsNotNone(b_dict["stop_line_search_region"])
        self.assertIsNotNone(b_dict["post_line_violation_region"])
        self.assertIsNotNone(b_dict["warning_region"])
        self.assertEqual(b_dict["association_status"], "linked")

        # Overlay rendering should work cleanly with all 4 zones
        frame = np.zeros((600, 800, 3), dtype=np.uint8)
        assess = assess_vehicle_spatial_context(
            (320, 360, 380, 420),
            frame.shape,
            model,
            class_name="motorcycle",
            track_id=7,
            observed_direction="up",
            seen_frames=4,
        )
        self.assertTrue(assess.in_post_line_violation_region)
        rendered = draw_spatial_intelligence_overlay(frame, model, [assess], frame_index=10)
        self.assertEqual(rendered.shape, frame.shape)
        self.assertGreater(int(rendered.sum()), 0)


class TestTwelveNegativeScenariosAndFourDirections(unittest.TestCase):
    def setUp(self) -> None:
        self.w, self.h = 800, 600
        self.frame_shape = (self.h, self.w, 3)
        # Monitored right-side corridor moving UP (x in 380..620)
        self.corridor = (400, 150, 600, 150, 640, 560, 360, 560)
        self.stop_line_ep = (370, 440, 630, 440)
        self.sl_cfg = StopLineConfig(
            stop_line_ratio=440 / 600,
            stop_line_x1=370,
            stop_line_x2=630,
            stop_line_y1=440,
            stop_line_y2=440,
            direction="up",
            hysteresis_px=8,
            enabled=True,
        )
        self.z3 = compute_post_line_violation_region(self.stop_line_ep, self.corridor, "up", self.w, self.h)
        self.z4 = compute_warning_region(self.z3, self.corridor, "up", self.w, self.h)
        assert self.z3 is not None and self.z4 is not None

    def test_neg01_far_side_vehicle_same_stopline_y_zero_violation(self) -> None:
        """Neg 1: Vehicle on far/left side of road at the EXACT SAME stop-line y never triggers."""
        engine = ViolationEngine(self.sl_cfg)
        # Vehicle at x=120..180 (far left outside corridor x=360..640) moving up across y=440
        ys = [480, 455, 430, 415]
        results = []
        for idx, y2 in enumerate(ys):
            det = _make_det(1, (120, y2 - 60, 180, y2), frame_index=idx, timestamp=idx * 0.1)
            results.append(engine.evaluate(det, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        self.assertFalse(any(results))

    def test_neg02_opposing_lane_vehicle_zero_violation(self) -> None:
        """Neg 2: Opposing-lane vehicle moving DOWN across the line never triggers UP violation."""
        engine = ViolationEngine(self.sl_cfg)
        ys = [400, 425, 450, 475]
        results = []
        for idx, y2 in enumerate(ys):
            det = _make_det(2, (460, y2 - 60, 520, y2), frame_index=idx, timestamp=idx * 0.1)
            results.append(engine.evaluate(det, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        self.assertFalse(any(results))

    def test_neg03_cross_traffic_vehicle_zero_violation(self) -> None:
        """Neg 3: Cross-traffic moving horizontally across intersection triggers 0 violations."""
        model = build_spatial_model_from_camera_zone(
            "cam_neg3",
            {"allowed_direction": "up"},
            self.w,
            self.h,
            scaled_stop_line=self.sl_cfg,
            scaled_signal_roi=(640, 40, 700, 160),
            scaled_lane_roi=self.corridor,
        )
        assess = assess_vehicle_spatial_context(
            (460, 350, 530, 420),
            self.frame_shape,
            model,
            track_id=3,
            observed_direction="left",
            seen_frames=5,
        )
        self.assertEqual(assess.object_category, "cross_traffic")
        self.assertFalse(assess.tracking_eligible)
        self.assertFalse(assess.violation_eligible)

    def test_neg04_stopped_before_stopline_red_zero_violation(self) -> None:
        """Neg 4: Vehicle stopped cleanly before stop-line during RED triggers 0 violations."""
        engine = ViolationEngine(self.sl_cfg)
        results = []
        for idx in range(6):
            det = _make_det(4, (460, 400, 520, 460), frame_index=idx, timestamp=idx * 0.1)
            results.append(engine.evaluate(det, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        self.assertFalse(any(results))

    def test_neg05_green_crossing_zero_violation(self) -> None:
        """Neg 5: Crossing during GREEN triggers 0 violations."""
        engine = ViolationEngine(self.sl_cfg)
        results = []
        for idx, y2 in enumerate([480, 455, 430, 415]):
            det = _make_det(5, (460, y2 - 60, 520, y2), frame_index=idx, timestamp=idx * 0.1)
            results.append(engine.evaluate(det, signal_state="green", frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        self.assertFalse(any(results))

    def test_neg06_yellow_crossing_zero_violation(self) -> None:
        """Neg 6: Crossing during YELLOW triggers 0 violations."""
        engine = ViolationEngine(self.sl_cfg)
        results = []
        for idx, y2 in enumerate([480, 455, 430, 415]):
            det = _make_det(6, (460, y2 - 60, 520, y2), frame_index=idx, timestamp=idx * 0.1)
            results.append(engine.evaluate(det, signal_state="yellow", frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        self.assertFalse(any(results))

    def test_neg07_green_to_red_already_crossed_zero_violation(self) -> None:
        """Neg 7: Crosses during GREEN then light turns RED inside Zone 3/Zone 4 -> 0 violations."""
        engine = ViolationEngine(self.sl_cfg)
        seq = [(480, "green"), (455, "green"), (430, "green"), (415, "red"), (370, "red")]
        results = []
        for idx, (y2, sig) in enumerate(seq):
            engine.observe_signal(idx, sig)
            det = _make_det(7, (460, y2 - 60, 520, y2), frame_index=idx, timestamp=idx * 0.1)
            results.append(engine.evaluate(det, signal_state=sig, frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        self.assertFalse(any(results))

    def test_neg08_spawn_inside_violation_or_warning_zone_without_prior_before_line(self) -> None:
        """Neg 8: Entering Zone 3 or Zone 4 without prior before-line history -> 0 violations."""
        engine = ViolationEngine(self.sl_cfg)
        # First seen already past stop-line inside Zone 3, then moves into Zone 4
        ys = [420, 405, 380, 355]
        results = []
        for idx, y2 in enumerate(ys):
            det = _make_det(8, (460, y2 - 60, 520, y2), frame_index=idx, timestamp=idx * 0.1)
            results.append(engine.evaluate(det, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        self.assertFalse(any(results))

    def test_neg09_and_neg10_multi_approach_separate_signals_and_two_vehicles(self) -> None:
        """Neg 9 & 10: Two corridors with independent signals; Corridor A RED violator, Corridor B GREEN non-violator."""
        # Corridor A: UP on right side (x=400..620), RED
        sl_a = self.sl_cfg
        z3_a = self.z3
        eng_a = ViolationEngine(sl_a)

        # Corridor B: LEFT on upper road (x=100..650, y=140..240), GREEN
        corr_b = (100, 140, 650, 140, 650, 240, 100, 240)
        sl_b_ep = (420, 145, 420, 235)
        sl_b = StopLineConfig(
            stop_line_ratio=0.3,
            stop_line_x1=420,
            stop_line_x2=420,
            stop_line_y1=145,
            stop_line_y2=235,
            direction="left",
            hysteresis_px=8,
            enabled=True,
        )
        z3_b = compute_post_line_violation_region(sl_b_ep, corr_b, "left", self.w, self.h)
        eng_b = ViolationEngine(sl_b)

        res_a, res_b = [], []
        for idx, (ya, xb) in enumerate([(480, 470), (455, 440), (430, 405), (415, 385)]):
            det_a = _make_det(101, (460, ya - 60, 520, ya), frame_index=idx, timestamp=idx * 0.1)
            det_b = _make_det(202, (xb - 30, 160, xb + 30, 210), frame_index=idx, timestamp=idx * 0.1)
            res_a.append(eng_a.evaluate(det_a, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=z3_a))
            res_b.append(eng_b.evaluate(det_b, signal_state="green", frame_shape=self.frame_shape, post_line_violation_region=z3_b))

        self.assertEqual(sum(res_a), 1)
        self.assertEqual(sum(res_b), 0)

    def test_neg11_occluded_gap_with_unknown_signal_dip_zero_violation(self) -> None:
        """Neg 11: Occluded crossing across gap where signal becomes unknown mid-gap -> 0 violations."""
        engine = ViolationEngine(self.sl_cfg)
        engine.observe_signal(0, "red")
        d0 = _make_det(11, (460, 420, 520, 480), frame_index=0, timestamp=0.0)
        self.assertFalse(engine.evaluate(d0, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        # Occluded on frame 1 while signal drops to unknown
        engine.observe_signal(1, "unknown")
        engine.observe_signal(2, "red")
        d2 = _make_det(11, (460, 360, 520, 420), frame_index=2, timestamp=0.2)
        self.assertFalse(engine.evaluate(d2, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=self.z3))

    def test_neg12_lost_and_reappeared_after_temporal_discontinuity_zero_violation(self) -> None:
        """Neg 12: Track lost for >1.0s then reappears past stop-line -> 0 violations."""
        engine = ViolationEngine(self.sl_cfg)
        d0 = _make_det(12, (460, 420, 520, 480), frame_index=0, timestamp=0.0)
        self.assertFalse(engine.evaluate(d0, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=self.z3))
        # Reappears 2.5s later already past stop-line
        d1 = _make_det(12, (460, 360, 520, 420), frame_index=50, timestamp=2.5)
        self.assertFalse(engine.evaluate(d1, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=self.z3))

    def test_four_directions_positive_crossing_with_zone3(self) -> None:
        """Verify ViolationEngine + Zone 3 works transparently across up, down, left, right."""
        scenarios = [
            ("up", (360, 150, 620, 150, 640, 560, 340, 560), (350, 440, 630, 440), [(480, 480), (480, 455), (480, 425), (480, 410)]),
            ("down", (340, 80, 640, 80, 620, 520, 360, 520), (350, 220, 630, 220), [(480, 180), (480, 205), (480, 235), (480, 250)]),
            ("left", (120, 160, 680, 160, 680, 400, 120, 400), (460, 170, 460, 390), [(510, 280), (480, 280), (445, 280), (430, 280)]),
            ("right", (120, 160, 680, 160, 680, 400, 120, 400), (300, 170, 300, 390), [(250, 280), (280, 280), (315, 280), (330, 280)]),
        ]
        for direction, corr, sl_ep, anchors in scenarios:
            with self.subTest(direction=direction):
                sl = StopLineConfig(
                    stop_line_ratio=0.5,
                    stop_line_x1=sl_ep[0],
                    stop_line_y1=sl_ep[1],
                    stop_line_x2=sl_ep[2],
                    stop_line_y2=sl_ep[3],
                    direction=direction,
                    hysteresis_px=8,
                    enabled=True,
                )
                z3 = compute_post_line_violation_region(sl_ep, corr, direction, self.w, self.h)
                self.assertIsNotNone(z3)
                eng = ViolationEngine(sl)
                fired = []
                for idx, (cx, y2) in enumerate(anchors):
                    eng.observe_signal(idx, "red")
                    det = _make_det(50, (cx - 25, y2 - 50, cx + 25, y2), frame_index=idx, timestamp=idx * 0.1)
                    fired.append(eng.evaluate(det, signal_state="red", frame_shape=self.frame_shape, post_line_violation_region=z3))
                self.assertEqual(sum(fired), 1)


class TestSyntheticPositiveEndToEndViolation(unittest.TestCase):
    def test_confirmed_corridor_violation_overlay_and_on_demand_plate(self) -> None:
        """Synthetic E2E: confirmed corridor + RED crossing into Zone 3 emits 1 event with corridor_id & plate_bbox."""
        w, h = 800, 600
        lane_poly = (360, 150, 620, 150, 650, 560, 330, 560)
        sl_ep = (340, 440, 640, 440)
        sig_roi = (660, 40, 720, 180)
        sl_cfg = StopLineConfig(
            stop_line_ratio=440 / 600,
            stop_line_x1=sl_ep[0],
            stop_line_x2=sl_ep[2],
            stop_line_y1=sl_ep[1],
            stop_line_y2=sl_ep[3],
            direction="up",
            hysteresis_px=8,
            enabled=True,
        )
        spatial_model = build_spatial_model_from_camera_zone(
            "cam_e2e_synth",
            {"allowed_direction": "up", "location": "Synth Intersection"},
            w,
            h,
            scaled_stop_line=sl_cfg,
            scaled_signal_roi=sig_roi,
            scaled_lane_roi=lane_poly,
            scaled_detection_roi=(300, 120, 680, 580),
        )
        self.assertTrue(spatial_model.has_enforcement_ready_corridor)
        self.assertIsNotNone(spatial_model.corridor_bindings[0].post_line_violation_region)

        # Vehicle moves UP cleanly from y2=500 -> 470 -> 445 -> 420 -> 405 inside corridor
        veh_frames = [
            [_FakeBox([450, 420, 530, 500], conf=0.92, cls_id=3, track_id=9)],
            [_FakeBox([450, 390, 530, 470], conf=0.92, cls_id=3, track_id=9)],
            [_FakeBox([450, 365, 530, 445], conf=0.92, cls_id=3, track_id=9)],
            [_FakeBox([450, 340, 530, 420], conf=0.92, cls_id=3, track_id=9)],
            [_FakeBox([450, 325, 530, 405], conf=0.92, cls_id=3, track_id=9)],
        ]

        def _sig_boxes(src):
            sh, sw = src.shape[:2]
            return [_FakeBox([sw * 0.25, sh * 0.20, sw * 0.75, sh * 0.80], conf=0.95, cls_id=1)]

        fake_veh = _SeqDetector(veh_frames, {3: "motorcycle"})
        fake_sig = _SeqDetector([_sig_boxes] * 10, {0: "green", 1: "red", 2: "yellow"})
        fake_plate = _SeqDetector([[_FakeBox([18, 45, 62, 70], conf=0.88, cls_id=0)]] * 5, {0: "plate"})

        engine = ViolationEngine(sl_cfg)
        smoother = SignalStateSmoother(window_size=3, minimum_votes=2)
        vzf = VehicleZoneFilter(lane_poly, "up")
        ledger = VehicleTrackLedger(fps=10.0)
        track_hist: dict = {}
        all_events = []
        last_annotated = None

        fake_models = SimpleNamespace(
            vehicle_detector=fake_veh,
            signal_detector=fake_sig,
            plate_detector=fake_plate,
            stop_line_detector=None,
            device="cpu",
        )
        with patch.object(app_module, "load_models", return_value=fake_models), patch.object(
            app_module,
            "ocr_plate_details",
            return_value={
                "raw_ocr": "59K289426",
                "normalized_ocr": "59-K2 894.26",
                "ocr_confidence": 0.91,
                "validation_status": "format_valid",
                "ocr_reason": "ok",
                "tesseract_calls": 1,
            },
        ):
            for f_idx in range(len(veh_frames)):
                orig = np.full((h, w, 3), 120, dtype=np.uint8)
                orig_copy = orig.copy()
                annotated, evs = app_module.process_traffic_frame(
                    orig,
                    0.25,
                    0.25,
                    640,
                    640,
                    track_history=track_hist,
                    frame_index=f_idx,
                    source_id="synth_job",
                    timestamp_seconds=f_idx * 0.1,
                    stop_line_config=sl_cfg,
                    signal_roi=sig_roi,
                    signal_roi_confirmed=True,
                    vehicle_zone_filter=vzf,
                    spatial_model=spatial_model,
                    track_ledger=ledger,
                    violation_engine=engine,
                    signal_smoother=smoother,
                    use_tracking=True,
                    analysis_mode=False,
                    run_ocr=False,
                )
                # Original frame must never be mutated in place
                self.assertTrue(np.array_equal(orig, orig_copy))
                all_events.extend(evs)
                if evs:
                    last_annotated = annotated

        self.assertEqual(len(all_events), 1)
        ev = all_events[0]
        self.assertEqual(ev["corridor_id"], "cam_e2e_synth_corridor_01")
        self.assertIsNotNone(ev["post_line_violation_region"])
        self.assertEqual(ev["plate"], "59-K2 894.26")
        self.assertIsNotNone(ev["plate_bbox"])
        self.assertEqual(ev["signal_state"], "red")
        self.assertIsNotNone(last_annotated)
        # On-demand plate detector was called ONLY for the confirmed violation (not every frame)
        self.assertEqual(fake_plate.calls, 1)


class TestVisualAcceptanceViolationAnnotation(unittest.TestCase):
    def test_confirmed_violation_visual_layout_and_multi_vehicle_plate_isolation(self) -> None:
        """Verify all 8 mandatory visual acceptance rules & zero plate cross-contamination."""
        frame = np.full((600, 800, 3), 110, dtype=np.uint8)
        orig = frame.copy()
        sl_cfg = StopLineConfig(
            stop_line_ratio=440 / 600,
            stop_line_x1=120,
            stop_line_x2=680,
            stop_line_y1=440,
            stop_line_y2=440,
            direction="up",
            enabled=True,
        )
        # Rule 7: Stop-line segment drawn in RED overlay
        app_module.draw_traffic_zone(frame, stop_line=sl_cfg)
        b_px, g_px, r_px = (int(v) for v in frame[440, 400])
        self.assertGreater(r_px, 200)
        self.assertLess(b_px, 40)
        self.assertLess(g_px, 40)

        # Two distinct confirmed violators with visually distinct plate crops (green vs blue tint)
        plate_car = np.full((36, 110, 3), (40, 220, 40), dtype=np.uint8)
        plate_moto = np.full((42, 76, 3), (220, 60, 40), dtype=np.uint8)

        meta_car = app_module.draw_confirmed_violation_annotation(
            frame,
            bbox=(160, 230, 340, 410),
            class_name="car",
            track_id=10,
            plate_crop=plate_car,
            plate_text="51G-123.45",
            corridor_id="corridor_up_01",
            violation_id=101,
        )
        meta_moto = app_module.draw_confirmed_violation_annotation(
            frame,
            bbox=(450, 250, 580, 400),
            class_name="motorcycle",
            track_id=20,
            plate_crop=plate_moto,
            plate_text="59-K2 894.26",
            corridor_id="corridor_up_01",
            violation_id=102,
        )

        # Rules 1-6: labels, types, distinct non-overlapping plate insets
        self.assertIn("Vượt đèn đỏ", meta_car["header_line1"])
        self.assertEqual(meta_car["header_line2"], "Loại: Car")
        self.assertEqual(meta_car["ocr_display"], "51G-123.45")
        self.assertIsNotNone(meta_car["inset_rect"])

        self.assertIn("Vượt đèn đỏ", meta_moto["header_line1"])
        self.assertEqual(meta_moto["header_line2"], "Loại: Motorcycle")
        self.assertEqual(meta_moto["ocr_display"], "59-K2 894.26")
        self.assertIsNotNone(meta_moto["inset_rect"])

        # Verify Car's inset contains Car's green-tinted plate crop & Moto's inset contains Moto's blue-tinted plate crop
        cx1, cy1, cx2, cy2 = meta_car["inset_rect"]
        mx1, my1, mx2, my2 = meta_moto["inset_rect"]
        car_inset_mid = frame[cy1 + 16, (cx1 + cx2) // 2]
        moto_inset_mid = frame[my1 + 16, (mx1 + mx2) // 2]
        self.assertGreater(int(car_inset_mid[1]), int(car_inset_mid[0]) + 80)  # Green > Blue on Car
        self.assertGreater(int(moto_inset_mid[0]), int(moto_inset_mid[1]) + 80)  # Blue > Green on Moto

        # Verify red bounding box border exists around each vehicle
        # Red vehicle bounding box with 9% visual padding (top border at meta_car/meta_moto bbox[1])
        self.assertGreater(int(frame[meta_car["bbox"][1], 250, 2]), 200)
        self.assertGreater(int(frame[meta_moto["bbox"][1], 515, 2]), 200)
        # Original reference copy remained untouched
        self.assertEqual(int(orig[440, 400, 2]), 110)

    def test_vehicle_entering_zone3_without_violation_never_gets_red_box(self) -> None:
        """Rule: Entering post_line_violation_region alone (no crossing) NEVER triggers red violation annotation."""
        w, h = 800, 600
        lane_poly = (360, 150, 620, 150, 650, 560, 330, 560)
        sl_ep = (340, 440, 640, 440)
        sig_roi = (660, 40, 720, 180)
        sl_cfg = StopLineConfig(
            stop_line_ratio=440 / 600,
            stop_line_x1=sl_ep[0],
            stop_line_x2=sl_ep[2],
            stop_line_y1=sl_ep[1],
            stop_line_y2=sl_ep[3],
            direction="up",
            hysteresis_px=8,
            enabled=True,
        )
        spatial_model = build_spatial_model_from_camera_zone(
            "cam_no_false_red",
            {"allowed_direction": "up"},
            w,
            h,
            scaled_stop_line=sl_cfg,
            scaled_signal_roi=sig_roi,
            scaled_lane_roi=lane_poly,
        )
        # Spawn directly inside Zone 3 (y2=420 -> 405, never before y=440)
        veh_frames = [
            [_FakeBox([450, 340, 530, 420], conf=0.92, cls_id=3, track_id=33)],
            [_FakeBox([450, 325, 530, 405], conf=0.92, cls_id=3, track_id=33)],
        ]
        fake_veh = _SeqDetector(veh_frames, {3: "motorcycle"})
        fake_sig = _SeqDetector(
            [lambda src: [_FakeBox([src.shape[1] * 0.25, src.shape[0] * 0.2, src.shape[1] * 0.75, src.shape[0] * 0.8], conf=0.95, cls_id=1)]] * 4,
            {0: "green", 1: "red", 2: "yellow"},
        )
        fake_plate = _SeqDetector([[]], {0: "plate"})
        fake_models = SimpleNamespace(
            vehicle_detector=fake_veh,
            signal_detector=fake_sig,
            plate_detector=fake_plate,
            stop_line_detector=None,
            device="cpu",
        )
        engine = ViolationEngine(sl_cfg)
        smoother = SignalStateSmoother(3, 2)
        vzf = VehicleZoneFilter(lane_poly, "up")
        ledger = VehicleTrackLedger(fps=10.0)
        hist: dict = {}
        events = []
        with patch.object(app_module, "load_models", return_value=fake_models):
            for idx in range(2):
                img = np.full((h, w, 3), 120, dtype=np.uint8)
                _ann, evs = app_module.process_traffic_frame(
                    img, 0.25, 0.25, 640, 640,
                    track_history=hist, frame_index=idx, source_id="no_false", timestamp_seconds=idx * 0.1,
                    stop_line_config=sl_cfg, signal_roi=sig_roi, signal_roi_confirmed=True,
                    vehicle_zone_filter=vzf, spatial_model=spatial_model, track_ledger=ledger,
                    violation_engine=engine, signal_smoother=smoother, use_tracking=True,
                    analysis_mode=False, run_ocr=False,
                )
                events.extend(evs)
        self.assertEqual(len(events), 0)
        self.assertFalse(hist.get(33, {}).get("crossed", False))
        self.assertEqual(fake_plate.calls, 0)


if __name__ == "__main__":
    unittest.main()
