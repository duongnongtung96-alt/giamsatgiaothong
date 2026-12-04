"""Task 14D focused verification tests for Blockers A, B, and C."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import app as app_module
from source.detection_types import Detection
from source.media_analysis import (
    MediaAnalysisContext,
    _detect_active_content_bbox,
    confirm_media_context,
    validate_confirmed_geometry,
    write_geometry_artifacts,
)
from source.vehicle_zones import VehicleZoneFilter, evaluate_bbox_in_roi
from source.violation_engine import StopLineConfig, ViolationEngine


class TestTask14DBlockers(unittest.TestCase):
    def test_blocker_a_pillarbox_detection_and_geometry_artifacts_guarantee_frames(self) -> None:
        # Frame with 140px black pillarbox left & right
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        frame[:, 140:500] = 120
        ax1, ay1, ax2, ay2 = _detect_active_content_bbox(frame)
        self.assertEqual((ax1, ay1, ax2, ay2), (140, 0, 500, 360))

        # write_geometry_artifacts writes JSON + overlay MP4 + >=3 fallback evidence frames even when evidence_frames=()
        with tempfile.TemporaryDirectory(prefix="t14d_art_") as tmpdir:
            tmp = Path(tmpdir)
            vid = tmp / "sample.mp4"
            w = cv2.VideoWriter(str(vid), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 240))
            for _ in range(6):
                w.write(np.full((240, 320, 3), 90, dtype=np.uint8))
            w.release()
            ctx = MediaAnalysisContext(
                source_path=str(vid), width=320, height=240, fps=10.0, frame_count=6,
                vehicle_detection_roi=None, lane_roi=None, signal_roi=None, stop_line=None,
                allowed_direction=None, status="uncertain", limitations=(), sampled_frames=6,
                vehicle_samples=0, signal_samples=0, geometry_confidence={}, geometry_status={},
                evidence_frames=(),
            )
            info = write_geometry_artifacts(vid, ctx, tmp / "out")
            self.assertTrue(Path(info["json"]).is_file())
            self.assertTrue(info["overlay_video"] and Path(info["overlay_video"]).is_file())
            self.assertGreaterEqual(len(info["evidence_frames"]), 3)

    def test_blocker_a_confirm_media_context_clears_stale_corridor_directions(self) -> None:
        ctx = MediaAnalysisContext(
            source_path="demo.mp4", width=1280, height=720, fps=25.0, frame_count=50,
            vehicle_detection_roi=None, lane_roi=None, signal_roi=None, stop_line=None,
            allowed_direction=None, status="uncertain", limitations=(), sampled_frames=10,
            vehicle_samples=10, signal_samples=10, geometry_confidence={}, geometry_status={},
            corridor_directions=({"corridor_id": "stale_01", "direction": "up", "polygon_px": [0, 0, 10, 0, 10, 10, 0, 10]},),
        )
        validated = validate_confirmed_geometry(
            {
                "stop_line": [500, 650, 900, 650],
                "signal_roi": [560, 10, 630, 100],
                "lane_roi": [500, 250, 900, 250, 950, 720, 480, 720],
                "allowed_direction": "up",
                "direction_vector": [700, 700, 700, 550],
                "vehicle_detection_roi": [0, 0, 1280, 720],
            },
            1280,
            720,
        )
        confirmed = confirm_media_context(ctx, validated, confirmed_by="admin")
        self.assertEqual(confirmed.corridor_directions, ())
        self.assertEqual(confirmed.target_corridors, ())

    def test_blocker_b_wide_vehicle_edge_straddle_and_diagonal_approach(self) -> None:
        lane_poly = (535, 250, 870, 250, 1020, 720, 490, 720)
        # Wide MPV (284px wide) at f=60 (y2=700, 40px before stop_line y=660) with right wheel inside x>=490
        ev = evaluate_bbox_in_roi((315.0, 478.0, 599.0, 700.0), lane_poly)
        self.assertTrue(ev.accepted)

        # Diagonal-up approach (dy=-30, dx=+28) must be classified as 'up', not 'cross_traffic'
        zf = VehicleZoneFilter(lane_roi=(200, 200, 900, 200, 950, 720, 180, 720), allowed_direction="up")
        zf.update(1, (300.0, 500.0, 500.0, 700.0), 0)
        zf.update(1, (314.0, 485.0, 514.0, 685.0), 1)
        dec = zf.update(1, (328.0, 470.0, 528.0, 670.0), 2)
        self.assertEqual(dec.status, "allowed_direction")

        # Wide vehicle crossing stop-line slightly left of endpoint (projection=-0.024) with right wheel inside [0, 1]
        cfg = StopLineConfig(stop_line_x1=500, stop_line_y1=660, stop_line_x2=995, stop_line_y2=660, direction="up", enabled=True)
        eng = ViolationEngine(cfg)
        eng.observe_signal(0, "red")
        eng.observe_signal(1, "red")
        eng.observe_signal(2, "red")
        d0 = Detection(class_id=0, class_name="car", confidence=0.92, bbox=(353.0, 463.0, 615.0, 675.0), track_id=2, frame_index=0, timestamp=0.0)
        d1 = Detection(class_id=0, class_name="car", confidence=0.92, bbox=(362.0, 456.0, 623.0, 648.0), track_id=2, frame_index=1, timestamp=0.1)
        self.assertFalse(eng.evaluate(d0, signal_state="red", frame_shape=(720, 1280, 3), journey_id=2, direction_allowed=True))
        self.assertTrue(eng.evaluate(d1, signal_state="red", frame_shape=(720, 1280, 3), journey_id=2, direction_allowed=True))

    def test_blocker_c_auxiliary_teal_blue_placard_rejected(self) -> None:
        # Synthetic teal-blue 'TẬP LÁI' placard (BGR ~ (130, 110, 40) -> HSV H~95, S~176, V~130) at bottom bumper rel_y=0.83
        placard = np.full((32, 60, 3), (130, 110, 40), dtype=np.uint8)
        is_aux, meta = app_module._is_auxiliary_blue_placard(
            placard, bbox=(75, 165, 135, 197), vehicle_shape=(216, 200, 3), conf=0.42
        )
        self.assertTrue(is_aux)
        self.assertGreater(meta["blue_ratio"], 0.80)

        # Genuine white license plate at same position must NOT be rejected
        white_plate = np.full((32, 60, 3), (235, 235, 235), dtype=np.uint8)
        is_aux_w, _ = app_module._is_auxiliary_blue_placard(
            white_plate, bbox=(75, 165, 135, 197), vehicle_shape=(216, 200, 3), conf=0.42
        )
        self.assertFalse(is_aux_w)


if __name__ == "__main__":
    unittest.main()
