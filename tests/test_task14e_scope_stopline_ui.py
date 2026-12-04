"""Task 14E focused regression tests:
- Road topology classification (one_way / two_way / multi_approach / unknown)
- Perspective Road ROI scope filtering (excluding far-horizon & sidewalk/shopfront boxes)
- Stop-line & Zone 3 overlay rendering (confirmed solid RED vs unconfirmed candidate/unknown)
- Violation-Only Result UI contract (no normal vehicle rows, no 'Trạng thái nhận dạng', 6-column table)
"""
from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np

import app as app_module
from source.media_analysis import (
    MediaAnalysisContext,
    classify_road_topology,
    confirm_media_context,
    validate_confirmed_geometry,
)
from source.spatial_intelligence import (
    assess_vehicle_spatial_context,
    build_spatial_model_from_upload_context,
)


def _make_track(direction: str, *, offset_x: float = 0.5, offset_y: float = 0.6) -> dict:
    """Create a 5-observation normalized track moving cleanly in `direction`."""
    steps = {
        "up": (0.0, -0.04),
        "down": (0.0, 0.04),
        "left": (-0.04, 0.0),
        "right": (0.04, 0.0),
    }[direction]
    obs = []
    for i in range(5):
        cx = max(0.08, min(0.92, offset_x + steps[0] * i))
        cy = max(0.20, min(0.95, offset_y + steps[1] * i))
        obs.append({
            "sample_index": i,
            "bbox": (cx - 0.03, cy - 0.08, cx + 0.03, cy),
        })
    return {"class_name": "car", "observations": obs}


class TestTask14ERoadTopology(unittest.TestCase):
    def test_classify_one_way(self) -> None:
        tracks = [_make_track("up", offset_x=0.45, offset_y=0.80), _make_track("up", offset_x=0.58, offset_y=0.78)]
        self.assertEqual(classify_road_topology(tracks), "one_way")

    def test_classify_two_way(self) -> None:
        tracks = [
            _make_track("up", offset_x=0.60, offset_y=0.80),
            _make_track("down", offset_x=0.35, offset_y=0.45),
        ]
        self.assertEqual(classify_road_topology(tracks), "two_way")

    def test_classify_multi_approach(self) -> None:
        tracks = [
            _make_track("up", offset_x=0.55, offset_y=0.80),
            _make_track("right", offset_x=0.30, offset_y=0.55),
        ]
        self.assertEqual(classify_road_topology(tracks), "multi_approach")

    def test_classify_unknown_when_insufficient(self) -> None:
        self.assertEqual(classify_road_topology([]), "unknown")
        self.assertEqual(classify_road_topology([_make_track("up")]), "unknown")


class TestTask14ERoadScopeFiltering(unittest.TestCase):
    def _build_unconfirmed_398_like_context(self) -> MediaAnalysisContext:
        return MediaAnalysisContext(
            source_path="upload_test_398.mp4",
            width=1280,
            height=720,
            fps=25.0,
            frame_count=150,
            status="incomplete",
            vehicle_detection_roi=(64, 130, 1087, 720),
            road_y_min_ratio=0.18,
            road_topology="two_way",
            active_content_bbox=(155, 0, 1125, 720),
            geometry_status={
                "vehicle_detection_roi": "candidate",
                "signal_roi": "candidate",
                "lane_roi": "unknown",
                "stop_line": "unknown",
                "allowed_direction": "unknown",
            },
        )

    def test_perspective_road_roi_strips_pillarbox_sidewalk_and_horizon(self) -> None:
        ctx = self._build_unconfirmed_398_like_context()
        sm = build_spatial_model_from_upload_context(ctx)
        self.assertIsNotNone(sm.road_roi)
        poly = sm.road_roi.geometry
        self.assertEqual(len(poly), 8)
        top_l, top_y, top_r, _, bot_r, bot_y, bot_l, _ = poly
        # Top edge excludes sky/horizon (must be >= 36% of 720 = 259px)
        self.assertGreaterEqual(top_y, 250)
        # Perspective trapezoid narrows near the horizon vs bottom
        self.assertGreater(top_l, bot_l)
        self.assertLess(top_r, bot_r)
        # Active pillarbox margins respected
        self.assertGreaterEqual(bot_l, 155)
        self.assertLessEqual(bot_r, 1125)

    def test_rejects_sidewalk_shopfront_and_far_horizon_keeps_foreground_road_vehicle(self) -> None:
        ctx = self._build_unconfirmed_398_like_context()
        sm = build_spatial_model_from_upload_context(ctx)

        # Left sidewalk blue shop sign from user's screenshot [155, 290, 193, 333]
        sidewalk = assess_vehicle_spatial_context(
            (155, 290, 193, 333), (720, 1280, 3), sm, class_name="car"
        )
        self.assertEqual(sidewalk.object_category, "off_road_or_sidewalk")
        self.assertFalse(sidewalk.keep_for_tracking)

        # Far-horizon car outside monitoring scope [625, 81, 666, 131]
        far_car = assess_vehicle_spatial_context(
            (625, 81, 666, 131), (720, 1280, 3), sm, class_name="car"
        )
        self.assertEqual(far_car.object_category, "off_road_or_sidewalk")
        self.assertFalse(far_car.keep_for_tracking)

        # Foreground road vehicle on drivable surface [530, 540, 650, 680]
        fg_car = assess_vehicle_spatial_context(
            (530, 540, 650, 680), (720, 1280, 3), sm, class_name="car", seen_frames=4
        )
        self.assertTrue(fg_car.keep_for_tracking)
        self.assertIn(fg_car.object_category, {"corridor_pending", "approaching", "waiting", "distant_valid", "in_monitoring_corridor"})

    def test_confirmed_corridor_still_keeps_distant_valid_motorcycle(self) -> None:
        ctx = self._build_unconfirmed_398_like_context()
        validated = validate_confirmed_geometry(
            {
                "stop_line": [340, 480, 920, 480],
                "signal_roi": [560, 60, 660, 160],
                "lane_roi": [380, 260, 880, 260, 980, 710, 280, 710],
                "allowed_direction": "up",
                "direction_vector": [620, 640, 620, 360],
                "vehicle_detection_roi": [0, 0, 1280, 720],
            },
            1280,
            720,
        )
        conf_ctx = confirm_media_context(ctx, validated, confirmed_by="qa_test")
        sm_conf = build_spatial_model_from_upload_context(conf_ctx)
        # Small distant motorcycle strictly inside the confirmed corridor
        moto = assess_vehicle_spatial_context(
            (610, 285, 642, 335), (720, 1280, 3), sm_conf, class_name="motorcycle", seen_frames=5
        )
        self.assertTrue(moto.keep_for_tracking)


class TestTask14EStopLineOverlays(unittest.TestCase):
    def test_dashed_draw_helpers_modify_frame(self) -> None:
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        app_module._draw_dashed_line(frame, (100, 220), (520, 220), (0, 210, 255), thickness=2)
        self.assertGreater(int(frame.sum()), 0)

        frame2 = np.zeros((360, 640, 3), dtype=np.uint8)
        app_module._draw_dashed_polygon(
            frame2,
            np.array([[200, 120], [440, 120], [540, 350], [100, 350]], dtype=np.int32),
            (190, 215, 110),
            thickness=2,
        )
        self.assertGreater(int(frame2.sum()), 0)

    def test_candidate_stop_line_attached_to_unconfirmed_spatial_model(self) -> None:
        ctx = MediaAnalysisContext(
            source_path="upload_cand_sl.mp4",
            width=1280,
            height=720,
            fps=25.0,
            frame_count=100,
            status="incomplete",
            stop_line_candidates=((350, 500, 900, 500),),
            geometry_candidates={
                "stop_line": (
                    {
                        "stop_line_id": "sl_cand_01",
                        "endpoints_px": [350, 500, 900, 500],
                        "line_classification": "stop_line",
                        "geometry_status": "candidate",
                    },
                ),
            },
            allowed_direction="up",
            geometry_status={"stop_line": "candidate"},
        )
        sm = build_spatial_model_from_upload_context(ctx)
        self.assertEqual(sm.candidate_stop_line, (350, 500, 900, 500))
        self.assertIsNotNone(sm.candidate_post_line_region)


class TestTask14EViolationOnlyUI(unittest.TestCase):
    def test_public_html_has_violation_only_table_contract(self) -> None:
        client = app_module.app.test_client()
        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Exact section heading required by Task 14E
        self.assertIn("Kết quả nhận diện giao thông", html)
        # Empty state when 0 confirmed violations
        self.assertIn("Không phát hiện phương tiện vượt đèn đỏ.", html)
        # Exact 5 columns (Task 18: Chi tiết & Xem hồ sơ removed from AI Recognition tab)
        for col in ("<th>STT</th>", "<th>Thời gian</th>", "<th>Phương tiện</th>", "<th>Biển số</th>", "<th>Chứng cứ</th>"):
            self.assertIn(col, html)
        self.assertNotIn("<th>Chi tiết</th>", html)
        # Forbidden generic recognition column removed completely
        self.assertNotIn("Trạng thái nhận dạng", html)
        # Confirmed violation filter and vehicle crop wired; detail modal stays in Admin tab only
        self.assertIn("isConfirmedRedLightViolation", html)
        self.assertIn("renderRecognitionResults(job.stats?.violation_events || [])", html)
        self.assertIn("evidence-thumb", html)
        self.assertNotIn("data-event-detail", html)
        # Class preserved for backwards compatibility
        self.assertIn("recognition-table", html)


if __name__ == "__main__":
    unittest.main()
