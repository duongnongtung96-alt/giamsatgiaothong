from __future__ import annotations

import unittest

import cv2
import numpy as np

import app as traffic_app
from source.violation_engine import SignalStateSmoother, SignalTrack


class TestTask18ASignalStability(unittest.TestCase):
    def test_smoother_bounded_hold_bridges_brief_dropout_and_expires_to_unknown(self) -> None:
        smoother = SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=3)
        self.assertEqual(smoother.update("red", confidence=0.8), "unknown")
        self.assertEqual(smoother.update("red", confidence=0.8), "red")
        # 3 missing frames held safely
        self.assertEqual(smoother.update("unknown", confidence=0.0), "red")
        self.assertEqual(smoother.update("unknown", confidence=0.0), "red")
        self.assertEqual(smoother.update("unknown", confidence=0.0), "red")
        # 4th missing frame exceeds max_hold_frames -> MUST drop to unknown
        self.assertEqual(smoother.update("unknown", confidence=0.0), "unknown")

    def test_smoother_never_leaks_stale_red_when_green_appears(self) -> None:
        smoother = SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=4)
        smoother.update("red", confidence=0.9)
        self.assertEqual(smoother.update("red", confidence=0.9), "red")
        # Transition to green: frame 1 must NOT emit stale red; frame 2 confirms green
        self.assertEqual(smoother.update("green", confidence=0.85), "unknown")
        self.assertEqual(smoother.update("green", confidence=0.85), "green")

    def test_signal_track_stabilizes_bbox_and_tracks_three_state_intervals(self) -> None:
        track = SignalTrack("SIG-1", "APPROACH-A", window_size=5, minimum_votes=2, max_hold_frames=2)
        seq = [
            ("green", 0.0, (100, 20, 160, 50)),
            ("green", 0.1, (104, 22, 164, 52)),
            ("unknown", 0.2, None),
            ("yellow", 0.3, (101, 21, 161, 51)),
            ("yellow", 0.4, (100, 20, 160, 50)),
            ("red", 0.5, (100, 20, 160, 50)),
            ("red", 0.6, (100, 20, 160, 50)),
        ]
        states = []
        last_box = None
        for st, ts, box in seq:
            out_st, last_box = track.update(st, 0.85 if st != "unknown" else 0.0, ts, bbox=box)
            states.append(out_st)
        intervals = track.close(0.7)
        self.assertEqual(states[1], "green")
        self.assertEqual(states[2], "green")  # held across 1-frame dropout
        self.assertEqual(states[4], "yellow")
        self.assertEqual(states[6], "red")
        self.assertIsNotNone(last_box)
        seen_states = {iv["state"] for iv in intervals}
        self.assertTrue({"green", "yellow", "red"}.issubset(seen_states))

    def test_verify_signal_roi_lamp_state_three_colors_and_dark_housing(self) -> None:
        def make_horizontal_housing(lit: str | None) -> np.ndarray:
            img = np.full((120, 240, 3), 25, dtype=np.uint8)
            # Horizontal ROI (30, 30, 210, 90): 3 zones of width 60
            centers = {"red": (60, 60), "yellow": (120, 60), "green": (180, 60)}
            bgr = {"red": (20, 20, 245), "yellow": (15, 220, 245), "green": (120, 240, 30)}
            if lit in centers:
                cv2.circle(img, centers[lit], 16, bgr[lit], -1)
            return img

        roi = (30, 30, 210, 90)
        self.assertEqual(traffic_app.verify_signal_roi_lamp_state(make_horizontal_housing("red"), roi)[0], "red")
        self.assertEqual(traffic_app.verify_signal_roi_lamp_state(make_horizontal_housing("yellow"), roi)[0], "yellow")
        self.assertEqual(traffic_app.verify_signal_roi_lamp_state(make_horizontal_housing("green"), roi)[0], "green")
        self.assertEqual(traffic_app.verify_signal_roi_lamp_state(make_horizontal_housing(None), roi)[0], "unknown")


if __name__ == "__main__":
    unittest.main()
