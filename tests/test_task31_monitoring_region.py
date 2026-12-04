from __future__ import annotations

from pathlib import Path
import unittest

import cv2
import numpy as np

import app as traffic_app
from source.detection_types import Detection
from source.media_analysis import estimate_image_geometry
from source.vehicle_zones import DetectionFilter


class TestTask31MonitoringRegion(unittest.TestCase):
    def test_estimate_image_geometry_defines_four_explicit_monitoring_boundaries(self) -> None:
        img = np.full((600, 800, 3), 100, dtype=np.uint8)
        cv2.line(img, (120, 520), (700, 520), (245, 245, 245), 10)
        sigs = [Detection(0, "red_light", 0.90, (360, 30, 390, 110), raw_class_name="red")]
        veh = [Detection(1, "car", 0.92, (360, 380, 480, 500))]

        geom = estimate_image_geometry(img, veh, sigs, stop_line_detector=None)
        mr = geom.get("monitoring_region")
        self.assertIsNotNone(mr)
        self.assertEqual(mr["monitoring_region_id"], "MON-1")
        self.assertEqual(mr["approach_id"], "APPROACH-1")
        self.assertEqual(mr["status"], "CANDIDATE")
        self.assertEqual(len(mr["polygon"]), 4)
        boundaries = mr["boundaries"]
        for key in ("left_boundary", "right_boundary", "upstream_boundary", "stop_line_boundary"):
            self.assertIn(key, boundaries)
        # Upstream boundary must be strictly below road_top_y (does NOT extend to horizon)
        road_top_y = geom["road_roi"]["polygon"][0][1]
        self.assertGreater(mr["upstream_boundary_y"], road_top_y)
        self.assertGreater(mr["stop_line_y"], mr["upstream_boundary_y"])

    def test_monitoring_region_excludes_upstream_far_and_outside_vehicles(self) -> None:
        img = np.full((600, 800, 3), 100, dtype=np.uint8)
        cv2.line(img, (120, 520), (700, 520), (245, 245, 245), 10)
        geom = estimate_image_geometry(img, [], [], stop_line_detector=None)
        mr_poly = geom["monitoring_region"]["polygon"]
        flat_mon = tuple(int(c) for pt in mr_poly for c in pt)
        det_filter = DetectionFilter(lane_roi=flat_mon, corridor_rois=(flat_mon,), enable_perspective_filter=False)

        fg_car = Detection(1, "car", 0.92, (350, 380, 470, 500))         # inside monitoring region
        far_moto = Detection(2, "motorcycle", 0.80, (380, 180, 410, 215))  # far upstream (y2=215 < upstream_y)
        left_truck = Detection(3, "truck", 0.88, (10, 250, 110, 420))      # opposite lane left
        sidewalk_moto = Detection(2, "motorcycle", 0.75, (740, 350, 795, 450))  # sidewalk right

        res = det_filter.filter([fg_car, far_moto, left_truck, sidewalk_moto], img.shape)
        self.assertEqual(len(res.kept), 1)
        self.assertEqual(res.kept[0].class_name, "car")
        self.assertEqual(len(res.rejected), 3)

    def test_diagnostic_image_filters_far_upstream_motorbikes_from_monitoring_output(self) -> None:
        matches = sorted((Path(traffic_app.BASE_DIR) / "uploads").glob("*94a446f7e031dcb1c8336c4dc3c19c40.jpg"))
        if not matches:
            self.skipTest("Diagnostic image not present")
        src = matches[0]
        out_p = Path(traffic_app.BASE_DIR, "reports", "task31_final_acceptance", "_unit_diag_clean.png")
        out_p.parent.mkdir(parents=True, exist_ok=True)
        res = traffic_app.process_image(src, out_p, 0.35, 0.25, 640, 640, show_debug_overlay=False)
        sc = res.get("spatial_stage_counts") or {}
        # Must strictly reduce: raw > in_road_roi > in_monitoring_region == display_output
        self.assertGreater(sc.get("yolo_a_raw", 0), sc.get("in_road_roi", 0))
        self.assertGreater(sc.get("in_road_roi", 0), sc.get("in_monitoring_region", 0))
        self.assertGreaterEqual(sc.get("filtered_out_upstream_far", 0), 1)
        self.assertEqual(sc.get("display_output"), sc.get("in_monitoring_region"))
        self.assertGreaterEqual(sc.get("in_monitoring_region", 0), 1)
        # Verify per-vehicle trace marks upstream far motorbikes as not display_eligible
        trace = (res.get("geometry") or {}).get("vehicle_filtering_trace") or []
        upstream_excluded = [t for t in trace if t.get("decision") == "filtered_upstream_far"]
        self.assertGreaterEqual(len(upstream_excluded), 1)
        for item in upstream_excluded:
            self.assertFalse(item["display_eligible"])
            self.assertFalse(item["tracking_eligible"])
            self.assertEqual(item["exclusion_reason"], "outside_monitoring_region_upstream")


if __name__ == "__main__":
    unittest.main()
