"""Focused tests for the Task 14F local crossing gate and event-first vehicle guard."""
from __future__ import annotations

import unittest

from source.crossing_gate import CrossingGate, CrossingGateRegistry, CROSSING_GREEN, CROSSING_RED
from source.event_classifier import decide_event_vehicle


def _gate(direction="up", line=(200, 500, 600, 500), shape=(720, 1280)):
    return CrossingGate(corridor_id="c1", stop_line=line, direction=direction, frame_shape=shape, stop_line_id="sl1")


def _drive(gate, points, signal="red", start=0):
    cand = None
    for i, pt in enumerate(points):
        gate.observe_signal(start + i, signal if not callable(signal) else signal(i))
        cand = gate.observe(7, pt, start + i, (start + i) / 25.0) or cand
    return cand


class CrossingGateTests(unittest.TestCase):
    def test_up_crossing_on_red(self):
        c = _drive(_gate(), [(400, 560), (400, 535), (400, 512), (400, 490), (400, 470)])
        self.assertIsNotNone(c)
        self.assertEqual(c.classification, CROSSING_RED)
        self.assertEqual(c.crossing_frame_index, 3)
        self.assertLess(c.previous_signed_distance, 0)
        self.assertGreaterEqual(c.current_signed_distance, 0)

    def test_green_crossing_is_not_red(self):
        c = _drive(_gate(), [(400, 560), (400, 535), (400, 512), (400, 490)], signal="green")
        self.assertEqual(c.classification, CROSSING_GREEN)

    def test_signal_is_read_at_crossing_frame_not_last_frame(self):
        # red until the crossing frame, green afterwards: still a red crossing.
        c = _drive(_gate(), [(400, 560), (400, 535), (400, 512), (400, 490), (400, 470), (400, 450)],
                   signal=lambda i: "red" if i <= 3 else "green")
        self.assertTrue(c.is_red_light_crossing)

    def test_red_turning_green_just_before_crossing_is_not_red(self):
        c = _drive(_gate(), [(400, 560), (400, 535), (400, 512), (400, 490)],
                   signal=lambda i: "green" if i == 2 else "red")
        self.assertFalse(c.is_red_light_crossing)

    def test_started_after_line_never_creates_crossing(self):
        gate = _gate()
        c = _drive(gate, [(400, 480), (400, 460), (400, 440)])
        self.assertIsNone(c)
        self.assertEqual(gate.status_of(7), "started_after_line_no_crossing_history")

    def test_single_pre_observation_is_not_enough(self):
        self.assertIsNone(_drive(_gate(), [(400, 505), (400, 490)]))

    def test_wrong_direction_is_rejected(self):
        # an opposite-direction (down) vehicle crossing the same segment in the wrong sense
        self.assertIsNone(_drive(_gate(), [(400, 440), (400, 470), (400, 495), (400, 515)]))

    def test_outside_segment_is_ignored(self):
        self.assertIsNone(_drive(_gate(), [(900, 560), (900, 535), (900, 512), (900, 490)]))

    def test_far_vehicle_is_not_tracked_locally(self):
        gate = _gate()
        gate.observe(3, (400, 100), 0, 0.0)
        self.assertEqual(gate.status_of(3), "not_in_gate")

    def test_slanted_line_and_horizontal_travel(self):
        gate = CrossingGate(corridor_id="r", stop_line=(500, 100, 520, 600), direction="right", frame_shape=(720, 1280))
        c = _drive(gate, [(400, 300), (440, 300), (480, 301), (520, 303), (560, 304)])
        self.assertIsNotNone(c)
        self.assertTrue(c.is_red_light_crossing)

    def test_line_parallel_to_travel_is_refused(self):
        with self.assertRaises(ValueError):
            CrossingGate(corridor_id="x", stop_line=(300, 100, 300, 600), direction="up", frame_shape=(720, 1280))

    def test_one_event_per_track(self):
        gate = _gate()
        _drive(gate, [(400, 560), (400, 535), (400, 512), (400, 490)])
        self.assertIsNone(gate.observe(7, (400, 470), 9, 0.4))
        self.assertEqual(len(gate.candidates), 1)

    def test_registry_isolates_approaches(self):
        reg = CrossingGateRegistry([_gate(), CrossingGate(corridor_id="c2", stop_line=(700, 300, 1100, 300), direction="down", frame_shape=(720, 1280))])
        self.assertIsNot(reg.gate_for("c1"), reg.gate_for("c2"))
        self.assertIsNone(reg.gate_for("missing"))


class EventVehicleGuardTests(unittest.TestCase):
    def test_two_wheeler_without_plate_is_excluded(self):
        d = decide_event_vehicle("motorcycle", {"class_name": "motorcycle", "confidence": 0.9}, plate_evidence=False)
        self.assertTrue(d["excluded"])
        self.assertEqual(d["status"], "EXCLUDED_NON_MOTOR_UNVERIFIED")

    def test_two_wheeler_with_plate_is_kept(self):
        d = decide_event_vehicle("motorbike", {"class_name": "motorcycle", "confidence": 0.9}, plate_evidence=True)
        self.assertFalse(d["excluded"])
        self.assertEqual(d["vehicle_class"], "motorcycle")

    def test_car_without_plate_is_kept_and_may_be_reclassified(self):
        d = decide_event_vehicle("car", {"class_name": "truck", "confidence": 0.8}, plate_evidence=False)
        self.assertFalse(d["excluded"])
        self.assertEqual(d["vehicle_class"], "truck")


if __name__ == "__main__":
    unittest.main()
