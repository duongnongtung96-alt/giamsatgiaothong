from __future__ import annotations

import unittest
from pathlib import Path

import cv2
import numpy as np

import app as traffic_app


class TestTask33EMultiAspectAndTemporalOcr(unittest.TestCase):
    def test_multi_aspect_circular_red_and_green_right_arrow(self) -> None:
        # Synthetic vertical signal head: top glowing circular RED + bottom glowing GREEN right arrow
        frame = np.zeros((300, 300, 3), dtype=np.uint8)
        roi = (100, 50, 190, 230)  # 90x180
        # Top zone (y=50..110): red circular halo + bright core
        cv2.circle(frame, (145, 80), 22, (0, 0, 230), -1)
        cv2.circle(frame, (145, 80), 10, (220, 235, 255), -1)
        # Bottom zone (y=170..230): green halo + white right-pointing arrow core
        cv2.circle(frame, (145, 200), 22, (20, 220, 20), -1)
        # Arrow shaft (left) + wide triangular arrowhead (right)
        cv2.rectangle(frame, (128, 196), (148, 204), (255, 255, 255), -1)
        pts = np.array([[146, 184], [164, 200], [146, 216]], dtype=np.int32)
        cv2.fillPoly(frame, [pts], (255, 255, 255))

        aspects = traffic_app.analyze_signal_head_aspects(frame, roi)
        self.assertTrue(aspects["multi_aspect"])
        self.assertEqual(aspects["circular"], "red")
        self.assertEqual(aspects["right_arrow"], "green")
        self.assertEqual(aspects["arrow_direction"], "right")
        self.assertEqual(aspects["movement_signals"]["straight"], "red")
        self.assertEqual(aspects["movement_signals"]["right_turn"], "green")

        # detect_signal_state must NEVER let green right arrow override circular RED for straight movement
        det_green = traffic_app.Detection(
            bbox=(105.0, 55.0, 185.0, 225.0),
            confidence=0.65,
            class_id=0,
            class_name="green",
        )
        state = traffic_app.detect_signal_state(None, signal_roi=roi, detections=[det_green], frame=frame)
        self.assertEqual(state, "red")

    def test_single_aspect_green_not_misclassified_as_red(self) -> None:
        frame = np.zeros((300, 300, 3), dtype=np.uint8)
        roi = (100, 50, 190, 230)
        # Only bottom green bulb lit (top red is OFF)
        cv2.circle(frame, (145, 200), 20, (20, 230, 20), -1)
        aspects = traffic_app.analyze_signal_head_aspects(frame, roi)
        self.assertFalse(aspects["multi_aspect"])
        det_green = traffic_app.Detection(
            bbox=(105.0, 55.0, 185.0, 225.0),
            confidence=0.75,
            class_id=0,
            class_name="green",
        )
        state = traffic_app.detect_signal_state(None, signal_roi=roi, detections=[det_green], frame=frame)
        self.assertEqual(state, "green")

    def test_track_crop_buffer_temporal_bucketing_preserves_diversity(self) -> None:
        buf = traffic_app.TrackCropBuffer(max_crops_per_track=6)
        frame = np.full((300, 300, 3), 128, dtype=np.uint8)
        # Insert 12 consecutive frames (buckets 0..5); each 2-frame bucket keeps 1 best crop
        for fidx in range(12):
            buf.record(
                track_id=7,
                journey_id=7,
                frame_index=fidx,
                frame=frame,
                bbox=(50.0, 50.0, 150.0, 150.0),
                detection_conf=0.9,
            )
        crops = buf.get_best_crops(track_id=7, journey_id=7, limit=10)
        self.assertEqual(len(crops), 6)
        buckets = {int(c["frame_index"]) // 2 for c in crops}
        self.assertEqual(buckets, {0, 1, 2, 3, 4, 5})

    def test_real_signal_head_crop_f160_if_present(self) -> None:
        crop_path = traffic_app.BASE_DIR / "reports" / "task33e_closure" / "signal_head_f160.png"
        if not crop_path.exists():
            self.skipTest("signal_head_f160.png not present")
        img = cv2.imdecode(np.frombuffer(crop_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(img)
        h, w = img.shape[:2]
        aspects = traffic_app.analyze_signal_head_aspects(img, (0, 0, w, h))
        self.assertTrue(aspects["multi_aspect"])
        self.assertEqual(aspects["circular"], "red")
        self.assertEqual(aspects["right_arrow"], "green")
        self.assertEqual(aspects["movement_signals"]["straight"], "red")


if __name__ == "__main__":
    unittest.main()
