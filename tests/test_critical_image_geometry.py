from __future__ import annotations

import unittest

import cv2
import numpy as np

from source.detection_types import Detection
from source.media_analysis import estimate_image_geometry


class TestCriticalImageGeometry(unittest.TestCase):
    def test_estimate_image_geometry_detects_white_stopline_and_rejects_yellow_box_junction(self) -> None:
        img = np.full((600, 800, 3), 110, dtype=np.uint8)
        # Yellow diagonal box junction X in middle (must NOT become stop-line)
        cv2.line(img, (150, 260), (650, 420), (0, 210, 240), 4)
        cv2.line(img, (150, 420), (650, 260), (0, 210, 240), 4)
        # Thick horizontal white stop-line near bottom
        cv2.line(img, (120, 540), (700, 540), (245, 245, 245), 10)

        veh = [Detection(1, "car", 0.9, (360, 390, 460, 500))]
        sigs = [
            Detection(0, "green_light", 0.85, (310, 30, 340, 110), raw_class_name="green"),
            Detection(1, "red_light", 0.80, (520, 30, 550, 110), raw_class_name="red"),
        ]
        geom = estimate_image_geometry(img, veh, sigs, stop_line_detector=None)
        self.assertEqual(geom["approach_id"], "APPROACH-1")
        self.assertEqual(geom["geometry_status"], "NEEDS_GEOMETRY_REVIEW")
        self.assertFalse(geom["is_violation_ready"])
        self.assertEqual(geom["road_roi"]["status"], "ESTIMATED")
        # Task 29D: 2 signals MUST NOT fabricate 2 fake physical lanes!
        self.assertEqual(geom["lane_geometry_status"], "UNKNOWN")
        self.assertEqual(geom["lane_ids"], [])
        self.assertEqual(geom["lanes"], [])
        self.assertEqual(len(geom["movement_ids"]), 2)
        self.assertEqual(len(geom["signal_associations"]), 2)
        for sa in geom["signal_associations"]:
            self.assertEqual(sa["controlled_approach"], "APPROACH-1")
            self.assertIsNone(sa["lane_id"])
            self.assertEqual(sa["status"], "SIGNAL_ASSOCIATION_ESTIMATED")
        self.assertEqual(geom["enforcement_corridor"]["status"], "CANDIDATE")
        self.assertIsNone(geom["enforcement_corridor"]["lane_id"])
        self.assertIsNotNone(geom["stop_line"]["endpoints"])
        self.assertEqual(geom["stop_line"]["status"], "CANDIDATE")
        # Stop-line y should be near 540 (not the yellow X at 260..420)
        sl_y = 0.5 * (geom["stop_line"]["endpoints"][1] + geom["stop_line"]["endpoints"][3])
        self.assertAlmostEqual(sl_y, 540.0, delta=15.0)

    def test_ad_banner_outside_vehicle_or_upper_wall_never_drawn_as_plate(self) -> None:
        from pathlib import Path
        import app as traffic_app

        matches = sorted((Path(traffic_app.BASE_DIR) / "uploads").glob("*94a446f7e031dcb1c8336c4dc3c19c40.jpg"))
        if not matches:
            self.skipTest("Test upload image not present")
        src = matches[0]
        out_p = Path(traffic_app.BASE_DIR, "reports", "task29b_spatial_plate", "_unit_verify.png")
        out_p.parent.mkdir(parents=True, exist_ok=True)
        res = traffic_app.process_image(src, out_p, 0.35, 0.25, 640, 640)
        # Spatial filtering must filter out vehicles outside Road ROI
        sc = res.get("spatial_stage_counts") or {}
        self.assertGreater(sc.get("yolo_a_raw", 0), sc.get("in_road_roi", 0))
        # No LALAMOVE ad text may appear in ocr_results
        for row in res.get("ocr_results") or []:
            self.assertNotIn("LALAM", str(row.get("raw_ocr") or "").upper())


if __name__ == "__main__":
    unittest.main()
