"""Explicit synthetic timestamp/light sequences; never represent YOLO-B accuracy."""
import unittest

from source.detection_types import Detection
from source.violation_engine import SignalIntervalTracker, SignalStateSmoother, StopLineConfig, ViolationEngine


class TemporalSequenceTests(unittest.TestCase):
    def test_signal_intervals_are_timestamped_without_unknown_as_red(self):
        tracker = SignalIntervalTracker()
        tracker.update("green", 0.0)
        tracker.update("green", 1.0)
        tracker.update("red", 2.0)
        tracker.update("unknown", 3.0)
        intervals = tracker.close(4.0)
        self.assertEqual(intervals[0], {"state": "green", "start": 0.0, "end": 2.0})
        self.assertEqual(intervals[1], {"state": "red", "start": 2.0, "end": 3.0})
        self.assertEqual(intervals[2], {"state": "unknown", "start": 3.0, "end": 4.0})
    def engine(self):
        return ViolationEngine(StopLineConfig(stop_line_ratio=.5, stop_line_x1=0, stop_line_x2=300))

    def sequence(self, engine, centers, states, track=1, start=0.0):
        return [engine.evaluate(Detection(1, 'car', .9, (40, y-20, 80, y), track_id=track, timestamp=start+i*.1, frame_index=i), signal_state=state, frame_shape=(200, 300, 3)) for i, (y, state) in enumerate(zip(centers, states))]

    def test_slow_red_crossing_accumulates_across_hysteresis_band(self):
        values = self.sequence(self.engine(), [70, 85, 93, 98, 102, 106, 112, 120], ['red'] * 8)
        self.assertEqual(sum(values), 1)

    def test_interpolated_crossing_timestamp_is_between_previous_and_current_frame(self):
        engine = self.engine()
        detections = [
            Detection(1, "car", .9, (40, 70, 80, 90), track_id=1, timestamp=0.0, frame_index=0),
            Detection(1, "car", .9, (40, 95, 80, 115), track_id=1, timestamp=0.1, frame_index=1),
        ]
        engine.evaluate(detections[0], signal_state="red", frame_shape=(200, 300, 3))
        engine.evaluate(detections[1], signal_state="red", frame_shape=(200, 300, 3))
        crossing = engine.history[1].get("crossing_timestamp")
        self.assertIsNotNone(crossing)
        self.assertGreaterEqual(crossing, 0.0)
        self.assertLessEqual(crossing, 0.1)

    def test_green_crossing_then_red_is_not_retroactive(self):
        values = self.sequence(self.engine(), [70, 85, 98, 102, 106, 112, 120], ['green', 'green', 'green', 'green', 'red', 'red', 'red'])
        self.assertFalse(any(values))

    def test_stopped_unknown_new_track_and_duplicate(self):
        self.assertFalse(any(self.sequence(self.engine(), [70, 85, 85, 85], ['red']*4)))
        self.assertFalse(any(self.sequence(self.engine(), [70, 90, 120], ['unknown']*3)))
        self.assertFalse(any(self.sequence(self.engine(), [120, 130, 140], ['red']*3)))
        self.assertEqual(sum(self.sequence(self.engine(), [70, 120, 125, 130], ['red']*4)), 1)

    def test_signal_smoother_does_not_emit_stale_red_on_green_or_conflict(self):
        smoother = SignalStateSmoother()
        self.assertEqual([smoother.update(state) for state in ('red', 'red', 'green')], ['unknown', 'red', 'unknown'])
        self.assertEqual(smoother.update('unknown'), 'unknown')
        self.assertEqual(smoother.update('red'), 'unknown')

    def test_reset_and_new_job_do_not_reuse_before_line_history(self):
        engine = self.engine()
        self.sequence(engine, [70, 80], ['red']*2)
        engine.reset()
        self.assertFalse(any(self.sequence(engine, [120, 130], ['red']*2)))

    def test_up_direction_and_long_detection_gap(self):
        engine = self.engine()
        engine.stop_line.direction = 'up'
        self.assertEqual(sum(self.sequence(engine,[130,115,107,101,97,91,85],['red']*7)),1)
        engine = self.engine()
        self.sequence(engine,[70],['red'])
        self.assertFalse(any(self.sequence(engine,[120,130],['red']*2,start=3.0)))

    def test_aborted_red_crossing_cannot_leak_into_later_green_crossing(self):
        values = self.sequence(self.engine(),[70,90,102,95,98,102,106,112],['red','red','red','green','green','green','red','red'])
        self.assertFalse(any(values))

    def test_red_at_physical_crossing_is_kept_when_confirmation_frame_is_green(self):
        engine = self.engine()
        values = self.sequence(engine, [70, 90, 102, 106, 112], ["red", "red", "red", "green", "green"])
        self.assertEqual(sum(values), 1)
        history = engine.history[1]
        self.assertEqual(history["crossing_signal"], "red")
        self.assertAlmostEqual(history["crossing_timestamp"], 0.18333333333333335, places=6)
        self.assertAlmostEqual(history["confirmation_timestamp"], 0.4, places=6)

    def test_unknown_at_physical_crossing_never_becomes_violation(self):
        values = self.sequence(self.engine(), [70, 90, 102, 106, 112], ["red", "unknown", "red", "red", "red"])
        self.assertFalse(any(values))

    def test_vertical_stop_line_supports_left_and_right_direction(self):
        left_engine = ViolationEngine(StopLineConfig(
            stop_line_ratio=.5, stop_line_x1=100, stop_line_x2=100,
            stop_line_y1=0, stop_line_y2=200, direction="left", hysteresis_px=8,
        ))
        right_engine = ViolationEngine(StopLineConfig(
            stop_line_ratio=.5, stop_line_x1=100, stop_line_x2=100,
            stop_line_y1=0, stop_line_y2=200, direction="right", hysteresis_px=8,
        ))
        left_values = []
        right_values = []
        for index, x in enumerate([130, 115, 107, 101, 97, 91, 85]):
            left_values.append(left_engine.evaluate(
                Detection(1, "car", .9, (x-20, 40, x, 80), track_id=1,
                          timestamp=index*.1, frame_index=index),
                signal_state="red", frame_shape=(200, 300, 3),
            ))
        for index, x in enumerate([70, 85, 93, 99, 103, 109, 115]):
            right_values.append(right_engine.evaluate(
                Detection(1, "car", .9, (x, 40, x+20, 80), track_id=1,
                          timestamp=index*.1, frame_index=index),
                signal_state="red", frame_shape=(200, 300, 3),
            ))
        self.assertEqual(sum(left_values), 1)
        self.assertEqual(sum(right_values), 1)

    def test_crossing_outside_finite_stop_line_segment_is_rejected(self):
        from source.violation_engine import crossed_stop_line
        self.assertFalse(crossed_stop_line(
            (150, 80), (150, 120), stop_y=100, x1=0, x2=100,
            y1=100, y2=100, direction="down", hysteresis_px=8,
        ))

    def test_crossing_requires_correct_direction_for_vertical_line(self):
        from source.violation_engine import crossed_stop_line
        self.assertTrue(crossed_stop_line(
            (130, 100), (70, 100), stop_y=100, x1=100, x2=100,
            y1=0, y2=200, direction="left", hysteresis_px=8,
        ))
        self.assertFalse(crossed_stop_line(
            (70, 100), (130, 100), stop_y=100, x1=100, x2=100,
            y1=0, y2=200, direction="left", hysteresis_px=8,
        ))


if __name__ == '__main__':
    unittest.main()
