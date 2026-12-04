import unittest
from types import SimpleNamespace

import cv2
import numpy as np

from source.media_analysis import MediaAnalysisContext, draw_geometry_overlay
from source.stop_line_geometry import StopLineStabilizer, extract_stop_line_candidates


def _result(polygons, confidences):
    return SimpleNamespace(
        masks=SimpleNamespace(xy=[np.asarray(p, dtype=np.float32) for p in polygons]),
        boxes=SimpleNamespace(conf=np.asarray(confidences, dtype=np.float32)),
    )


class StopLineGeometryTests(unittest.TestCase):
    def test_horizontal_and_slanted_masks_become_canonical_segments(self):
        result = _result(
            [
                [(80, 205), (560, 205), (560, 225), (80, 225)],
                [(180, 120), (540, 300), (530, 320), (170, 140)],
            ],
            [0.92, 0.86],
        )
        candidates = extract_stop_line_candidates(result, (480, 640, 3))
        self.assertEqual(len(candidates), 2)
        self.assertLessEqual(candidates[0].endpoints[0], candidates[0].endpoints[2])
        self.assertGreater(candidates[0].endpoints[2] - candidates[0].endpoints[0], 400)
        self.assertNotEqual(candidates[1].endpoints[1], candidates[1].endpoints[3])

    def test_invalid_mask_and_missing_masks_are_unknown(self):
        square = _result([[(200, 200), (300, 200), (300, 300), (200, 300)]], [0.99])
        self.assertEqual(extract_stop_line_candidates(square, (480, 640, 3)), ())
        self.assertEqual(extract_stop_line_candidates(SimpleNamespace(masks=None), (480, 640, 3)), ())

    def test_coordinates_are_source_frame_pixels_and_stabilize(self):
        result = _result([[(100, 300), (700, 300), (700, 320), (100, 320)]], [0.8])
        candidate = extract_stop_line_candidates(result, (600, 800, 3))[0]
        self.assertEqual(candidate.frame_width, 800)
        self.assertEqual(candidate.frame_height, 600)
        stabilizer = StopLineStabilizer(min_support=2)
        self.assertEqual(stabilizer.update((candidate,)).status, "candidate")
        stable = stabilizer.update((candidate,))
        self.assertEqual(stable.status, "validated")
        self.assertEqual(stable.endpoints, candidate.endpoints)

    def test_overlay_draws_the_detected_segment(self):
        context = MediaAnalysisContext(
            source_path="test.mp4",
            width=640,
            height=480,
            fps=25,
            frame_count=1,
            stop_line=(80, 220, 560, 250),
            geometry_status={"stop_line": "validated"},
            geometry_confidence={"stop_line": 0.9},
        )
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        overlay = draw_geometry_overlay(frame, context)
        self.assertGreater(int(np.count_nonzero(overlay[220:252, 80:562, 2])), 0)
        self.assertTrue(np.array_equal(frame, np.zeros_like(frame)))

    def test_standard_overlay_hides_unconfirmed_candidate_by_default(self):
        context = MediaAnalysisContext(
            source_path="candidate_only.mp4",
            width=640,
            height=480,
            fps=25,
            frame_count=1,
            stop_line=None,
            stop_line_candidates=((80, 220, 560, 250),),
            geometry_status={"stop_line": "candidate"},
            geometry_confidence={"stop_line": 0.42},
        )
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        clean_overlay = draw_geometry_overlay(frame, context, show_candidates=False)
        # No red official stop-line and no magenta candidate line drawn when show_candidates=False.
        self.assertEqual(int(np.count_nonzero(clean_overlay[215:255, 80:562])), 0)


if __name__ == "__main__":
    unittest.main()
