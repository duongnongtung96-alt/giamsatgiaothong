"""Read-only integration harness for the three new YOLO11 + CBAM checkpoints.

This file deliberately does not change the Flask runtime, templates, database,
or production model configuration.  It loads the three explicitly named
checkpoints, runs bounded CPU smoke/integration tests, and writes only test
artifacts under ``results/integration_three_models``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import sys
import time
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
from ultralytics import YOLO
from ultralytics.nn.modules.conv import CBAM

# Make direct execution from this nested test directory resolve project modules.
BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
TESTS_DIR = BASE_DIR / "tests"
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from model_paths import THREE_MODEL_PATHS
from source.detection_types import Detection, normalize_result_boxes
from source.vehicle_zones import VehicleZoneFilter
from source.violation_engine import SignalStateSmoother, StopLineConfig, ViolationEngine, crossed_stop_line


RESULT_DIR = BASE_DIR / "results" / "integration_three_models"
MODEL_PATHS = THREE_MODEL_PATHS
EXPECTED_CLASSES = {
    "YOLO-A": ("bus", "car", "motorbike", "truck"),
    "YOLO-B": ("green", "red", "yellow"),
    "YOLO-C": ("license_plate",),
}
TRAFFIC_IMAGE = BASE_DIR / "uploads" / "3a3853806a2744fc8859b42bfb0e50b2_sample.jpg"
PLATE_IMAGE = BASE_DIR / "uploads" / "20182c6906574207ba600d442e3b2a33_1793755681747_213613169602811173_g3002204174352851322_2c57caaeb0d373e9d41277448b4be08c.jpg"
VIDEO_PATH = BASE_DIR / "datasets" / "test_videos" / "test_traffic.mp4"
DB_PATH = BASE_DIR / "data" / "traffic_evidence.db"


@dataclass(slots=True)
class ZoneConfig:
    stop_line: StopLineConfig
    signal_roi: tuple[int, int, int, int] | None
    lane_roi: tuple[int, int, int, int] | None
    allowed_direction: str | None
    configured: bool
    source: str
    raw: dict[str, Any]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def checkpoint_inventory() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted((BASE_DIR / "models").glob("**/*.pt")):
        records.append(
            {
                "path": str(path.relative_to(BASE_DIR)),
                "exists": path.is_file(),
                "bytes": path.stat().st_size if path.is_file() else None,
                "sha256": sha256_file(path) if path.is_file() else None,
                "role": next((role for role, candidate in MODEL_PATHS.items() if candidate == path), "legacy_or_unassigned"),
            }
        )
    return records


def _class_tuple(names: Any) -> tuple[str, ...]:
    if not isinstance(names, dict):
        names = dict(names)
    return tuple(str(names[index]) for index in sorted(names))


def inspect_checkpoint(role: str, model: YOLO) -> dict[str, Any]:
    layers = model.model.model
    cbam_layer = layers[17] if len(layers) > 17 else None
    detect_head = layers[-1]
    names = _class_tuple(model.names)
    yaml = getattr(model.model, "yaml", {}) or {}
    architecture = "YOLO11n + CBAM" if yaml.get("scale") == "n" else str(yaml.get("scale") or "unknown")
    children = dict(cbam_layer.named_children()) if cbam_layer is not None else {}
    checks = {
        "architecture_yolo11n": architecture == "YOLO11n + CBAM",
        "cbam_layer_17": isinstance(cbam_layer, CBAM),
        "channel_attention": "channel_attention" in children and children["channel_attention"].__class__.__name__ == "ChannelAttention",
        "spatial_attention": "spatial_attention" in children and children["spatial_attention"].__class__.__name__ == "SpatialAttention",
        "detect_inputs": list(getattr(detect_head, "f", [])) == [17, 20, 23],
        "class_mapping": names == EXPECTED_CLASSES[role],
        "nc": int(getattr(detect_head, "nc", -1)) == len(EXPECTED_CLASSES[role]),
    }
    return {
        "role": role,
        "architecture": architecture,
        "classes": {str(index): name for index, name in enumerate(names)},
        "cbam": {
            "layer": 17,
            "type": cbam_layer.__class__.__name__ if cbam_layer is not None else None,
            "children": sorted(children),
        },
        "detect_inputs": list(getattr(detect_head, "f", [])),
        "nc": int(getattr(detect_head, "nc", -1)),
        "checks": checks,
        "pass": all(checks.values()),
    }


def _tensor_is_finite(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, torch.Tensor):
        return bool(torch.isfinite(value).all().item())
    return True


def result_tensor_finite(result: Any) -> bool:
    boxes = getattr(result, "boxes", None)
    if boxes is None:
        return True
    return all(
        _tensor_is_finite(getattr(boxes, attribute, None))
        for attribute in ("data", "xyxy", "conf", "cls", "id")
    )


def detections_for_output(result: Any, limit: int = 100) -> list[dict[str, Any]]:
    detections = normalize_result_boxes(result)
    return [detection.as_dict() for detection in detections[:limit]]


def run_single_model(model: YOLO, role: str, image_path: Path, confidence: float) -> dict[str, Any]:
    if not image_path.is_file():
        return {"status": "not-run", "reason": f"missing sample: {image_path}"}
    start = time.perf_counter()
    with torch.inference_mode():
        result = model.predict(
            source=str(image_path),
            imgsz=640,
            conf=confidence,
            device="cpu",
            verbose=False,
        )[0]
    elapsed = time.perf_counter() - start
    finite = result_tensor_finite(result)
    detections = detections_for_output(result)
    output_path = RESULT_DIR / f"{role.lower().replace('-', '_')}_independent.jpg"
    plotted = result.plot()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), plotted)
    payload = {
        "status": "pass" if finite else "fail",
        "sample": str(image_path.relative_to(BASE_DIR)),
        "elapsed_seconds": round(elapsed, 4),
        "cpu_fps_single_call": round(1.0 / elapsed, 3) if elapsed > 0 else 0.0,
        "tensor_finite": finite,
        "detections": detections,
        "annotated_output": str(output_path.relative_to(BASE_DIR)),
    }
    if role == "YOLO-C" and detections:
        image = cv2.imread(str(image_path))
        best = max(detections, key=lambda item: float(item["confidence"]))
        if image is not None:
            plate_crop = _crop(image, tuple(best["bbox"]))
            crop_path = RESULT_DIR / "yolo_c_independent_plate_crop.jpg"
            if plate_crop is not None:
                cv2.imwrite(str(crop_path), plate_crop)
            payload["ocr"] = _ocr_details(plate_crop)
            payload["ocr_crop"] = str(crop_path.relative_to(BASE_DIR)) if plate_crop is not None else None
    return payload


def _read_experiment_config(config_path: Path | None) -> dict[str, Any]:
    if config_path is None:
        return {}
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Không đọc được cấu hình thử nghiệm {config_path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Cấu hình thử nghiệm phải là một JSON object.")
    return payload


def read_zone_config(frame_width: int, frame_height: int, config_path: Path | None = None) -> ZoneConfig:
    raw: dict[str, Any] = {}
    if DB_PATH.is_file():
        try:
            db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM camera_zones WHERE camera_id = ? LIMIT 1", ("CAM-01",)).fetchone()
            if row is not None:
                raw = dict(row)
            db.close()
        except (OSError, sqlite3.Error) as exc:
            raw = {"read_error": str(exc)}

    experiment = _read_experiment_config(config_path)
    if experiment:
        stop_line = experiment.get("stop_line") or {}
        if not isinstance(stop_line, dict):
            raise ValueError("stop_line trong cấu hình thử nghiệm phải là JSON object.")
        raw = {
            **raw,
            "camera_id": experiment.get("camera_id", raw.get("camera_id", "CAM-01")),
            "reference_width": experiment.get("reference_width", frame_width),
            "reference_height": experiment.get("reference_height", frame_height),
            "stop_line_ratio": stop_line.get("stop_line_ratio", raw.get("stop_line_ratio", 0.74)),
            "stop_line_x1": stop_line.get("x1", raw.get("stop_line_x1", 0)),
            "stop_line_x2": stop_line.get("x2", raw.get("stop_line_x2", 0)),
            "stop_line_y1": stop_line.get("y1", raw.get("stop_line_y1")),
            "stop_line_y2": stop_line.get("y2", raw.get("stop_line_y2")),
            "stop_line_configured": int(bool(stop_line.get("enabled", False))),
            "direction": stop_line.get("direction", raw.get("direction", "down")),
            "hysteresis_px": stop_line.get("hysteresis_px", 8),
            "signal_roi_json": json.dumps(experiment.get("signal_roi"), ensure_ascii=False)
            if experiment.get("signal_roi") is not None
            else None,
            "lane_roi_json": json.dumps(experiment.get("lane_roi"), ensure_ascii=False)
            if experiment.get("lane_roi") is not None else None,
            "allowed_direction": experiment.get("allowed_direction"),
        }

    configured = bool(raw.get("stop_line_configured")) and raw.get("stop_line_y1") is not None and raw.get("stop_line_y2") is not None
    reference_width = int(raw.get("reference_width") or frame_width)
    reference_height = int(raw.get("reference_height") or frame_height)
    scale_x = frame_width / reference_width if reference_width else 1.0
    scale_y = frame_height / reference_height if reference_height else 1.0
    stop_line = StopLineConfig(
        stop_line_ratio=float(raw.get("stop_line_ratio") or 0.74),
        stop_line_x1=int(float(raw.get("stop_line_x1") or 0) * scale_x),
        stop_line_x2=int(float(raw.get("stop_line_x2") or 0) * scale_x),
        stop_line_y1=int(float(raw["stop_line_y1"]) * scale_y) if raw.get("stop_line_y1") is not None else None,
        stop_line_y2=int(float(raw["stop_line_y2"]) * scale_y) if raw.get("stop_line_y2") is not None else None,
        direction=str(raw.get("direction") or "down"),
        hysteresis_px=int(raw.get("hysteresis_px") or 8),
        enabled=configured,
    )
    signal_roi = None
    signal_roi_json = raw.get("signal_roi_json")
    if signal_roi_json:
        try:
            values = json.loads(signal_roi_json)
            if isinstance(values, list) and len(values) == 4:
                signal_roi = tuple(int(float(value) * scale) for value, scale in zip(values, (scale_x, scale_y, scale_x, scale_y)))  # type: ignore[assignment]
        except (TypeError, ValueError, json.JSONDecodeError):
            signal_roi = None
    lane_roi = None
    lane_roi_json = raw.get("lane_roi_json")
    if lane_roi_json:
        try:
            values = json.loads(lane_roi_json)
            if isinstance(values, list) and len(values) == 4:
                lane_roi = tuple(int(float(value) * scale) for value, scale in zip(values, (scale_x, scale_y, scale_x, scale_y)))
        except (TypeError, ValueError, json.JSONDecodeError):
            lane_roi = None
    return ZoneConfig(
        stop_line=stop_line,
        signal_roi=signal_roi,
        lane_roi=lane_roi,
        allowed_direction=str(raw.get("allowed_direction") or "") or None,
        configured=configured,
        source=(f"json:{config_path.relative_to(BASE_DIR)}" if config_path is not None else "data/traffic_evidence.db:CAM-01" if raw else "not configured"),
        raw=raw,
    )


def state_from_light_detections(detections: list[Detection], signal_roi: tuple[int, int, int, int] | None) -> str:
    if signal_roi is None:
        return "unknown"
    states = {"red_light": "red", "green_light": "green", "yellow_light": "yellow",
              "red": "red", "green": "green", "yellow": "yellow"}
    scores: dict[str, float] = {"red": 0.0, "yellow": 0.0, "green": 0.0}
    for detection in detections:
        if detection.class_name not in states:
            continue
        x1, y1, x2, y2 = detection.bbox
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        if signal_roi[0] <= cx <= signal_roi[2] and signal_roi[1] <= cy <= signal_roi[3]:
            state = states[detection.class_name]
            scores[state] = max(scores[state], detection.confidence)
    candidates = [state for state, score in scores.items() if score >= 0.25]
    return candidates[0] if len(candidates) == 1 else "unknown"


def _crop(frame: np.ndarray, bbox: tuple[float, float, float, float]) -> np.ndarray | None:
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = map(int, bbox)
    crop = frame[max(0, y1):min(height, y2), max(0, x1):min(width, x2)]
    return crop if crop.size else None


def _longest_consecutive(values: list[int]) -> int:
    if not values:
        return 0
    unique = sorted(set(values))
    longest = current = 1
    for previous, value in zip(unique, unique[1:]):
        current = current + 1 if value == previous + 1 else 1
        longest = max(longest, current)
    return longest


def run_logic_components() -> dict[str, Any]:
    engine = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=400, enabled=True))
    before = Detection(1, "car", 0.9, (100, 60, 160, 100), track_id=7)
    crossing = Detection(1, "car", 0.9, (100, 130, 160, 170), track_id=7)
    red_first = engine.evaluate(before, signal_state="red", frame_shape=(200, 400, 3))
    red_crossing = engine.evaluate(crossing, signal_state="red", frame_shape=(200, 400, 3))
    repeated = engine.evaluate(crossing, signal_state="red", frame_shape=(200, 400, 3))
    green_engine = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=400, enabled=True))
    green_engine.evaluate(before, signal_state="green", frame_shape=(200, 400, 3))
    green_crossing = green_engine.evaluate(crossing, signal_state="green", frame_shape=(200, 400, 3))
    unknown_engine = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=400, enabled=True))
    unknown_engine.evaluate(before, signal_state="unknown", frame_shape=(200, 400, 3))
    unknown_crossing = unknown_engine.evaluate(crossing, signal_state="unknown", frame_shape=(200, 400, 3))
    disabled = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=400, enabled=False)).evaluate(
        crossing, signal_state="red", frame_shape=(200, 400, 3)
    )
    no_track = ViolationEngine(StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=400, enabled=True)).evaluate(
        Detection(1, "car", 0.9, (100, 130, 160, 170), track_id=None), signal_state="red", frame_shape=(200, 400, 3)
    )
    smoother = SignalStateSmoother(window_size=3, minimum_votes=2)
    vehicle_zone_filter = VehicleZoneFilter(zone.lane_roi, zone.allowed_direction)
    smoother_values = [smoother.update(value) for value in ("unknown", "red", "red", "unknown")]
    checks = {
        "first_frame_not_event": not red_first,
        "red_crossing_event": red_crossing,
        "deduplicated": not repeated,
        "green_fail_safe": not green_crossing,
        "unknown_fail_safe": not unknown_crossing,
        "disabled_stopline_fail_safe": not disabled,
        "missing_track_fail_safe": not no_track,
        "smoother_unknown_red_red_unknown": smoother_values == ["unknown", "unknown", "red", "unknown"],
        "directional_crossing": crossed_stop_line((100, 90), (100, 125), stop_y=110, x1=0, x2=400),
        "yolo_c_gate_requires_valid_red_event": bool(red_crossing and not green_crossing and not unknown_crossing and not disabled),
    }
    return {"status": "pass" if all(checks.values()) else "fail", "checks": checks, "smoother_values": smoother_values}


def _ocr_details(crop: np.ndarray | None) -> dict[str, Any]:
    """Call the existing production OCR helper without invoking Flask routes."""

    if crop is None or crop.size == 0:
        return {"normalized_ocr": "UNKNOWN", "validation_status": "no_crop"}
    try:
        from app import ocr_plate_details

        return ocr_plate_details(crop)
    except Exception as exc:  # pragma: no cover - environment-dependent OCR
        return {"normalized_ocr": "UNKNOWN", "validation_status": "error", "error": str(exc)}


def run_video_pipeline(models: dict[str, YOLO], max_frames: int, config_path: Path | None = None) -> dict[str, Any]:
    if not VIDEO_PATH.is_file():
        return {"status": "not-run", "reason": f"missing video: {VIDEO_PATH}"}
    cap = cv2.VideoCapture(str(VIDEO_PATH))
    if not cap.isOpened():
        return {"status": "not-run", "reason": "OpenCV could not open sample video"}
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    zone = read_zone_config(width, height, config_path=config_path)
    engine = ViolationEngine(zone.stop_line)
    smoother = SignalStateSmoother(window_size=3, minimum_votes=2)
    frame_buffer: deque[tuple[int, np.ndarray]] = deque(maxlen=5)
    observations: defaultdict[int, list[int]] = defaultdict(list)
    class_counts: dict[str, Counter[str]] = {role: Counter() for role in models}
    timings = Counter()
    violations: list[dict[str, Any]] = []
    frames_both_inferred = 0
    finite_outputs = True
    preview_written = False
    processed = 0

    try:
        while processed < max_frames:
            ok, frame = cap.read()
            if not ok:
                break
            frame_buffer.append((processed, frame.copy()))
            timestamp = processed / fps if fps > 0 else None

            start = time.perf_counter()
            with torch.inference_mode():
                result_a = models["YOLO-A"].track(
                    source=frame,
                    imgsz=640,
                    conf=0.25,
                    device="cpu",
                    persist=True,
                    tracker="bytetrack.yaml",
                    verbose=False,
                )[0]
            timings["YOLO-A"] += time.perf_counter() - start
            start = time.perf_counter()
            with torch.inference_mode():
                result_b = models["YOLO-B"].predict(
                    source=frame,
                    imgsz=640,
                    conf=0.25,
                    device="cpu",
                    verbose=False,
                )[0]
            timings["YOLO-B"] += time.perf_counter() - start
            frames_both_inferred += 1
            finite_outputs = finite_outputs and result_tensor_finite(result_a) and result_tensor_finite(result_b)

            vehicle_detections = normalize_result_boxes(result_a, frame_index=processed, timestamp=timestamp, model_type="vehicle_detector")
            light_detections = normalize_result_boxes(
                result_b, frame_index=processed, timestamp=timestamp,
                model_type="traffic_light_detector",
                class_aliases={"red": "red_light", "green": "green_light", "yellow": "yellow_light"},
            )
            signal_state = smoother.update(state_from_light_detections(light_detections, zone.signal_roi))
            for detection in vehicle_detections:
                class_counts["YOLO-A"][detection.class_name] += 1
                if detection.track_id is not None:
                    observations[detection.track_id].append(processed)
            for detection in light_detections:
                class_counts["YOLO-B"][detection.class_name] += 1

            annotated = frame.copy()
            for detection in vehicle_detections:
                x1, y1, x2, y2 = map(int, detection.bbox)
                cv2.rectangle(annotated, (x1, y1), (x2, y2), (255, 180, 0), 2)
                label = f"{detection.class_name}"
                if detection.track_id is not None:
                    label += f" id={detection.track_id}"
                cv2.putText(annotated, label, (x1, max(18, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 180, 0), 1, cv2.LINE_AA)
                if detection.track_id is None:
                    continue
                zone_decision = vehicle_zone_filter.update(detection.track_id, detection.bbox, processed)
                if not zone_decision.allowed:
                    continue
                should_violate = engine.evaluate(detection, signal_state=signal_state, frame_shape=frame.shape)
                if not should_violate:
                    continue
                vehicle_crop = _crop(frame, detection.bbox)
                c_start = time.perf_counter()
                with torch.inference_mode():
                    result_c = models["YOLO-C"].predict(source=vehicle_crop, imgsz=640, conf=0.22, device="cpu", verbose=False)[0] if vehicle_crop is not None else None
                timings["YOLO-C"] += time.perf_counter() - c_start
                finite_outputs = finite_outputs and (result_c is None or result_tensor_finite(result_c))
                plate_detections = normalize_result_boxes(result_c) if result_c is not None else []
                best_plate = max(plate_detections, key=lambda item: item.confidence, default=None)
                plate_crop = _crop(vehicle_crop, best_plate.bbox) if best_plate is not None and vehicle_crop is not None else None
                violations.append(
                    {
                        "track_id": detection.track_id,
                        "frame_index": processed,
                        "timestamp_seconds": timestamp,
                        "signal_state": signal_state,
                        "vehicle": detection.as_dict(),
                        "plate_detections": [item.as_dict() for item in plate_detections],
                        "ocr": _ocr_details(plate_crop),
                        "buffer_frame_indices": [index for index, _ in frame_buffer],
                    }
                )

            cv2.putText(annotated, f"frame={processed} signal={signal_state.upper()} ROI={'yes' if zone.signal_roi else 'no'} stopline={'yes' if zone.configured else 'no'}", (12, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA)
            if not preview_written:
                RESULT_DIR.mkdir(parents=True, exist_ok=True)
                preview_written = bool(cv2.imwrite(str(RESULT_DIR / "pipeline_preview.jpg"), annotated))
            processed += 1
    finally:
        cap.release()

    consecutive = {str(track_id): _longest_consecutive(frames) for track_id, frames in observations.items()}
    total_elapsed = sum(timings.values())
    tracking_pass = any(length >= 2 for length in consecutive.values())
    e2e_ready = bool(zone.configured and zone.signal_roi and processed > 0 and tracking_pass and finite_outputs)
    status = "pass" if processed > 0 and frames_both_inferred == processed and finite_outputs else "fail"
    experiment = _read_experiment_config(config_path)
    ground_truth = experiment.get("ground_truth") if isinstance(experiment, dict) else None
    verified_violation = bool(isinstance(ground_truth, dict) and ground_truth.get("red_light_violation_verified"))
    return {
        "status": status,
        "video": str(VIDEO_PATH.relative_to(BASE_DIR)),
        "video_fps": round(fps, 3),
        "size": [width, height],
        "frames_processed": processed,
        "frame_cap": max_frames,
        "frames_a_and_b_same_frame": frames_both_inferred == processed and processed > 0,
        "tensor_outputs_finite": finite_outputs,
        "track_ids": sorted(int(track_id) for track_id in observations),
        "track_longest_consecutive_frames": consecutive,
        "bytetrack_continuity_pass": tracking_pass,
        "signal_class_counts": {role: dict(counts) for role, counts in class_counts.items()},
        "zone": {
            "source": zone.source,
            "configured": zone.configured,
            "signal_roi": list(zone.signal_roi) if zone.signal_roi else None,
            "lane_roi": list(zone.lane_roi) if zone.lane_roi else None,
            "allowed_direction": zone.allowed_direction,
            "vehicle_gate_configured": vehicle_zone_filter.configured,
            "stop_line": asdict(zone.stop_line),
            "raw": zone.raw,
        },
        "violation_events": violations,
        "violation_event_count": len(violations),
        "yolo_c_calls": len(violations),
        "yolo_c_gate_rule": "only ViolationEngine event with valid track + configured stopline + red signal",
        "e2e_three_model_decision_pass": e2e_ready and len(violations) > 0,
        "video_e2e_status": "RUNNABLE_WITH_VERIFIED_GROUND_TRUTH" if verified_violation else "NOT_RUN",
        "video_e2e_reason": "No verified red-light violation ground truth was supplied; synthetic component tests cover the decision gate.",
        "cpu_seconds_by_model": {role: round(float(timings[role]), 4) for role in ("YOLO-A", "YOLO-B", "YOLO-C")},
        "average_model_ms_per_processed_frame": {
            role: round(float(timings[role]) * 1000.0 / processed, 2) if processed else 0.0
            for role in ("YOLO-A", "YOLO-B", "YOLO-C")
        },
        "pipeline_model_fps": round(processed / total_elapsed, 3) if total_elapsed > 0 else 0.0,
        "preview": str((RESULT_DIR / "pipeline_preview.jpg").relative_to(BASE_DIR)) if preview_written else None,
        "limitations": [
            "No violation is concluded without configured stop line, signal ROI, lane ROI and allowed direction.",
            "OCR is evaluated only if a real gated YOLO-C event occurs; UNKNOWN is retained otherwise.",
            "This is a smoke/integration run without labeled ground truth and is not an accuracy benchmark.",
        ],
    }


def run(max_frames: int, config_path: Path | None = None) -> dict[str, Any]:
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    before_db = sha256_file(DB_PATH) if DB_PATH.is_file() else None
    inventory = checkpoint_inventory()
    models: dict[str, YOLO] = {}
    model_checks: dict[str, Any] = {}
    independent: dict[str, Any] = {}
    load_errors: dict[str, str] = {}
    samples = {"YOLO-A": TRAFFIC_IMAGE, "YOLO-B": TRAFFIC_IMAGE, "YOLO-C": PLATE_IMAGE}
    for role, path in MODEL_PATHS.items():
        if not path.is_file():
            load_errors[role] = f"missing checkpoint: {path}"
            continue
        try:
            models[role] = YOLO(str(path))
            model_checks[role] = inspect_checkpoint(role, models[role])
            if model_checks[role]["pass"]:
                independent[role] = run_single_model(models[role], role, samples[role], confidence=0.22)
        except Exception as exc:  # pragma: no cover - checkpoint/runtime dependent
            load_errors[role] = f"{type(exc).__name__}: {exc}"

    hard_gate = set(models) == set(MODEL_PATHS) and not load_errors and all(item["pass"] for item in model_checks.values())
    logic = run_logic_components()
    pipeline = run_video_pipeline(models, max_frames, config_path=config_path) if hard_gate else {"status": "not-run", "reason": "model load/architecture/class gate failed", "load_errors": load_errors}
    after_db = sha256_file(DB_PATH) if DB_PATH.is_file() else None
    checkpoint_after = {record["path"]: record["sha256"] for record in checkpoint_inventory()}
    checkpoint_unchanged = all(record["sha256"] == checkpoint_after.get(record["path"]) for record in inventory)
    result = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "runtime": {"device": "cpu", "torch": torch.__version__, "ultralytics": getattr(__import__("ultralytics"), "__version__", "unknown")},
        "checkpoint_inventory": inventory,
        "model_paths": {role: str(path.relative_to(BASE_DIR)) for role, path in MODEL_PATHS.items()},
        "experiment_config": str(config_path.relative_to(BASE_DIR)) if config_path is not None else None,
        "model_checks": model_checks,
        "load_errors": load_errors,
        "independent_models": independent,
        "logic_components": logic,
        "pipeline": pipeline,
        "safety": {
            "model_files_unchanged_during_run": checkpoint_unchanged,
            "database_sha256_before": before_db,
            "database_sha256_after": after_db,
            "production_database_unchanged": before_db == after_db,
            "production_runtime_modified": False,
            "official_violation_records_written": False,
        },
        "gates": {
            "all_three_load": hard_gate,
            "all_architecture_and_mapping_checks": hard_gate,
            "all_independent_tensor_checks": all(item.get("status") == "pass" for item in independent.values()) and len(independent) == 3,
            "logic_fail_safe": logic["status"] == "pass",
            "pipeline_smoke": pipeline.get("status") == "pass",
            "end_to_end_with_configured_roi": pipeline.get("e2e_three_model_decision_pass") is True,
        },
    }
    (RESULT_DIR / "integration_results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-frames", type=int, default=60, help="bounded number of real video frames for CPU integration smoke")
    parser.add_argument("--config", type=Path, help="test-only JSON with stop_line and signal_roi; never written to production DB")
    args = parser.parse_args()
    config_path = args.config
    if config_path is not None and not config_path.is_absolute():
        config_path = BASE_DIR / config_path
    result = run(max(1, args.max_frames), config_path=config_path)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result["gates"]["all_three_load"] and result["gates"]["all_independent_tensor_checks"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
