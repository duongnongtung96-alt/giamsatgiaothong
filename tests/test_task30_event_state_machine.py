from __future__ import annotations

import unittest

import app as traffic_app
from source.detection_types import Detection
from source.violation_engine import StopLineConfig, ViolationEngine


class TestTask30EventStateMachine(unittest.TestCase):
    def _engine(self) -> ViolationEngine:
        return ViolationEngine(
            StopLineConfig(enabled=True, stop_line_x1=0, stop_line_y1=100, stop_line_x2=300, stop_line_y2=100, direction="down")
        )

    def test_canonical_state_progression_to_violation_confirmed(self) -> None:
        eng = self._engine()
        seq = [
            (40, "red", "TRACKED"),
            (60, "red", "APPROACHING_STOP_LINE"),
            (85, "red", "NEAR_STOP_LINE"),
            (115, "red", "VIOLATION_CONFIRMED"),
        ]
        for idx, (y, sig, expected) in enumerate(seq):
            eng.observe_signal(idx, sig)
            det = Detection(1, "car", 0.9, (100, y - 20, 160, y), track_id=7, frame_index=idx, timestamp=idx / 25.0)
            eng.evaluate(det, signal_state=sig, frame_shape=(200, 300, 3))
            self.assertEqual(eng.get_track_event_state(7), expected)
        traces = eng.export_event_traces()
        self.assertEqual(len(traces), 1)
        self.assertEqual(traces[0]["event_state"], "VIOLATION_CONFIRMED")
        self.assertEqual(traces[0]["crossing_signal"], "red")

    def test_green_crossing_resolves_not_violation_and_unknown_resolves_needs_review(self) -> None:
        # Green crossing -> NOT_VIOLATION
        eng_g = self._engine()
        for idx, y in enumerate([60, 85, 115]):
            eng_g.observe_signal(idx, "green")
            eng_g.evaluate(Detection(1, "car", 0.9, (100, y - 20, 160, y), track_id=1, frame_index=idx, timestamp=idx / 25.0), signal_state="green", frame_shape=(200, 300, 3))
        self.assertEqual(eng_g.get_track_event_state(1), "NOT_VIOLATION")

        # Unknown signal crossing -> NEEDS_REVIEW
        eng_u = self._engine()
        for idx, y in enumerate([60, 85, 115]):
            eng_u.observe_signal(idx, "unknown")
            eng_u.evaluate(Detection(1, "car", 0.9, (100, y - 20, 160, y), track_id=2, frame_index=idx, timestamp=idx / 25.0), signal_state="unknown", frame_shape=(200, 300, 3))
        self.assertEqual(eng_u.get_track_event_state(2), "NEEDS_REVIEW")

    def test_favicon_returns_204_no_console_404(self) -> None:
        resp = traffic_app.app.test_client().get("/favicon.ico")
        self.assertEqual(resp.status_code, 204)


if __name__ == "__main__":
    unittest.main()
