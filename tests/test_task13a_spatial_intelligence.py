"""Task 13A unit & integration seam tests: Unified Spatial Intelligence & Selective Detection."""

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
from source.media_analysis import MediaAnalysisContext
from source.spatial_intelligence import (
    assess_vehicle_spatial_context,
    build_spatial_model_from_camera_zone,
    build_spatial_model_from_upload_context,
    draw_spatial_intelligence_overlay,
)
from source.vehicle_zones import DetectionFilter, VehicleZoneFilter
from source.violation_engine import StopLineConfig, ViolationEngine


def _confirmed_dual_corridor_context() -> MediaAnalysisContext:
    """Confirmed primary UP corridor + separate crossing LEFT corridor."""
    return MediaAnalysisContext(
        source_path="dual_intersection.mp4",
        width=640,
        height=360,
        fps=15.0,
        frame_count=30,
        vehicle_detection_roi=(40, 80, 600, 355),
        lane_roi=(180, 100, 420, 100, 460, 350, 140, 350),
        signal_roi=(270, 10, 330, 85),
        stop_line=(160, 270, 440, 270),
        allowed_direction="up",
        direction_vector=(300, 300, 300, 160),
        road_y_min_ratio=0.22,
        status="confirmed_by_admin",
        geometry_source="admin_upload_confirmation",
        confirmed_by="admin_13a",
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
                    "endpoints_px": [160, 270, 440, 270],
                    "geometry_status": "validated",
                    "line_type": "validated_stop_line",
                    "line_classification": "stop_line",
                },
            ),
        },
    )


class Task13ASpatialIntelligenceTests(unittest.TestCase):
    def test_01_four_spatial_layers_are_distinct_and_versioned(self):
        ctx = _confirmed_dual_corridor_context()
        model = build_spatial_model_from_upload_context(ctx, config_version=3)
        self.assertIsNotNone(model.road_roi)
        self.assertIsNotNone(model.detection_support_region)
        self.assertIsNotNone(model.confirmed_enforcement_region)
        self.assertEqual(len(model.enforcement_corridors), 2)
        # Road ROI, Detection Support Region, and Confirmed Enforcement Region are distinct typed layers.
        self.assertEqual(model.road_roi.region_type, "road_roi")
        self.assertEqual(model.detection_support_region.region_type, "detection_support_region")
        self.assertEqual(model.confirmed_enforcement_region.region_type, "confirmed_enforcement_region")
        self.assertNotEqual(model.road_roi.geometry, model.confirmed_enforcement_region.geometry)
        self.assertNotEqual(model.detection_support_region.geometry, model.confirmed_enforcement_region.geometry)
        self.assertEqual(model.config_version, 3)
        # Serializable JSON
        payload = ctx.as_dict()
        json.dumps(payload)
        self.assertIn("spatial_model", payload)

    def test_02_corridor_aligned_vehicle_is_kept_and_violation_eligible(self):
        model = build_spatial_model_from_upload_context(_confirmed_dual_corridor_context())
        res = assess_vehicle_spatial_context(
            (260, 210, 330, 290),
            (360, 640, 3),
            model,
            class_name="car",
            track_id=10,
            observed_direction="up",
            seen_frames=5,
        )
        self.assertEqual(res.object_category, "corridor_aligned")
        self.assertEqual(res.associated_corridor_id, "corridor_up_01")
        self.assertTrue(res.keep_for_tracking)
        self.assertTrue(res.eligible_for_violation)

    def test_03_opposing_lane_and_cross_traffic_never_enter_violation_eligibility(self):
        model = build_spatial_model_from_upload_context(_confirmed_dual_corridor_context())
        # Opposing vehicle moving DOWN inside primary UP corridor
        opp = assess_vehicle_spatial_context(
            (260, 210, 330, 290),
            (360, 640, 3),
            model,
            track_id=11,
            observed_direction="down",
            seen_frames=5,
        )
        self.assertEqual(opp.object_category, "opposing_lane")
        self.assertFalse(opp.eligible_for_violation)

        # Cross-traffic vehicle moving LEFT in the crossing corridor (not primary confirmed enforcement)
        cross = assess_vehicle_spatial_context(
            (80, 120, 130, 165),
            (360, 640, 3),
            model,
            track_id=12,
            observed_direction="left",
            seen_frames=6,
        )
        self.assertFalse(cross.eligible_for_violation)
        # Crossing vehicle cutting across primary corridor
        cross_in_primary = assess_vehicle_spatial_context(
            (260, 220, 320, 275),
            (360, 640, 3),
            model,
            track_id=13,
            observed_direction="right",
            seen_frames=6,
        )
        self.assertEqual(cross_in_primary.object_category, "cross_traffic")
        self.assertFalse(cross_in_primary.eligible_for_violation)

    def test_04_off_road_sidewalk_and_noise_boxes_are_classified_and_blocked(self):
        model = build_spatial_model_from_upload_context(_confirmed_dual_corridor_context())
        # Vehicle parked on sidewalk / outside road ROI (x=0..35, y=20..70)
        off_road = assess_vehicle_spatial_context(
            (2, 20, 34, 70),
            (360, 640, 3),
            model,
            track_id=20,
            observed_direction="up",
            seen_frames=4,
        )
        self.assertEqual(off_road.object_category, "off_road_or_sidewalk")
        self.assertFalse(off_road.eligible_for_violation)

        # Extreme aspect-ratio noise box (wire/bar artifact)
        noise = assess_vehicle_spatial_context(
            (250, 220, 410, 232),
            (360, 640, 3),
            model,
            track_id=21,
            observed_direction="up",
            seen_frames=3,
        )
        self.assertEqual(noise.object_category, "noise_box")
        self.assertFalse(noise.keep_for_tracking)
        self.assertFalse(noise.eligible_for_violation)

        # DetectionFilter also rejects extreme aspect noise without dropping normal vehicles
        df = DetectionFilter(lane_roi=(140, 100, 460, 100, 460, 350, 140, 350), enable_perspective_filter=True)
        filtered = df.filter(
            [
                Detection(0, "car", 0.85, (250, 220, 410, 232)),
                Detection(0, "car", 0.88, (260, 200, 330, 280)),
            ],
            (360, 640, 3),
        )
        self.assertEqual(len(filtered.kept), 1)
        self.assertEqual(filtered.counts.get("extreme_aspect_noise"), 1)

    def test_05_distant_valid_motorbike_and_corridor_edge_vehicle_are_preserved(self):
        model = build_spatial_model_from_upload_context(_confirmed_dual_corridor_context())
        # Small valid distant motorbike inside corridor at by_norm=0.35 (y2=126, rel_h=0.05)
        distant = assess_vehicle_spatial_context(
            (290, 108, 308, 126),
            (360, 640, 3),
            model,
            class_name="motorcycle",
            track_id=30,
            observed_direction="up",
            seen_frames=5,
        )
        self.assertEqual(distant.object_category, "distant_valid")
        self.assertTrue(distant.keep_for_tracking)
        self.assertTrue(distant.eligible_for_violation)
        # DetectionFilter ALSO preserves this valid distant motorbike inside the confirmed corridor!
        df = DetectionFilter(lane_roi=(180, 100, 420, 100, 460, 350, 140, 350), enable_perspective_filter=True)
        f_res = df.filter([Detection(1, "motorcycle", 0.78, (290, 108, 308, 126))], (360, 640, 3))
        self.assertEqual(len(f_res.kept), 1)

        # Vehicle straddling corridor right border (bottom-center slightly outside, ~45% overlap, center inside)
        edge = assess_vehicle_spatial_context(
            (405, 220, 475, 310),
            (360, 640, 3),
            model,
            class_name="car",
            track_id=31,
            observed_direction="up",
            seen_frames=5,
        )
        self.assertIn(edge.object_category, {"corridor_edge_valid", "corridor_aligned"})
        self.assertTrue(edge.keep_for_tracking)

    def test_06_occluded_grace_and_pending_direction_keep_track_without_violation(self):
        model = build_spatial_model_from_upload_context(_confirmed_dual_corridor_context())
        occluded = assess_vehicle_spatial_context(
            (95, 220, 138, 300),
            (360, 640, 3),
            model,
            track_id=40,
            observed_direction="up",
            seen_frames=4,
            outside_grace_active=True,
        )
        self.assertEqual(occluded.object_category, "occluded_grace")
        self.assertTrue(occluded.keep_for_tracking)
        self.assertFalse(occluded.eligible_for_violation)

        pending = assess_vehicle_spatial_context(
            (260, 210, 330, 290),
            (360, 640, 3),
            model,
            track_id=41,
            observed_direction=None,
            seen_frames=1,
        )
        self.assertEqual(pending.object_category, "corridor_pending")
        self.assertTrue(pending.keep_for_tracking)
        self.assertFalse(pending.eligible_for_violation)

    def test_07_corridor_binding_never_shares_signal_or_stopline_across_corridors(self):
        ctx = _confirmed_dual_corridor_context()
        model = build_spatial_model_from_upload_context(ctx)
        up_binding = model.binding_for_corridor("corridor_up_01")
        left_binding = model.binding_for_corridor("corridor_left_01")
        self.assertIsNotNone(up_binding)
        self.assertIsNotNone(left_binding)
        # Primary UP corridor is fully bound and enforcement_ready.
        self.assertTrue(up_binding.enforcement_ready)
        self.assertEqual(up_binding.signal_cluster_id, "signal_01")
        self.assertEqual(up_binding.stop_line_id, "stopline_01")
        # Crossing LEFT corridor MUST NOT borrow signal_01 or stopline_01!
        self.assertFalse(left_binding.enforcement_ready)
        self.assertIsNone(left_binding.signal_cluster_id)
        self.assertIsNone(left_binding.stop_line_id)

    def test_08_unconfirmed_upload_retains_all_valid_vehicles_and_has_no_confirmed_region(self):
        unconf = MediaAnalysisContext(
            source_path="unconf.mp4",
            width=640,
            height=360,
            fps=15.0,
            frame_count=20,
            vehicle_detection_roi=(150, 120, 480, 350),
            lane_roi=None,
            signal_roi=(500, 10, 560, 100),
            stop_line=None,
            allowed_direction=None,
            road_y_min_ratio=0.35,
            geometry_status={
                "vehicle_detection_roi": "validated",
                "signal_roi": "validated",
                "lane_roi": "unknown",
                "allowed_direction": "candidate",
                "stop_line": "candidate",
            },
            geometry_confidence={
                "vehicle_detection_roi": 0.98,
                "signal_roi": 0.96,
                "lane_roi": 0.0,
                "allowed_direction": 0.0,
                "stop_line": 0.65,
            },
        )
        model = build_spatial_model_from_upload_context(unconf)
        self.assertIsNone(model.confirmed_enforcement_region)
        self.assertFalse(model.has_enforcement_ready_corridor)
        # Even a vehicle outside the estimated detection_roi is kept for tracking (never dropped) and ineligible for violation.
        veh = assess_vehicle_spatial_context((20, 180, 90, 260), (360, 640, 3), model, track_id=50, seen_frames=3)
        self.assertTrue(veh.keep_for_tracking)
        self.assertFalse(veh.eligible_for_violation)

    def test_09_yolo_c_and_ocr_never_run_for_out_of_corridor_or_non_violating_vehicles(self):
        # Seam test through real process_traffic_frame: vehicle crosses in opposing/out-of-corridor region ->
        # ViolationEngine does not fire -> plate_detector.predict is called ZERO times!
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        stop_cfg = StopLineConfig(stop_line_x1=160, stop_line_y1=240, stop_line_x2=440, stop_line_y2=240, direction="up", enabled=True)
        lane_poly = (160, 100, 440, 100, 460, 350, 140, 350)
        zone_filter = VehicleZoneFilter(lane_poly, "up")
        engine = ViolationEngine(stop_cfg)

        class _Tensor:
            def __init__(self, vals): self._v = list(vals)
            def tolist(self): return list(self._v)

        class _Box:
            def __init__(self, cls_id, xyxy, conf=0.9, tid=None):
                self.cls = [cls_id]; self.xyxy = [_Tensor(xyxy)]; self.conf = [conf]
                self.id = [tid] if tid is not None else None

        class _Res:
            def __init__(self, boxes, names):
                self.boxes = boxes; self.names = names; self.speed = {"preprocess": 0.1, "inference": 0.1, "postprocess": 0.1}

        plate_calls = []

        class _SpyPlateDetector:
            names = {0: "plate"}
            def predict(self, **kwargs):
                plate_calls.append(kwargs)
                return [_Res([], self.names)]

        class _VehDet:
            names = {0: "car"}
            def __init__(self): self.i = 0
            def track(self, **kwargs):
                # Vehicle moving DOWN (opposite of UP) across stop line inside lane!
                y2 = 210 + self.i * 25
                self.i += 1
                return [_Res([_Box(0, (260, y2 - 60, 330, y2), 0.92, tid=99)], self.names)]
            predict = None

        class _SigDet:
            names = {0: "red"}
            def predict(self, **kwargs):
                return [_Res([_Box(0, (280, 20, 320, 70), 0.95)], self.names)]

        fake_models = runtime.LoadedModels(_VehDet(), _SigDet(), _SpyPlateDetector(), None, "cpu")
        with patch.object(runtime, "load_models", return_value=fake_models):
            for fi in range(4):
                _, events = runtime.process_traffic_frame(
                    frame, 0.35, 0.25, 640, 640,
                    frame_index=fi, timestamp_seconds=fi * 0.1,
                    stop_line_config=stop_cfg,
                    signal_roi=(270, 10, 330, 85),
                    signal_roi_confirmed=True,
                    vehicle_zone_filter=zone_filter,
                    violation_engine=engine,
                    use_tracking=True,
                    run_ocr=False,
                )
                self.assertEqual(events, [])
        self.assertEqual(len(plate_calls), 0)

    def test_10_camera_spatial_model_and_12_layer_overlay_render_cleanly(self):
        cam_zone = {
            "reference_width": 640,
            "reference_height": 360,
            "allowed_direction": "up",
            "config_version": 2,
            "updated_at": "2026-11-23T12:00:00Z",
        }
        stop_cfg = StopLineConfig(stop_line_x1=140, stop_line_y1=260, stop_line_x2=500, stop_line_y2=260, direction="up", enabled=True)
        cam_model = build_spatial_model_from_camera_zone(
            "CAM-13A",
            cam_zone,
            640,
            360,
            scaled_stop_line=stop_cfg,
            scaled_signal_roi=(480, 10, 560, 110),
            scaled_lane_roi=(140, 100, 500, 100, 540, 350, 100, 350),
            scaled_detection_roi=(60, 80, 580, 355),
        )
        self.assertTrue(cam_model.geometry_confirmed)
        self.assertTrue(cam_model.has_enforcement_ready_corridor)
        self.assertEqual(cam_model.confirmed_enforcement_region.confirmation_state, "ADMIN_CONFIRMED")

        ctx = _confirmed_dual_corridor_context()
        upload_model = build_spatial_model_from_upload_context(ctx)
        assessments = [
            assess_vehicle_spatial_context((260, 210, 330, 290), (360, 640, 3), upload_model, track_id=1, observed_direction="up", seen_frames=5),
            assess_vehicle_spatial_context((260, 210, 330, 290), (360, 640, 3), upload_model, track_id=2, observed_direction="down", seen_frames=5),
        ]
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        overlay = draw_spatial_intelligence_overlay(frame, upload_model, assessments, context=ctx, frame_index=10)
        self.assertEqual(overlay.shape, frame.shape)
        self.assertGreater(int(overlay.sum()), 0)


if __name__ == "__main__":
    unittest.main()
