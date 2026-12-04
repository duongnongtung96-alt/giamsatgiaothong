from __future__ import annotations

import unittest

from source.crossing_gate import CrossingGate
from source.detection_types import Detection
from source.violation_engine import StopLineConfig, ViolationEngine


class TestTask31DClosure(unittest.TestCase):
    def test_crossing_gate_and_violation_engine_share_exact_interpolated_timestamp(self) -> None:
        stop_line = (150, 500, 650, 500)
        fshape = (720, 800, 3)
        gate = CrossingGate(
            corridor_id="corridor_down_01",
            stop_line=stop_line,
            direction="down",
            frame_shape=fshape,
            stop_line_id="stopline_01",
            min_pre_observations=2,
        )
        cfg = StopLineConfig(
            enabled=True,
            stop_line_x1=150,
            stop_line_y1=500,
            stop_line_x2=650,
            stop_line_y2=500,
            direction="down",
            hysteresis_px=8,
        )
        eng = ViolationEngine(cfg)
        for f in range(5):
            gate.observe_signal(f, "red")
            eng.signal_timeline[f] = "red"

        # Pre-line frames (f=0,1) -> Crossing (f=2: y=496 -> y=512, frac=4/16=0.25) -> After (f=3: y=528)
        pts = [(0, 0.0, 460.0), (1, 0.1, 496.0), (2, 0.2, 512.0), (3, 0.3, 528.0)]
        cand = None
        for f, ts, y2 in pts:
            det = Detection(1, "car", 0.92, (350.0, y2 - 100.0, 450.0, y2), track_id=7, frame_index=f, timestamp=ts)
            c = gate.observe(7, (400.0, y2), f, timestamp=ts, bbox=det.bbox)
            if c is not None:
                cand = c
            eng.evaluate(det, signal_state="red", frame_shape=fshape)

        self.assertIsNotNone(cand)
        ve_ts = eng.history[7]["crossing_timestamp"]
        # Both CrossingGate and ViolationEngine must produce exact 0.125s (NOT 0.2s or confirmation 0.3s!)
        self.assertAlmostEqual(cand.crossing_timestamp, 0.125, places=6)
        self.assertAlmostEqual(ve_ts, 0.125, places=6)
        self.assertAlmostEqual(cand.crossing_timestamp, ve_ts, places=6)
        # Verify real after-crossing observation was captured (f=3, contact=(400,528), sd=+28.0)
        after = gate.post_crossing_observations.get(7)
        self.assertIsNotNone(after)
        self.assertEqual(after["after_frame_index"], 3)
        self.assertEqual(after["after_contact"], [400.0, 528.0])
        self.assertAlmostEqual(after["after_signed_distance"], 28.0, places=2)

    def test_closeup_vehicle_photo_skips_fake_stopline_and_preserves_vehicle(self) -> None:
        import numpy as np
        from source.media_analysis import estimate_image_geometry

        img = np.full((833, 721, 3), 120, dtype=np.uint8)
        # Bright horizontal license plate edge in middle-lower frame (must NOT become a stop-line!)
        img[510:525, 220:560] = 245
        # Single dominant close-up motorbike filling >40% of frame area, no traffic lights
        moto = [Detection(2, "motorcycle", 0.94, (140.0, 20.0, 620.0, 810.0))]
        geom = estimate_image_geometry(img, moto, [], stop_line_detector=None)
        self.assertEqual(geom["scene_type"], "CLOSEUP_VEHICLE_PHOTO")
        self.assertIsNone(geom["stop_line"]["endpoints"])
        self.assertEqual(geom["stop_line"]["status"], "NOT_APPLICABLE")
        self.assertIsNone(geom["monitoring_region"])
        self.assertFalse(geom["is_violation_ready"])


if __name__ == "__main__":
    unittest.main()
