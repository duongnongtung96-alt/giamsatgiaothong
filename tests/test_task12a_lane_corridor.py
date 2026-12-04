"""Task 12A mandatory tests: Lane Polygon, Trajectory Grouping, Multi-Corridor Direction & Vector."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from source.media_analysis import (
    _build_corridors_for_direction,
    _build_perspective_lane_polygon,
    _candidate_lane_geometry,
    _compute_direction_vector_from_tracks,
    estimate_upload_context,
    validate_confirmed_geometry,
)
from source.vehicle_zones import DetectionFilter
from source.detection_types import Detection


def _make_track(
    points: list[tuple[float, float]],
    *,
    class_name: str = "motorbike",
    half_w: float = 0.02,
    box_h: float = 0.08,
    start_sample: int = 0,
) -> dict:
    return {
        "class_name": class_name,
        "observations": [
            {
                "sample_index": start_sample + idx,
                "bbox": [max(0.0, cx - half_w), max(0.0, by - box_h), min(1.0, cx + half_w), min(1.0, by)],
            }
            for idx, (cx, by) in enumerate(points)
        ],
    }


class Task12ALaneCorridorTests(unittest.TestCase):
    # 1. Same direction, staggered lateral starting positions -> MUST NOT fragment into tiny overlapping sub-corridors
    def test_01_same_direction_staggered_starts_group_into_single_coherent_corridor(self):
        # 12 motorbikes moving UP across continuous adjacent x-positions [0.34..0.56] (step 0.02)
        tracks = [
            _make_track([(0.34 + i * 0.02, 0.90 - s * 0.08) for s in range(6)], start_sample=(i % 3))
            for i in range(12)
        ]
        lane_cands, dir_cands, selected, all_corridors = _candidate_lane_geometry(
            tracks, [], sampled_frames=24, width=768, height=576, road_y_min=0.25
        )
        self.assertEqual(selected, "up")
        up_corridors = [c for c in all_corridors if c["direction"] == "up"]
        self.assertEqual(len(up_corridors), 1, f"Continuous stream should not fragment: {up_corridors}")
        self.assertEqual(up_corridors[0]["track_count"], 12)
        self.assertEqual(up_corridors[0]["direction_status"], "validated")
        self.assertEqual(up_corridors[0]["corridor_role"], "primary")
        self.assertIsNotNone(up_corridors[0]["direction_vector"])

    # 2. Two intersecting directions (UP main stream + localized LEFT crossing branch) -> MUST NOT merge; both preserved
    def test_02_two_intersecting_directions_remain_separate_and_both_preserved(self):
        up_tracks = [
            _make_track([(0.36 + i * 0.025, 0.92 - s * 0.09) for s in range(6)], start_sample=(i % 2))
            for i in range(12)
        ]
        # Localized horizontal cross-road at top intersection band y=[0.28..0.33]
        left_tracks = [
            _make_track([(0.72 - s * 0.06, 0.29 + (i % 3) * 0.015) for s in range(5)], class_name="car", start_sample=(i % 3))
            for i in range(8)
        ]
        lane_cands, dir_cands, selected, all_corridors = _candidate_lane_geometry(
            up_tracks + left_tracks, [], sampled_frames=24, width=768, height=576, road_y_min=0.22
        )
        self.assertEqual(selected, "up")
        by_dir = {c["direction"]: c for c in all_corridors}
        self.assertIn("up", by_dir)
        self.assertIn("left", by_dir)
        self.assertEqual(by_dir["up"]["track_count"], 12)
        self.assertEqual(by_dir["left"]["track_count"], 8)
        # Localized intersection crossing does not crush the primary UP corridor agreement!
        self.assertGreaterEqual(by_dir["up"]["corridor_agreement"], 0.80)
        self.assertEqual(by_dir["up"]["direction_status"], "validated")
        self.assertEqual(by_dir["up"]["corridor_role"], "primary")
        self.assertEqual(by_dir["left"]["corridor_role"], "crossing")

    # 3. One strong corridor + one weak corridor -> strong NEVER confirms weak
    def test_03_strong_corridor_never_confirms_weak_corridor(self):
        strong_up = [
            _make_track([(0.40 + i * 0.02, 0.90 - s * 0.08) for s in range(6)])
            for i in range(10)
        ]
        weak_right = [
            _make_track([(0.10 + s * 0.05, 0.72 + i * 0.02) for s in range(4)])
            for i in range(2)
        ]
        _, _, selected, all_corridors = _candidate_lane_geometry(
            strong_up + weak_right, [], sampled_frames=24, width=640, height=360
        )
        self.assertEqual(selected, "up")
        by_dir = {c["direction"]: c for c in all_corridors}
        self.assertEqual(by_dir["up"]["direction_status"], "validated")
        self.assertEqual(by_dir["right"]["direction_status"], "pending")
        self.assertEqual(by_dir["right"]["corridor_role"], "noise_or_insufficient")
        self.assertIsNone(by_dir["right"]["direction_vector"])

    # 4. Stationary / red-light waiting vehicles -> MUST NOT generate fake direction or vector
    def test_04_stationary_vehicles_never_generate_direction_or_vector(self):
        stationary = [
            _make_track([(0.30 + i * 0.05, 0.70 + (s % 2) * 0.002) for s in range(8)], class_name="car")
            for i in range(8)
        ]
        lane_cands, dir_cands, selected, all_corridors = _candidate_lane_geometry(
            stationary, [], sampled_frames=24, width=640, height=360
        )
        self.assertIsNone(selected)
        self.assertEqual(lane_cands, [])
        self.assertEqual(dir_cands, [])
        self.assertEqual(all_corridors, [])
        vec, unit, cons = _compute_direction_vector_from_tracks(stationary, "up", 640, 360)
        self.assertIsNone(vec)
        self.assertIsNone(unit)
        self.assertEqual(cons, 0.0)

    # 5. Noisy / jittery trajectories -> MUST NOT produce bogus direction vector
    def test_05_noisy_trajectories_rejected_for_direction_vector(self):
        zigzag = [(0.50, 0.75), (0.68, 0.62), (0.32, 0.70), (0.69, 0.58), (0.35, 0.65), (0.52, 0.60)]
        noisy_tracks = [_make_track(zigzag) for _ in range(6)]
        vec, unit, cons = _compute_direction_vector_from_tracks(noisy_tracks, "up", 640, 360)
        self.assertIsNone(vec)
        self.assertIsNone(unit)

        # Opposing tracks mixed in same spatial zone -> low agreement, never validated!
        opposing_up = [_make_track([(0.45 + i * 0.02, 0.85 - s * 0.08) for s in range(5)]) for i in range(6)]
        opposing_down = [_make_track([(0.45 + i * 0.02, 0.35 + s * 0.08) for s in range(5)]) for i in range(6)]
        _, _, selected, all_corridors = _candidate_lane_geometry(
            opposing_up + opposing_down, [], sampled_frames=24, width=640, height=360
        )
        self.assertIsNone(selected)
        self.assertTrue(all(c["direction_status"] != "validated" for c in all_corridors))

    # 6. Insufficient data (1-2 short tracks) -> stays pending/unknown, no lane_roi
    def test_06_insufficient_data_stays_pending_or_unknown(self):
        sparse = [_make_track([(0.50, 0.85 - s * 0.05) for s in range(3)])]
        lane_cands, dir_cands, selected, all_corridors = _candidate_lane_geometry(
            sparse, [], sampled_frames=24, width=640, height=360
        )
        self.assertIsNone(selected)
        self.assertEqual(lane_cands, [])
        self.assertEqual(all_corridors[0]["direction_status"], "pending")

    # 7. Direction vector strictly consistent with direction label & validate_confirmed_geometry across all 4 directions
    def test_07_direction_vector_consistent_with_label_and_jitter_resilient(self):
        # Add mild single-frame endpoint jitter on a 6-observation track; median-endpoint displacement must stay clean!
        cases = {
            "up": [[(0.50 + i * 0.02 + (0.015 if s == 5 else 0.0), 0.88 - s * 0.09) for s in range(6)] for i in range(4)],
            "down": [[(0.50 + i * 0.02, 0.22 + s * 0.09) for s in range(6)] for i in range(4)],
            "left": [[(0.85 - s * 0.09, 0.48 + i * 0.02) for s in range(6)] for i in range(4)],
            "right": [[(0.15 + s * 0.09, 0.48 + i * 0.02) for s in range(6)] for i in range(4)],
        }
        for direction, pts_list in cases.items():
            tracks = [_make_track(pts) for pts in pts_list]
            vec, unit, cons = _compute_direction_vector_from_tracks(tracks, direction, 768, 576)
            self.assertIsNotNone(vec)
            self.assertGreaterEqual(cons, 0.85)
            dx, dy = vec[2] - vec[0], vec[3] - vec[1]
            derived = ("right" if dx > 0 else "left") if abs(dx) >= abs(dy) else ("down" if dy > 0 else "up")
            self.assertEqual(derived, direction)
            validated = validate_confirmed_geometry({
                "vehicle_detection_roi": [10, 10, 758, 566],
                "signal_roi": [600, 20, 700, 150],
                "lane_roi": [100, 150, 600, 150, 600, 520, 100, 520],
                "stop_line": [100, 420, 600, 420] if direction in {"up", "down"} else [380, 150, 380, 520],
                "allowed_direction": direction,
                "direction_vector": list(vec),
            }, 768, 576)
            self.assertEqual(validated["direction_vector"], vec)

    # 8. Perspective lane polygon excludes sky/off-road regions & tapers with road depth (not a raw bbox envelope)
    def test_08_perspective_lane_polygon_excludes_sky_and_tapers_with_perspective(self):
        # Perspective tracks: narrower at far end (y=0.35, x in [0.44..0.52]), wider near camera (y=0.92, x in [0.30..0.68])
        tracks = [
            _make_track(
                [(0.32 + i * 0.06 - s * (0.015 * (i - 2.5)), 0.92 - s * 0.11) for s in range(6)],
                class_name="car", half_w=0.03, box_h=0.22,  # tall box whose roof reaches y=0.15 (sky!)
            )
            for i in range(6)
        ]
        poly = _build_perspective_lane_polygon(tracks, "up", vehicle_extent=0.06, road_y_min=0.32)
        top_l, top_y, top_r, _, bot_r, bot_y, bot_l, _ = poly
        # Top edge must stay on road surface (>= road_y_min=0.32), NOT dragged to car roof y=0.15!
        self.assertGreaterEqual(top_y, 0.32)
        # Near-camera width must be wider than far-end width (perspective trapezoid, not raw bbox rectangle)!
        top_width = top_r - top_l
        bot_width = bot_r - bot_l
        self.assertGreater(bot_width, top_width)

    # 9. Valid edge vehicles near frame boundary are NOT clipped by perspective lane polygon or unconfirmed fallback
    def test_09_edge_vehicles_not_clipped_by_lane_polygon_or_unconfirmed_filter(self):
        # Valid vehicles running near the right edge of the frame (x=0.88..0.96)
        edge_tracks = [
            _make_track([(0.88 + (i % 3) * 0.03, 0.90 - s * 0.08) for s in range(5)], half_w=0.025)
            for i in range(6)
        ]
        poly = _build_perspective_lane_polygon(edge_tracks, "up", vehicle_extent=0.05, road_y_min=0.25)
        poly_px = tuple(round(v * (640 if idx % 2 == 0 else 360)) for idx, v in enumerate(poly))
        df = DetectionFilter(lane_roi=poly_px, enable_perspective_filter=True)
        edge_det = Detection(0, "motorbike", 0.9, (575.0, 220.0, 625.0, 310.0), track_id=9)
        res = df.filter([edge_det], (360, 640, 3))
        self.assertEqual(len(res.kept), 1, f"Edge vehicle should not be clipped: {res.rejected}")


if __name__ == "__main__":
    unittest.main()
