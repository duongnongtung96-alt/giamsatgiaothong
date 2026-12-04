import unittest

from _test_support import app_module

evaluate_violation_event = app_module.evaluate_violation_event


class RedLightViolationLogicTests(unittest.TestCase):
    def test_case_a_green_crossing_is_not_violation(self):
        self.assertFalse(evaluate_violation_event("green", True, False, True))

    def test_case_b_red_crossing_is_violation(self):
        self.assertTrue(evaluate_violation_event("red", True, False, True))

    def test_case_c_green_then_red_later_is_not_violation(self):
        self.assertFalse(evaluate_violation_event("green", True, False, True))

    def test_case_d_stopped_before_line_is_not_violation(self):
        self.assertFalse(evaluate_violation_event("red", False, False, True))

    def test_case_e_vehicle_seen_after_line_without_crossing_is_not_violation(self):
        self.assertFalse(evaluate_violation_event("red", False, False, True))

    def test_case_f_lost_id_is_not_violation(self):
        self.assertFalse(evaluate_violation_event("red", True, False, False))

    def test_case_g_unknown_light_is_not_violation(self):
        self.assertFalse(evaluate_violation_event("unknown", True, False, True))

    def test_case_h_two_vehicles_are_processed_independently(self):
        events = [
            evaluate_violation_event("red", True, False, True),
            evaluate_violation_event("red", True, False, True),
        ]
        self.assertEqual(events, [True, True])

    def test_case_i_repeated_crossing_frames_only_count_once(self):
        first = evaluate_violation_event("red", True, False, True)
        second = evaluate_violation_event("red", True, True, True)
        self.assertTrue(first)
        self.assertFalse(second)


if __name__ == "__main__":
    unittest.main()
