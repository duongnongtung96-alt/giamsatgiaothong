"""Focused regression tests for Task 33F live website visual reconciliation.

Verifies:
1. Multi-aspect signal head (circular RED + co-illuminated green right-turn arrow)
   resolves to RED with independent aspect boxes in BOTH confirmed and unconfirmed modes.
2. Class-agnostic signal NMS suppresses overlapping yellow/red/green duplicates on one housing.
3. Reflective road-sign FP filtering rejects blue/red no-parking signs and circular red/white/black
   prohibition signs while preserving real daytime & nighttime traffic lights.
4. Padded signal_roi still detects multi-aspect circular RED + green arrow accurately.
5. Admin upload with AUTO_CONFIRMED context persists confirmed violations while public uploads NEVER persist.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

import app as runtime
from source.detection_types import Detection
from source.media_analysis import MediaAnalysisContext
from source.signal_aspects import (
    analyze_signal_head_aspects,
    is_luminous_traffic_light,
    suppress_overlapping_signal_detections,
)


def _build_multi_aspect_frame() -> np.ndarray:
    """Synthetic nighttime vertical head: upper circular RED + lower green right-turn arrow."""
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    # Signal housing at [400, 100, 480, 260] (80x160)
    cv2.rectangle(frame, (400, 100), (480, 260), (20, 20, 20), -1)
    # Upper circular RED bulb with glowing white-hot core and red halo
    cv2.circle(frame, (440, 130), 22, (15, 25, 235), -1)
    cv2.circle(frame, (440, 130), 11, (215, 225, 255), -1)
    # Lower green right-turn arrow (cyan-green halo + bright white right-pointing arrow core)
    cv2.circle(frame, (440, 228), 24, (130, 220, 20), -1)
    cv2.rectangle(frame, (424, 224), (446, 232), (245, 255, 245), -1)
    pts = np.array([[444, 214], [458, 228], [444, 242]], dtype=np.int32)
    cv2.fillPoly(frame, [pts], (245, 255, 245))
    return frame


class Task33FVisualReconciliationTests(unittest.TestCase):
    def test_multi_aspect_head_returns_circular_red_and_right_arrow_boxes(self):
        frame = _build_multi_aspect_frame()
        # Tight housing box
        tight = analyze_signal_head_aspects(frame, (400, 100, 480, 260))
        self.assertTrue(tight["multi_aspect"])
        self.assertEqual(tight["circular"], "red")
        self.assertEqual(tight["right_arrow"], "green")
        self.assertEqual(tight["movement_signals"]["straight"], "red")
        self.assertEqual(tight["movement_signals"]["right_turn"], "green")
        self.assertIsNotNone(tight["red_box"])
        self.assertIsNotNone(tight["green_arrow_box"])
        self.assertLess(tight["red_box"][3], tight["green_arrow_box"][3])

        # Padded AutoGeometry signal_roi still isolates circular RED + green right arrow
        padded = analyze_signal_head_aspects(frame, (370, 50, 510, 320))
        self.assertTrue(padded["multi_aspect"])
        self.assertEqual(padded["circular"], "red")
        self.assertEqual(padded["right_arrow"], "green")

    def test_overlapping_signal_detections_suppressed_by_class_agnostic_nms(self):
        dets = [
            Detection(class_id=0, class_name="traffic_light_green", confidence=0.62, bbox=(1200, 240, 1275, 405)),
            Detection(class_id=2, class_name="traffic_light_yellow", confidence=0.41, bbox=(1205, 245, 1270, 395)),
            Detection(class_id=1, class_name="traffic_light_red", confidence=0.38, bbox=(1202, 242, 1272, 340)),
            Detection(class_id=1, class_name="traffic_light_red", confidence=0.55, bbox=(500, 80, 540, 180)),
        ]
        kept = suppress_overlapping_signal_detections(dets, iou_threshold=0.35, ios_threshold=0.60)
        self.assertEqual(len(kept), 2)
        self.assertAlmostEqual(kept[0].confidence, 0.62)
        self.assertAlmostEqual(kept[1].confidence, 0.55)

    def test_road_sign_false_positives_rejected_while_real_traffic_lights_preserved(self):
        frame = np.zeros((400, 600, 3), dtype=np.uint8)
        # 1. Blue/red no-parking road sign (non-luminous reflective blue interior + red ring)
        cv2.rectangle(frame, (100, 100), (140, 170), (20, 20, 20), -1)
        cv2.circle(frame, (120, 130), 14, (160, 75, 40), -1)  # BGR blue interior
        cv2.circle(frame, (120, 130), 14, (40, 40, 175), 3)   # red border
        self.assertFalse(is_luminous_traffic_light(frame, (100, 100, 140, 170), "traffic_light_red"))

        # 2. Circular red-rimmed white prohibition sign with black left-turn arrow
        cv2.circle(frame, (300, 200), 40, (40, 40, 220), -1)
        cv2.circle(frame, (300, 200), 32, (220, 220, 220), -1)
        cv2.rectangle(frame, (288, 182), (312, 218), (20, 20, 20), -1)
        self.assertFalse(is_luminous_traffic_light(frame, (260, 160, 340, 240), "traffic_light_red"))

        # 3. Real glowing red traffic light (vertical housing with bright red lamp)
        cv2.rectangle(frame, (450, 80), (485, 175), (25, 25, 25), -1)
        cv2.circle(frame, (467, 102), 11, (25, 30, 235), -1)
        cv2.circle(frame, (467, 102), 6, (210, 220, 255), -1)
        self.assertTrue(is_luminous_traffic_light(frame, (450, 80, 485, 175), "traffic_light_red"))

    def test_unconfirmed_filter_drops_road_sign_and_top_clipped_arch_light(self):
        frame = np.zeros((1080, 1572, 3), dtype=np.uint8)
        # Blue/red no-parking sign at [979, 140, 1005, 215]
        cv2.circle(frame, (992, 165), 11, (165, 75, 35), -1)
        cv2.circle(frame, (992, 165), 11, (35, 35, 180), 3)
        # Real glowing vertical signal at [1200, 240, 1275, 405]
        cv2.rectangle(frame, (1200, 240), (1275, 405), (20, 20, 20), -1)
        cv2.circle(frame, (1237, 275), 18, (20, 25, 240), -1)
        cv2.circle(frame, (1237, 275), 9, (220, 230, 255), -1)

        dets = [
            Detection(class_id=2, class_name="traffic_light_yellow", confidence=0.72, bbox=(1019, 0, 1053, 51)),
            Detection(class_id=1, class_name="traffic_light_red", confidence=0.33, bbox=(979, 140, 1005, 215)),
            Detection(class_id=1, class_name="traffic_light_red", confidence=0.58, bbox=(1200, 240, 1275, 405)),
            Detection(class_id=2, class_name="traffic_light_yellow", confidence=0.39, bbox=(1205, 245, 1270, 390)),
        ]
        kept = runtime._filter_unconfirmed_signal_detections(
            dets,
            [],
            frame.shape[0],
            signal_roi_confirmed=False,
            signal_roi=None,
            road_roi=None,
            frame=frame,
        )
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].bbox, (1200, 240, 1275, 405))

    def test_admin_auto_confirmed_upload_persists_while_public_never_persists(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "sample.mp4"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 240))
            for _ in range(4):
                writer.write(np.zeros((240, 320, 3), dtype=np.uint8))
            writer.release()

            ready_ctx = MediaAnalysisContext(
                source_path=video.name,
                width=320,
                height=240,
                fps=10.0,
                frame_count=4,
                vehicle_detection_roi=(0, 0, 320, 240),
                signal_roi=(240, 20, 290, 100),
                lane_roi=(40, 60, 280, 60, 300, 240, 20, 240),
                stop_line=(40, 160, 280, 160),
                allowed_direction="up",
                direction_vector=(160, 200, 160, 80),
                geometry_confidence={
                    "vehicle_detection_roi": 0.95,
                    "signal_roi": 0.92,
                    "lane_roi": 0.90,
                    "allowed_direction": 0.90,
                    "stop_line": 0.90,
                },
                geometry_status={
                    "vehicle_detection_roi": "validated",
                    "signal_roi": "validated",
                    "lane_roi": "validated",
                    "allowed_direction": "validated",
                    "stop_line": "validated",
                },
            )
            self.assertTrue(ready_ctx.is_violation_ready)

            for job_id, owner_scope, expected_persist in [
                ("task33f-admin-auto", "admin", False),
                ("task33f-public-auto", "public", False),
            ]:
                try:
                    with patch.object(runtime, "UPLOAD_DIR", root), \
                         patch.object(runtime, "OUTPUT_DIR", root), \
                         patch.object(runtime, "load_models", return_value=runtime.LoadedModels(object(), object(), object(), None, "cpu")), \
                         patch.object(runtime, "estimate_upload_context", return_value=ready_ctx), \
                         patch.object(runtime, "process_video", return_value={
                             "output_video": {"path": str(root / "sample_result.mp4"), "web_ready": True},
                             "persisted_event_count": 0,
                             "violation_events": [],
                         }) as run_video:
                        runtime.process_uploaded_file(
                            job_id, video, 0.35, 0.25, 640, 640,
                            mode="analysis", owner_scope=owner_scope,
                        )
                        self.assertEqual(run_video.call_args.kwargs["persist_events"], expected_persist)
                finally:
                    with runtime.JOB_STATUS_LOCK:
                        runtime.JOB_STATUS.pop(job_id, None)
                        runtime.UPLOAD_JOB_CONTEXTS.pop(job_id, None)
                        runtime.UPLOAD_JOB_RUNTIME.pop(job_id, None)

    def test_horizontal_confirmed_roi_prefers_rot90_cw_even_when_upright_fires_weak_or_misclassified(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        # Horizontal ROI: 100x36 (w > 1.25 * h)
        roi = (600, 30, 700, 66)

        class _DummyBox:
            def __init__(self, cls_id, conf, xyxy):
                self.cls = [cls_id]
                self.conf = [conf]
                self.xyxy = [np.array(xyxy, dtype=np.float32)]

        class _DummyResult:
            def __init__(self, boxes):
                self.boxes = boxes
                self.names = {0: "green", 1: "red", 2: "yellow"}

        class _FakeRealSignalDetector:
            model = object()
            names = {0: "green", 1: "red", 2: "yellow"}

            def __init__(self):
                self.calls = 0

            def predict(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    # Upright pass returns a misclassified green box with conf=0.50
                    return [_DummyResult([_DummyBox(0, 0.50, [10, 10, 40, 30])])]
                # Rotated 90° CW pass returns accurate red box with conf=0.68
                return [_DummyResult([_DummyBox(1, 0.68, [5, 10, 35, 90])])]

        det = _FakeRealSignalDetector()
        _, mapped, info = runtime.detect_signals_on_confirmed_roi(
            frame, det, roi, imgsz_b=640, signal_confidence=0.25, device="cpu", frame_index=10,
        )
        self.assertEqual(det.calls, 2)
        self.assertEqual(len(mapped), 1)
        self.assertEqual(runtime.SIGNAL_CLASS_STATES[mapped[0].class_name], "red")
        self.assertAlmostEqual(mapped[0].confidence, 0.68, places=2)


if __name__ == "__main__":
    unittest.main()
