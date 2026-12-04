from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

import app as traffic_app
from source.detection_types import Detection
from source.spatial_intelligence import compute_post_line_violation_region


def _det(cls: str, bbox: tuple[float, float, float, float], conf: float = 0.85, track_id: int | None = None) -> Detection:
    class_id = {"bus": 0, "car": 1, "motorbike": 2, "truck": 3, "green": 0, "red": 1, "yellow": 2}.get(cls, 0)
    return Detection(
        frame_index=0,
        source_id="test",
        timestamp=0.0,
        model_type="signal_detector" if cls in {"red", "yellow", "green"} else "vehicle_detector",
        class_id=class_id,
        class_name=cls,
        confidence=conf,
        bbox=bbox,
        track_id=track_id,
    )


class TestTask14IRecovery(unittest.TestCase):
    def test_geometric_signal_association_rejects_vehicle_taillight_and_lower_road_surface(self) -> None:
        frame_h = 720
        vehicles = [
            _det("motorbike", (500.0, 320.0, 620.0, 460.0), conf=0.88, track_id=1),
            _det("car", (200.0, 480.0, 380.0, 620.0), conf=0.91, track_id=2),
        ]
        road_roi = (100, 300, 1180, 300, 1260, 720, 20, 720)
        signals = [
            _det("red", (580.0, 40.0, 610.0, 95.0), conf=0.82),     # Overhead traffic light -> KEEP
            _det("red", (550.0, 370.0, 575.0, 395.0), conf=0.79),   # Inside motorbike bbox -> REJECT
            _det("red", (280.0, 520.0, 305.0, 545.0), conf=0.86),   # Inside car bbox & lower road -> REJECT
            _det("red", (800.0, 500.0, 825.0, 530.0), conf=0.72),   # Inside lower driving surface of road_roi -> REJECT
        ]
        kept = traffic_app._filter_unconfirmed_signal_detections(
            signals, vehicles, frame_h, signal_roi_confirmed=False, road_roi=road_roi
        )
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].bbox, (580.0, 40.0, 610.0, 95.0))

    def test_signal_roi_geometric_association_does_not_rely_on_fixed_y_ratio(self) -> None:
        # Even if a low-mounted camera has a valid signal_roi at y=430..490, geometric signal_roi keeps it!
        sig_roi = (900, 420, 960, 510)
        signals = [
            _det("red", (915.0, 435.0, 945.0, 485.0), conf=0.85),   # Matches signal_roi -> KEEP
            _det("red", (200.0, 500.0, 220.0, 520.0), conf=0.75),   # Unrelated far box -> REJECT
        ]
        kept = traffic_app._filter_unconfirmed_signal_detections(
            signals, [], 720, signal_roi_confirmed=False, signal_roi=sig_roi
        )
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].bbox, (915.0, 435.0, 945.0, 485.0))

    def test_confirmed_signal_roi_is_not_filtered_by_unconfirmed_guard(self) -> None:
        signals = [_det("red", (580.0, 450.0, 610.0, 490.0), conf=0.82)]
        kept = traffic_app._filter_unconfirmed_signal_detections(
            signals, [], 720, signal_roi_confirmed=True
        )
        self.assertEqual(len(kept), 1)

    def test_post_line_violation_region_perspective_scaled_inside_corridor(self) -> None:
        corridor = (300, 260, 700, 260, 760, 680, 240, 680)
        stop_line = (100, 520, 950, 520)
        zone = compute_post_line_violation_region(
            stop_line, corridor, "up", width=1280, height=720
        )
        self.assertIsNotNone(zone)
        xs = zone[0::2]
        ys = zone[1::2]
        self.assertGreaterEqual(min(xs), 250)
        self.assertLessEqual(max(xs), 750)
        self.assertLess(min(ys), 500)

    def test_final_ui_contract_hides_geometry_review_renames_nav_and_moves_camera_config(self) -> None:
        html = Path(traffic_app.BASE_DIR, "templates", "index.html").read_text(encoding="utf-8")
        # Geometry Review hidden unconditionally in AI Upload tab (both public & admin)
        self.assertIn("if (panel) panel.hidden = true;", html)
        self.assertIn("Không đủ dữ liệu để xác minh vi phạm trên video này.", html)
        # Navigation renamed to Hồ sơ vi phạm & PDF export present
        self.assertIn("Hồ sơ vi phạm", html)
        self.assertIn("Xuất biên bản PDF", html)
        # Representative frame timestamp & crossing direction dropdown removed from Camera config
        self.assertNotIn('id="roiFrameTime"', html)
        self.assertNotIn('id="roiDirection"', html)
        # Camera config lives inside #cameras, NOT inside #admin
        cameras_idx = html.index('id="cameras"')
        admin_idx = html.index('id="admin"')
        roi_canvas_idx = html.index('id="roiCanvas"')
        self.assertGreater(roi_canvas_idx, cameras_idx)
        self.assertLess(roi_canvas_idx, admin_idx)

    def test_pdf_violation_report_requires_admin_and_renders_valid_pdf(self) -> None:
        client = traffic_app.app.test_client()
        # Public user blocked
        resp_pub = client.get("/api/admin/violations/1/report.pdf")
        self.assertEqual(resp_pub.status_code, 403)
        # Render PDF bytes directly with sample record
        sample = {
            "id": 99,
            "violation_time": "2026-11-26 12:00:00",
            "camera_id": "CAM-01",
            "location": "Ngã tư QL29",
            "reason": "Vượt đèn đỏ",
            "vehicle_type": "car",
            "plate": "47A-355.30",
            "signal_state_at_crossing": "red",
            "crossing_timestamp_seconds": 1.203,
            "status": "verified",
        }
        pdf_bytes = traffic_app._render_violation_report_pdf(sample)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_bytes), 2000)

    def test_normal_tracked_video_suppresses_raw_normal_vehicle_boxes_and_records_diagnostics(self) -> None:
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        mock_box = SimpleNamespace(
            xyxy=[np.array([260.0, 200.0, 340.0, 290.0])],
            conf=[np.array(0.90)],
            cls=[np.array(1)],
            id=[np.array(7)],
        )
        mock_res_a = SimpleNamespace(
            boxes=[mock_box],
            names={0: "bus", 1: "car", 2: "motorbike", 3: "truck"},
            speed={"preprocess": 0.1, "inference": 1.0, "postprocess": 0.1},
        )
        mock_res_b = SimpleNamespace(
            boxes=[],
            names={0: "green", 1: "red", 2: "yellow"},
            speed={"preprocess": 0.1, "inference": 1.0, "postprocess": 0.1},
        )
        veh_det = MagicMock()
        veh_det.track.return_value = [mock_res_a]
        sig_det = MagicMock()
        sig_det.predict.return_value = [mock_res_b]
        plate_det = MagicMock()
        loaded = SimpleNamespace(
            vehicle_detector=veh_det,
            signal_detector=sig_det,
            plate_detector=plate_det,
            device="cpu",
        )
        meta: dict = {}
        with patch.object(traffic_app, "load_models", return_value=loaded):
            out_normal, _ = traffic_app.process_traffic_frame(
                frame=frame.copy(),
                conf_a=0.25,
                conf_b=0.25,
                imgsz_a=640,
                imgsz_b=640,
                track_history={},
                frame_index=0,
                timestamp_seconds=0.0,
                use_tracking=True,
                show_debug_overlay=False,
                run_ocr=False,
                frame_metadata=meta,
            )
            out_debug, _ = traffic_app.process_traffic_frame(
                frame=frame.copy(),
                conf_a=0.25,
                conf_b=0.25,
                imgsz_a=640,
                imgsz_b=640,
                track_history={},
                frame_index=0,
                timestamp_seconds=0.0,
                use_tracking=True,
                show_debug_overlay=True,
                run_ocr=False,
            )
        roi_normal = out_normal[195:295, 255:345]
        roi_debug = out_debug[195:295, 255:345]
        self.assertEqual(int(roi_normal.sum()), 0)
        self.assertGreater(int(roi_debug.sum()), 0)
        self.assertIn("raw_diagnostics", meta)
        self.assertEqual(meta["raw_diagnostics"]["yolo_a_raw_count"], 1)


if __name__ == "__main__":
    unittest.main()
