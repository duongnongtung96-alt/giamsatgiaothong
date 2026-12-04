from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from source.media_analysis import (
    MediaAnalysisContext,
    confirm_media_context,
    class_aware_nms,
    compute_signal_lane_association,
    estimate_upload_context,
    map_tile_box_to_frame,
    overlapping_tile_windows,
    validate_confirmed_geometry,
    _build_approaches,
    _evaluate_stop_line_candidate,
    _merge_double_edge_lines,
)
from source.detection_types import Detection
from source.violation_engine import StopLineConfig, ViolationEngine


class _Box:
    def __init__(self, name_id: int, bbox: tuple[int, int, int, int]):
        self.cls = [name_id]
        self.xyxy = [np.asarray(bbox, dtype=np.float32)]


class _Result:
    names = {0: "car", 1: "red_light"}

    def __init__(self, boxes):
        self.boxes = boxes


class _VehicleModel:
    def predict(self, source, **kwargs):
        return [_Result([_Box(0, (100, 80, 180, 180)), _Box(0, (300, 100, 390, 210))])]


class _SignalModel:
    def predict(self, source, **kwargs):
        return [_Result([_Box(1, (410, 20, 440, 90))])]


class _GeometryVehicleModel:
    def predict(self, source, **kwargs):
        height, width = source.shape[:2]
        sample_index = round(float(source[2:5, 2:5, 0].mean()) / 15)
        top = (0.10 + sample_index * 0.047) * height
        boxes = []
        for center_x in (0.445, 0.469, 0.493):
            left = round((center_x - 0.03) * width)
            right = round((center_x + 0.03) * width)
            boxes.append(_Box(0, (left, round(top), right, round(top + 0.11 * height))))
        return [_Result(boxes)]


class _GeometrySignalModel:
    def predict(self, source, **kwargs):
        height, width = source.shape[:2]
        return [_Result([_Box(
            1,
            (round(0.80 * width), round(0.04 * height),
             round(0.84 * width), round(0.18 * height)),
        )])]


class _HorizontalMotionVehicleModel:
    def __init__(self, direction: str):
        if direction not in {"left", "right"}:
            raise ValueError("Unsupported test direction")
        self.direction = direction

    def predict(self, source, **kwargs):
        height, width = source.shape[:2]
        sample_index = round(float(source[2:5, 2:5, 0].mean()) / 15)
        boxes = []
        for center_y in (0.40, 0.50, 0.60):
            center_x = (0.82 - sample_index * 0.045) if self.direction == "left" else (0.16 + sample_index * 0.045)
            left = round((center_x - 0.035) * width)
            right = round((center_x + 0.035) * width)
            top = round((center_y - 0.05) * height)
            bottom = round((center_y + 0.05) * height)
            boxes.append(_Box(0, (left, top, right, bottom)))
        return [_Result(boxes)]


def _write_horizontal_geometry_video(path: Path, width: int = 640, height: int = 360) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8, (width, height))
    if not writer.isOpened():
        raise RuntimeError("Could not create horizontal-traffic test video")
    try:
        for index in range(12):
            frame = np.zeros((height, width, 3), dtype=np.uint8)
            frame[2:5, 2:5] = index * 15
            for y_ratio in (0.30, 0.70):
                y = round(height * y_ratio)
                cv2.line(frame, (round(width * 0.04), y), (round(width * 0.90), y), (255, 255, 255), 3)
            x = round(width * 0.52)
            cv2.line(frame, (x, round(height * 0.24)), (x, round(height * 0.76)), (255, 255, 255), 3)
            writer.write(frame)
    finally:
        writer.release()


def _write_geometry_video(
    path: Path,
    width: int = 640,
    height: int = 360,
    stop_lines: tuple[float, ...] = (0.58,),
) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8, (width, height))
    if not writer.isOpened():
        raise RuntimeError("Could not create geometry test video")
    try:
        for index in range(12):
            frame = np.zeros((height, width, 3), dtype=np.uint8)
            frame[2:5, 2:5] = index * 15
            for x_ratio in (0.36, 0.58):
                x = round(width * x_ratio)
                cv2.line(frame, (x, round(height * 0.08)), (x, round(height * 0.72)), (255, 255, 255), 2)
            for y_ratio in stop_lines:
                cv2.line(
                    frame, (round(width * 0.34), round(height * y_ratio)),
                    (round(width * 0.66), round(height * y_ratio)), (255, 255, 255), 2,
                )
            cv2.rectangle(
                frame, (round(width * 0.75), round(height * 0.03)),
                (round(width * 0.87), round(height * 0.20)), (180, 180, 180), 2,
            )
            writer.write(frame)
    finally:
        writer.release()


class MediaAnalysisContextTests(unittest.TestCase):
    def test_multi_approach_keeps_observed_direction_separate_from_permitted_direction(self):
        tracks = []
        for offset in (0.0, 0.08, 0.16):
            tracks.append({
                "class_name": "car",
                "observations": [
                    {"sample_index": 0, "bbox": [0.25 + offset, 0.05, 0.30 + offset, 0.15]},
                    {"sample_index": 1, "bbox": [0.25 + offset, 0.25, 0.30 + offset, 0.35]},
                    {"sample_index": 2, "bbox": [0.25 + offset, 0.45, 0.30 + offset, 0.55]},
                ],
            })
        approaches = _build_approaches(
            tracks,
            [{"direction": "down", "coordinates": [0.2, 0.0, 0.4, 0.0, 0.4, 0.7, 0.2, 0.7], "confidence": 0.8}],
            [{"direction": "down", "confidence": 0.8}],
            [],
            [{"signal_id": "signal_01", "coordinates": [0.25, 0.0, 0.35, 0.1], "confidence": 0.8}],
        )
        self.assertEqual(len(approaches), 1)
        self.assertEqual(approaches[0]["observed_movement_direction"], "down")
        self.assertIsNone(approaches[0]["permitted_direction"])
        self.assertEqual(approaches[0]["signal_association"]["status"], "candidate")

    def test_overlapping_tiles_cover_frame_with_expected_overlap(self):
        tiles = overlapping_tile_windows(1000, 600, overlap=0.2)
        self.assertEqual(len(tiles), 4)
        self.assertEqual(tiles[0], (0, 0, 556, 334))
        self.assertEqual(tiles[-1], (444, 266, 1000, 600))

    def test_tile_box_mapping_scales_back_to_original_frame(self):
        mapped = map_tile_box_to_frame((50, 25, 150, 125), (400, 200, 800, 600), model_input_size=(200, 200))
        self.assertEqual(mapped, (500, 250, 700, 450))

    def test_class_aware_nms_deduplicates_overlap_but_keeps_other_class(self):
        detections = [
            {"class_id": 0, "bbox": (0, 0, 100, 100), "confidence": 0.70},
            {"class_id": 0, "bbox": (5, 5, 105, 105), "confidence": 0.90},
            {"class_id": 1, "bbox": (5, 5, 105, 105), "confidence": 0.80},
        ]
        kept = class_aware_nms(detections, iou_threshold=0.5)
        self.assertEqual(len(kept), 2)
        self.assertEqual([item["class_id"] for item in kept], [0, 1])

    def test_three_geometry_decision_states_remain_distinct(self):
        base = dict(source_path="test", width=640, height=360, fps=30.0, frame_count=100)
        empty = MediaAnalysisContext(**base)
        self.assertEqual(empty.decision_state, "INSUFFICIENT_DATA")
        candidate = MediaAnalysisContext(**base, stop_line_candidates=((10, 200, 500, 205),))
        self.assertEqual(candidate.decision_state, "NEEDS_CONFIRMATION")
        confirmed = MediaAnalysisContext(
            **base,
            geometry_status={key: "confirmed" for key in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
            geometry_confidence={key: 0.9 for key in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
        )
        self.assertEqual(confirmed.decision_state, "AUTO_CONFIRMED")

    def test_unconfirmed_upload_geometry_cannot_emit_violation(self):
        context = MediaAnalysisContext(source_path="unknown.mp4", width=640, height=360, fps=30.0, frame_count=100)
        engine = ViolationEngine(StopLineConfig(stop_line_ratio=.5, stop_line_x1=0, stop_line_x2=640, enabled=False))
        before = Detection(0, "car", .9, (100, 80, 160, 120), track_id=7, timestamp=.1)
        after = Detection(0, "car", .9, (100, 120, 160, 160), track_id=7, timestamp=.2)
        self.assertEqual(context.decision_state, "INSUFFICIENT_DATA")
        self.assertFalse(engine.evaluate(before, signal_state="red", frame_shape=(360, 640, 3)))
        self.assertFalse(engine.evaluate(after, signal_state="red", frame_shape=(360, 640, 3)))

    def test_confirmed_geometry_is_validated_and_kept_per_context(self):
        context = MediaAnalysisContext(source_path="job-a.mp4", width=640, height=360, fps=25, frame_count=90)
        geometry = validate_confirmed_geometry({
            "vehicle_detection_roi": [20, 10, 620, 350], "signal_roi": [500, 5, 630, 100],
            "stop_line": [40, 250, 600, 255], "lane_roi": [100, 100, 550, 100, 600, 350, 80, 350],
            "allowed_direction": "down", "direction_vector": [300, 120, 300, 230],
        }, 640, 360)
        confirmed = confirm_media_context(context, geometry, confirmed_by="admin_test")
        self.assertEqual(confirmed.decision_state, "ADMIN_CONFIRMED")
        self.assertTrue(confirmed.is_violation_ready)
        self.assertEqual(confirmed.confirmed_by, "admin_test")
        self.assertEqual(context.decision_state, "INSUFFICIENT_DATA")
        self.assertEqual(confirmed.signal_roi, (500, 5, 630, 100))

    def test_confirmed_geometry_rejects_out_of_frame_and_unsupported_direction(self):
        payload = {
            "vehicle_detection_roi": [0, 0, 640, 360], "signal_roi": [500, 5, 630, 100],
            "stop_line": [40, 250, 600, 255], "lane_roi": [100, 100, 550, 100, 600, 350],
            "allowed_direction": "down", "direction_vector": [300, 120, 300, 230],
        }
        payload["signal_roi"] = [-1, 5, 630, 100]
        with self.assertRaisesRegex(ValueError, "chiều rộng"):
            validate_confirmed_geometry(payload, 640, 360)
        payload["signal_roi"] = [500, 5, 630, 100]
        payload["allowed_direction"] = "right"
        with self.assertRaisesRegex(ValueError, "cùng hướng xe"):
            validate_confirmed_geometry(payload, 640, 360)
        payload["allowed_direction"] = "down"
        payload["stop_line"] = [300, 150, 300, 300]
        with self.assertRaisesRegex(ValueError, "song song"):
            validate_confirmed_geometry(payload, 640, 360)

    def test_static_detections_keep_road_geometry_unknown_and_signal_candidate_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "upload.mp4"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 5, (640, 360))
            self.assertTrue(writer.isOpened())
            for i in range(10):
                writer.write(np.full((360, 640, 3), i * 10, dtype=np.uint8))
            writer.release()

            context = estimate_upload_context(path, _VehicleModel(), conf=0.35, imgsz=640, signal_detector=_SignalModel())

        self.assertEqual(context.status, "ready_for_detection_only")
        self.assertEqual(context.decision_state, "NEEDS_CONFIRMATION")
        self.assertIsNotNone(context.vehicle_detection_roi)
        self.assertIsNotNone(context.signal_roi)
        self.assertEqual(len(context.signal_candidates), 1)
        self.assertIsNone(context.lane_roi)
        self.assertIsNone(context.allowed_direction)
        self.assertIsNone(context.stop_line)
        self.assertEqual(context.sampled_frames, 10)
        self.assertEqual(context.geometry_status["lane_roi"], "unknown")
        self.assertEqual(context.geometry_status["allowed_direction"], "unknown")
        self.assertEqual(context.geometry_status["stop_line"], "unknown")
        self.assertGreater(context.geometry_confidence["signal_roi"], 0)
        self.assertIn("Không có stop-line candidate", " ".join(context.limitations))

    def test_consistent_trajectories_and_road_markings_create_candidates_not_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "geometry.mp4"
            _write_geometry_video(path)
            context = estimate_upload_context(
                path, _GeometryVehicleModel(), conf=0.35, imgsz=640,
                signal_detector=_GeometrySignalModel(),
            )

        self.assertTrue(context.geometry_candidates["lane_roi"])
        self.assertEqual(context.geometry_candidates["allowed_direction"][0]["direction"], "down")
        self.assertTrue(any(
            item["sufficient_geometry_support"] for item in context.geometry_candidates["stop_line"]
        ))
        self.assertIsNone(context.lane_roi)
        self.assertIsNone(context.stop_line)
        self.assertIsNone(context.allowed_direction)
        self.assertNotEqual(context.decision_state, "AUTO_CONFIRMED")
        self.assertTrue(all(status != "confirmed" for status in context.geometry_status.values()))
        json.dumps(context.as_dict())

    def test_upload_geometry_builds_vertical_stop_line_candidates_for_left_and_right_traffic(self):
        for direction in ("left", "right"):
            with self.subTest(direction=direction), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / f"{direction}.mp4"
                _write_horizontal_geometry_video(path)
                context = estimate_upload_context(
                    path, _HorizontalMotionVehicleModel(direction), conf=0.35, imgsz=640,
                    signal_detector=_GeometrySignalModel(),
                )

            self.assertEqual(context.geometry_candidates["allowed_direction"][0]["direction"], direction)
            self.assertEqual(context.geometry_candidates["lane_roi"][0]["direction"], direction)
            self.assertTrue(context.geometry_candidates["stop_line"])
            line = context.geometry_candidates["stop_line"][0]
            self.assertAlmostEqual(line["coordinates"][0], line["coordinates"][2], delta=0.01)
            self.assertTrue(line["sufficient_geometry_support"])
            self.assertIsNone(context.lane_roi)
            self.assertIsNone(context.stop_line)
            self.assertIsNone(context.allowed_direction)
            self.assertNotEqual(context.decision_state, "AUTO_CONFIRMED")

    def test_no_stop_line_keeps_stop_line_unknown_or_unconfirmed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "without-stop-line.mp4"
            _write_geometry_video(path, stop_lines=())
            context = estimate_upload_context(path, _GeometryVehicleModel(), conf=0.35, imgsz=640)

        self.assertIsNone(context.stop_line)
        self.assertNotEqual(context.geometry_status["stop_line"], "confirmed")
        self.assertFalse(any(
            item["sufficient_geometry_support"] for item in context.geometry_candidates["stop_line"]
        ))

    def test_multiple_hough_lines_remain_ambiguous(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ambiguous-lines.mp4"
            _write_geometry_video(path, stop_lines=(0.50, 0.58))
            context = estimate_upload_context(path, _GeometryVehicleModel(), conf=0.35, imgsz=640)

        candidates = context.geometry_candidates["stop_line"]
        self.assertGreaterEqual(len(candidates), 2)
        self.assertTrue(all(item["ambiguous"] for item in candidates))
        self.assertFalse(any(item["sufficient_geometry_support"] for item in candidates))
        self.assertIn("mơ hồ", " ".join(context.limitations))

    def test_short_or_static_vehicle_tracks_cannot_estimate_direction(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "no-trajectories.mp4"
            _write_geometry_video(path)
            context = estimate_upload_context(path, _VehicleModel(), conf=0.35, imgsz=640)

        self.assertIsNone(context.allowed_direction)
        self.assertFalse(context.geometry_candidates["allowed_direction"])
        self.assertIsNone(context.lane_roi)

    def test_missing_signal_detector_does_not_invent_signal_roi(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "no-signal.mp4"
            _write_geometry_video(path)
            context = estimate_upload_context(path, _GeometryVehicleModel(), conf=0.35, imgsz=640)

        self.assertIsNone(context.signal_roi)
        self.assertEqual(context.geometry_candidates["signal_roi"], ())
        self.assertNotEqual(context.geometry_status["signal_roi"], "confirmed")

    def test_normalized_geometry_is_stable_across_resolution_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            first_path = Path(directory) / "small.mp4"
            second_path = Path(directory) / "large.mp4"
            _write_geometry_video(first_path, 640, 360)
            _write_geometry_video(second_path, 1280, 720)
            first = estimate_upload_context(first_path, _GeometryVehicleModel(), conf=0.35, imgsz=640)
            second = estimate_upload_context(second_path, _GeometryVehicleModel(), conf=0.35, imgsz=640)

        first_poly = first.geometry_candidates["lane_roi"][0]["coordinates"]
        second_poly = second.geometry_candidates["lane_roi"][0]["coordinates"]
        self.assertEqual(len(first_poly), len(second_poly))
        for first_value, second_value in zip(first_poly, second_poly):
            self.assertAlmostEqual(first_value, second_value, delta=0.025)
        self.assertLessEqual(max(second_poly), 1.0)

    def test_uncertain_geometry_never_becomes_violation_eligible(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "uncertain.mp4"
            _write_geometry_video(path, stop_lines=(0.50, 0.58))
            context = estimate_upload_context(
                path, _GeometryVehicleModel(), conf=0.35, imgsz=640,
                signal_detector=_GeometrySignalModel(),
            )

        self.assertNotEqual(context.decision_state, "AUTO_CONFIRMED")
        self.assertEqual(context.decision_state, "NEEDS_CONFIRMATION")
        self.assertIsNone(context.stop_line)
        self.assertIsNone(context.lane_roi)
        self.assertIsNone(context.allowed_direction)
        self.assertTrue(all(status != "confirmed" for status in context.geometry_status.values()))
        self.assertTrue(all(status != "validated" for status in context.geometry_status.values()))

    def test_signal_lane_association_invariant_at_640x360_and_1920x1080(self):
        # Equivalent normalized signal and lane coordinates at two different resolutions.
        class _AlignedSignalModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                return [_Result([_Box(1, (round(0.42 * w), round(0.05 * h), round(0.52 * w), round(0.16 * h)))])]

        with tempfile.TemporaryDirectory() as directory:
            p_sd = Path(directory) / "sd_640x360.mp4"
            p_hd = Path(directory) / "hd_1920x1080.mp4"
            _write_geometry_video(p_sd, 640, 360)
            _write_geometry_video(p_hd, 1920, 1080)
            ctx_sd = estimate_upload_context(p_sd, _GeometryVehicleModel(), conf=0.35, imgsz=640, signal_detector=_AlignedSignalModel())
            ctx_hd = estimate_upload_context(p_hd, _GeometryVehicleModel(), conf=0.35, imgsz=640, signal_detector=_AlignedSignalModel())

        assoc_sd = ctx_sd.confidence_breakdown["signal_roi"]["lane_association"]
        assoc_hd = ctx_hd.confidence_breakdown["signal_roi"]["lane_association"]
        self.assertGreater(assoc_sd, 0.85)
        self.assertGreater(assoc_hd, 0.85)
        self.assertAlmostEqual(assoc_sd, assoc_hd, delta=0.03)
        # Pixel coordinates must raise when passed directly to normalized helper.
        with self.assertRaises(ValueError):
            compute_signal_lane_association((268, 18, 332, 58), (0.3, 0.1, 0.6, 0.1, 0.6, 0.8, 0.3, 0.8), "down")

    def test_hough_fallback_when_yolo_d_missing_and_when_low_confidence(self):
        from types import SimpleNamespace

        class _LowConfYoloD:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                poly = np.asarray(
                    [[0.35 * w, 0.57 * h], [0.65 * w, 0.57 * h], [0.65 * w, 0.60 * h], [0.35 * w, 0.60 * h]],
                    dtype=np.float32,
                )
                return [SimpleNamespace(
                    masks=SimpleNamespace(xy=[poly]),
                    boxes=SimpleNamespace(conf=np.asarray([0.0162], dtype=np.float32)),
                )]

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fallback.mp4"
            _write_geometry_video(path, 640, 360, stop_lines=(0.58,))
            ctx_missing = estimate_upload_context(
                path, _GeometryVehicleModel(), conf=0.35, imgsz=640,
                signal_detector=_GeometrySignalModel(), stop_line_detector=None,
            )
            ctx_low_conf = estimate_upload_context(
                path, _GeometryVehicleModel(), conf=0.35, imgsz=640,
                signal_detector=_GeometrySignalModel(), stop_line_detector=_LowConfYoloD(),
            )

        self.assertEqual(ctx_missing.confidence_breakdown["stop_line"]["active_source"], "opencv_hough")
        self.assertTrue(ctx_missing.stop_line_candidates)

        self.assertEqual(ctx_low_conf.confidence_breakdown["stop_line"]["active_source"], "opencv_hough")
        self.assertTrue(ctx_low_conf.confidence_breakdown["stop_line"]["hough_fallback_used"])
        self.assertEqual(ctx_low_conf.stop_line_geometry["status"], "rejected_low_confidence")
        self.assertIn("low_detector_confidence", ctx_low_conf.stop_line_geometry["rejection_reasons"])
        self.assertIsNone(ctx_low_conf.stop_line)
        self.assertNotEqual(ctx_low_conf.geometry_status["stop_line"], "validated")
        self.assertTrue(ctx_low_conf.stop_line_candidates)
        # Active Hough candidate should be near y=0.58*360=209, never validated from conf=0.0162.
        self.assertAlmostEqual(ctx_low_conf.stop_line_candidates[0][1], round(0.58 * 360), delta=8)

    def test_rooftop_horizontal_line_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rooftop.mp4"
            # Draw ONLY a rooftop line at y=0.08 (above road & signal), no real stop-line.
            _write_geometry_video(path, 640, 360, stop_lines=(0.08,))
            ctx = estimate_upload_context(
                path, _GeometryVehicleModel(), conf=0.35, imgsz=640,
                signal_detector=_GeometrySignalModel(),
            )
        self.assertIsNone(ctx.stop_line)
        self.assertFalse(ctx.stop_line_candidates)
        self.assertEqual(ctx.geometry_status["stop_line"], "unknown")

    def test_pedestrian_crossing_stripes_are_not_mistaken_for_stop_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "zebra.mp4"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8, (640, 360))
            self.assertTrue(writer.isOpened())
            try:
                for index in range(12):
                    frame = np.zeros((360, 640, 3), dtype=np.uint8)
                    frame[2:5, 2:5] = index * 15
                    for x_ratio in (0.36, 0.58):
                        cv2.line(frame, (round(640 * x_ratio), 30), (round(640 * x_ratio), 260), (255, 255, 255), 2)
                    # Draw 4 closely spaced transverse crossing stripes (zebra crossing).
                    for y_ratio in (0.48, 0.53, 0.58, 0.63):
                        cv2.line(frame, (round(640 * 0.34), round(360 * y_ratio)), (round(640 * 0.66), round(360 * y_ratio)), (255, 255, 255), 2)
                    writer.write(frame)
            finally:
                writer.release()
            ctx = estimate_upload_context(path, _GeometryVehicleModel(), conf=0.35, imgsz=640)

        self.assertIsNone(ctx.stop_line)
        self.assertTrue(ctx.pedestrian_crossing_clusters)
        self.assertFalse(any(item["sufficient_geometry_support"] for item in ctx.geometry_candidates["stop_line"]))

    def test_double_edge_thick_stop_bar_merges_into_single_stop_line(self):
        # Create a gray road surface with one solid thick white stop bar (12px tall).
        gray = np.full((360, 640), 70, dtype=np.uint8)
        cv2.rectangle(gray, (round(0.34 * 640), 204), (round(0.66 * 640), 216), 235, -1)
        clusters = [
            {"coordinates": [0.34, 204 / 360, 0.66, 204 / 360], "support_frames": 10},
            {"coordinates": [0.34, 216 / 360, 0.66, 216 / 360], "support_frames": 12},
        ]
        merged = _merge_double_edge_lines(clusters, "down", median_gray=gray, lane_span=0.50)
        self.assertEqual(len(merged), 1)
        self.assertTrue(merged[0]["merged_double_edge"])
        self.assertAlmostEqual(merged[0]["coordinates"][1], 210 / 360, delta=0.005)
        self.assertEqual(merged[0]["support_frames"], 12)

        # Two separated bars with dark asphalt in between must NOT merge.
        gray_sep = np.full((360, 640), 70, dtype=np.uint8)
        cv2.line(gray_sep, (round(0.34 * 640), 180), (round(0.66 * 640), 180), 235, 2)
        cv2.line(gray_sep, (round(0.34 * 640), 209), (round(0.66 * 640), 209), 235, 2)
        sep_clusters = [
            {"coordinates": [0.34, 180 / 360, 0.66, 180 / 360], "support_frames": 10},
            {"coordinates": [0.34, 209 / 360, 0.66, 209 / 360], "support_frames": 10},
        ]
        not_merged = _merge_double_edge_lines(sep_clusters, "down", median_gray=gray_sep, lane_span=0.50)
        self.assertEqual(len(not_merged), 2)

    def test_parallel_outside_lane_and_other_branch_stop_lines_are_rejected(self):
        lane = {"coordinates": [0.40, 0.25, 0.62, 0.25, 0.62, 0.85, 0.40, 0.85], "direction": "up"}
        target_tracks = [
            {
                "class_name": "car",
                "observations": [
                    {"sample_index": 0, "bbox": [0.46, 0.72, 0.54, 0.82]},
                    {"sample_index": 1, "bbox": [0.46, 0.55, 0.54, 0.65]},
                    {"sample_index": 2, "bbox": [0.46, 0.38, 0.54, 0.48]},
                ],
            }
        ]
        cross_tracks = [
            {
                "class_name": "car",
                "observations": [
                    {"sample_index": 0, "bbox": [0.75, 0.28, 0.82, 0.36]},
                    {"sample_index": 1, "bbox": [0.50, 0.28, 0.57, 0.36]},
                    {"sample_index": 2, "bbox": [0.25, 0.28, 0.32, 0.36]},
                ],
            },
            {
                "class_name": "car",
                "observations": [
                    {"sample_index": 0, "bbox": [0.70, 0.30, 0.77, 0.38]},
                    {"sample_index": 1, "bbox": [0.45, 0.30, 0.52, 0.38]},
                    {"sample_index": 2, "bbox": [0.20, 0.30, 0.27, 0.38]},
                ],
            },
        ]
        # 1) Parallel to travel direction ("up") -> rejected.
        parallel = _evaluate_stop_line_candidate(
            [0.50, 0.35, 0.50, 0.75],
            source="opencv_hough", support_frames=12, sampled_frames=12,
            direction="up", lane_candidate=lane, target_tracks=target_tracks,
            all_tracks=target_tracks + cross_tracks, road_y_min=0.22,
            crossing_clusters=[], cross_corridor=(0.36, 0.38),
        )
        self.assertIn("parallel_or_oblique_to_direction", parallel["rejection_reasons"])
        self.assertFalse(parallel["sufficient_geometry_support"])

        # 2) Outside lane ROI (e.g., left adjacent lane x=0.10..0.30) -> rejected.
        outside = _evaluate_stop_line_candidate(
            [0.10, 0.65, 0.30, 0.65],
            source="yoloD", support_frames=10, sampled_frames=12,
            direction="up", lane_candidate=lane, target_tracks=target_tracks,
            all_tracks=target_tracks + cross_tracks, road_y_min=0.22,
            crossing_clusters=[], cross_corridor=(0.36, 0.38),
            detector_confidence=0.65,
        )
        self.assertIn("outside_lane_roi", outside["rejection_reasons"])
        self.assertFalse(outside["sufficient_geometry_support"])

        # 3) Far side of intersection beyond cross-traffic corridor -> rejected.
        far_side = _evaluate_stop_line_candidate(
            [0.40, 0.26, 0.62, 0.26],
            source="opencv_hough", support_frames=12, sampled_frames=12,
            direction="up", lane_candidate=lane, target_tracks=target_tracks,
            all_tracks=target_tracks + cross_tracks, road_y_min=0.22,
            crossing_clusters=[], cross_corridor=(0.36, 0.38),
        )
        self.assertIn("far_side_of_intersection", far_side["rejection_reasons"])
        self.assertFalse(far_side["sufficient_geometry_support"])

        # 4) Vertical line serving perpendicular branch rather than target lane -> rejected.
        other_branch = _evaluate_stop_line_candidate(
            [0.15, 0.26, 0.38, 0.26],
            source="opencv_hough", support_frames=12, sampled_frames=12,
            direction="up", lane_candidate=lane, target_tracks=target_tracks,
            all_tracks=target_tracks + cross_tracks, road_y_min=0.22,
            crossing_clusters=[], cross_corridor=(0.36, 0.38),
        )
        self.assertIn("outside_lane_roi", other_branch["rejection_reasons"])
        self.assertFalse(other_branch["sufficient_geometry_support"])

    def test_left_right_direction_uses_x_for_parallel_lines_and_y_for_signal_association(self):
        # For left/right traffic, two vertical lines far apart in X (0.25 vs 0.65) share Y=[0.24, 0.76],
        # so they must NOT be falsely flagged as nearby parallel markings.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "right_far_lines.mp4"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8, (640, 360))
            self.assertTrue(writer.isOpened())
            try:
                for index in range(12):
                    frame = np.zeros((360, 640, 3), dtype=np.uint8)
                    frame[2:5, 2:5] = index * 15
                    for y_ratio in (0.30, 0.70):
                        cv2.line(frame, (25, round(360 * y_ratio)), (580, round(360 * y_ratio)), (255, 255, 255), 3)
                    # One line inside corridor at x=0.52 and another distant vertical line at x=0.90 (outside).
                    cv2.line(frame, (round(640 * 0.52), round(360 * 0.24)), (round(640 * 0.52), round(360 * 0.76)), (255, 255, 255), 3)
                    cv2.line(frame, (round(640 * 0.90), round(360 * 0.24)), (round(640 * 0.90), round(360 * 0.76)), (255, 255, 255), 3)
                    writer.write(frame)
            finally:
                writer.release()
            ctx = estimate_upload_context(
                path, _HorizontalMotionVehicleModel("right"), conf=0.35, imgsz=640,
                signal_detector=_GeometrySignalModel(),
            )
        top = ctx.geometry_candidates["stop_line"][0]
        self.assertAlmostEqual(top["coordinates"][0], 0.52, delta=0.02)
        self.assertEqual(top["evidence"]["parallel_marking_competition"], 0.0)
        self.assertTrue(top["sufficient_geometry_support"])
        # Signal association for left/right uses Y axis: signal centered at y=0.50 aligns with lane y=[0.30..0.70].
        aligned = compute_signal_lane_association((0.80, 0.45, 0.85, 0.55), (0.10, 0.30, 0.80, 0.30, 0.80, 0.70, 0.10, 0.70), "right")
        misaligned = compute_signal_lane_association((0.80, 0.02, 0.85, 0.08), (0.10, 0.30, 0.80, 0.30, 0.80, 0.70, 0.10, 0.70), "right")
        self.assertGreater(aligned, 0.95)
        self.assertLess(misaligned, 0.20)

    def test_is_violation_ready_gates_stop_line_enabled_persist_events_and_engine(self):
        from unittest.mock import patch
        import app as runtime

        # Partial validated status without concrete stop_line or without AUTO_CONFIRMED is NOT violation ready.
        unready_ctx = MediaAnalysisContext(
            source_path="unready.mp4", width=64, height=48, fps=5.0, frame_count=2,
            stop_line=(4, 24, 60, 24),
            lane_roi=(4, 4, 60, 4, 60, 44, 4, 44),
            allowed_direction="down",
            signal_roi=(40, 2, 60, 14),
            vehicle_detection_roi=(2, 2, 62, 46),
            stop_line_candidates=((4, 24, 60, 24),),
            geometry_status={
                "vehicle_detection_roi": "validated",
                "signal_roi": "estimated",  # NOT validated -> must block!
                "lane_roi": "validated",
                "allowed_direction": "validated",
                "stop_line": "validated",
            },
            geometry_confidence={
                "vehicle_detection_roi": 0.95,
                "signal_roi": 0.70,
                "lane_roi": 0.92,
                "allowed_direction": 0.92,
                "stop_line": 0.90,
            },
        )
        self.assertFalse(unready_ctx.is_violation_ready)

        ready_ctx = MediaAnalysisContext(
            source_path="ready.mp4", width=64, height=48, fps=5.0, frame_count=2,
            stop_line=(4, 24, 60, 24),
            lane_roi=(4, 4, 60, 4, 60, 44, 4, 44),
            allowed_direction="down",
            signal_roi=(40, 2, 60, 14),
            vehicle_detection_roi=(2, 2, 62, 46),
            geometry_status={k: "confirmed" for k in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
            geometry_confidence={k: 1.0 for k in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")},
        )
        self.assertTrue(ready_ctx.is_violation_ready)

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "gate.mp4"
            out_a = Path(directory) / "out_unready.mp4"
            out_b = Path(directory) / "out_ready.mp4"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 5, (64, 48))
            for _ in range(2):
                writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
            writer.release()

            captured_configs: list[tuple[StopLineConfig, tuple[int, int, int, int] | None, bool]] = []

            def fake_process_frame(frame, *args, **kwargs):
                captured_configs.append((kwargs["stop_line_config"], kwargs.get("stop_line_overlay"), kwargs.get("analysis_mode", True)))
                return frame, []

            fake_models = runtime.LoadedModels(object(), object(), object(), None, "cpu")
            with patch.object(runtime, "load_models", return_value=fake_models), \
                 patch.object(runtime, "reset_tracking_state"), \
                 patch.object(runtime, "process_traffic_frame", side_effect=fake_process_frame), \
                 patch.object(runtime, "transcode_video_for_web", side_effect=lambda p: {"path": str(p), "web_ready": True, "frames": 2, "width": 64, "height": 48}):
                res_unready = runtime.process_video(
                    video, out_a, 0.35, 0.25, 640, 640,
                    persist_events=True, source_mode="upload", media_context_override=unready_ctx,
                )
                res_ready = runtime.process_video(
                    video, out_b, 0.35, 0.25, 640, 640,
                    persist_events=True, source_mode="upload", media_context_override=ready_ctx,
                )

            # Unready context: stop_line.enabled=False, persist_events forced False, no candidate overlay drawn.
            self.assertFalse(res_unready["persisted_events"])
            self.assertFalse(captured_configs[0][0].enabled)
            self.assertIsNone(captured_configs[0][1])
            self.assertTrue(captured_configs[0][2])  # analysis_mode=True when persist_events=False

            # Ready context: stop_line.enabled=True, persist_events=True.
            self.assertTrue(res_ready["persisted_events"])
            self.assertTrue(captured_configs[-1][0].enabled)
            self.assertFalse(captured_configs[-1][2])

    def test_multi_lane_same_direction_retains_truck_lane_without_merging_cross_traffic(self):
        # Simulate Download.mp4 geometry:
        # - Left lane (x~0.20): 1 truck moving UP continuously.
        # - Middle lane (x~0.50): 4 motorbikes moving UP continuously.
        # - Cross traffic (y~0.28): 3 cars moving LEFT (different direction -> must NOT merge into target_corridors).
        class _MultiLaneModel:
            def predict(self, source, **kwargs):
                h, w = source.shape[:2]
                idx = round(float(source[2:5, 2:5, 0].mean()) / 15)
                boxes = []
                # Left truck moving UP
                ty = 0.85 - idx * 0.045
                boxes.append(_Box(3, (round(0.12 * w), round((ty - 0.18) * h), round(0.28 * w), round(ty * h))))
                # 4 motorbikes in middle lane moving UP
                for cx in (0.46, 0.49, 0.52, 0.55):
                    my = 0.88 - idx * 0.045
                    boxes.append(_Box(2, (round((cx - 0.025) * w), round((my - 0.10) * h), round((cx + 0.025) * w), round(my * h))))
                # 3 cross-traffic cars moving LEFT in upper intersection
                for cy in (0.26, 0.28, 0.30):
                    cx = 0.78 - idx * 0.045
                    boxes.append(_Box(0, (round((cx - 0.03) * w), round((cy - 0.04) * h), round((cx + 0.03) * w), round(cy * h))))
                res = _Result(boxes)
                res.names = {0: "car", 2: "motorbike", 3: "truck"}
                return [res]

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "multilane.mp4"
            _write_geometry_video(path, 640, 360, stop_lines=(0.82,))
            ctx = estimate_upload_context(path, _MultiLaneModel(), conf=0.35, imgsz=640)

        # Both left truck lane and middle motorbike lane must be present in target_corridors with direction="up",
        # and NO cross-traffic "left" corridor may be merged into target_corridors.
        self.assertGreaterEqual(len(ctx.target_corridors), 2)
        self.assertTrue(all(c["direction"] == "up" for c in ctx.target_corridors))
        all_classes = {cls for c in ctx.target_corridors for cls in c["vehicle_classes"]}
        self.assertIn("truck", all_classes)
        self.assertIn("motorbike", all_classes)
        # Cross traffic remains separated inside approaches with observed_movement_direction="left".
        self.assertTrue(any(ap["observed_movement_direction"] == "left" for ap in ctx.approaches))
        # Road-surface fallback prevents vehicle_detection_roi from collapsing to None on wide scenes.
        self.assertIsNotNone(ctx.road_y_min_ratio)


if __name__ == "__main__":
    unittest.main()
