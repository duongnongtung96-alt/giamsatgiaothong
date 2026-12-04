"""Real-checkpoint smoke/integration for the official YOLO-B V2 runtime.

Runs the existing frame-processing function with real YOLO-A/B/C checkpoints.
The experiment writes only under results/integration_three_models and uses a
temporary database; no violation evidence is persisted.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT = ROOT / "results/integration_three_models/yolo_b_v2_runtime/frames24"
TEMP = tempfile.TemporaryDirectory(prefix="yolo_b_profile_integration_")
os.environ["TRAFFIC_AI_MODEL_MODE"] = "three_models"
os.environ["TRAFFIC_AI_DB_PATH"] = str(Path(TEMP.name) / "integration.db")
os.environ["TRAFFIC_AI_UPLOAD_DIR"] = str(Path(TEMP.name) / "uploads")
os.environ["TRAFFIC_AI_OUTPUT_DIR"] = str(Path(TEMP.name) / "outputs")

import app as runtime
from source.detection_types import Detection
from source.model_config import TRAFFIC_LIGHT_V2_CLASSES
from source.violation_engine import SignalStateSmoother, StopLineConfig, ViolationEngine


class RecordingEngine(ViolationEngine):
    def __init__(self) -> None:
        super().__init__(StopLineConfig(enabled=False))
        self.states: list[str] = []

    def evaluate(self, detection, *, signal_state: str, frame_shape: tuple[int, ...]) -> bool:
        self.states.append(signal_state)
        return super().evaluate(detection, signal_state=signal_state, frame_shape=frame_shape)


def read_image(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise RuntimeError(f"Cannot decode sample image: {path}")
    return image


def roi_for(source: str, width: int, height: int) -> tuple[int, int, int, int] | None:
    if source.replace("\\", "/").endswith("datasets/test_videos/test_traffic.mp4"):
        config_path = ROOT / "tests/integration_three_models/configs/sample_traffic_roi.json"
    else:
        config_path = ROOT / "tests/integration_three_models/configs/video_acceptance_zone.json"
    config: dict[str, Any] = json.loads(config_path.read_text(encoding="utf-8"))
    reference_width = int(config.get("reference_width") or width)
    reference_height = int(config.get("reference_height") or height)
    x_scale, y_scale = width / reference_width, height / reference_height
    values = config.get("signal_roi")
    if not values or len(values) != 4:
        return None
    return tuple(int(float(value) * scale) for value, scale in zip(values, (x_scale, y_scale, x_scale, y_scale)))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=24, help="maximum existing extracted frames to process")
    args = parser.parse_args()

    # Use the production default mapping with a test-only database and outputs.
    runtime.MODEL_CONFIG = runtime.build_functional_model_config(ROOT, mode=runtime.THREE_MODELS_MODE)
    runtime.MODEL_A_PATH = runtime.MODEL_CONFIG.vehicle_detector.checkpoint
    runtime.MODEL_B_PATH = runtime.MODEL_CONFIG.traffic_light_detector.checkpoint
    runtime.MODEL_C_PATH = runtime.MODEL_CONFIG.plate_detector.checkpoint
    runtime.load_models.cache_clear()
    models = runtime.load_models()
    model_a = models.vehicle_detector
    model_b = models.signal_detector
    model_c = models.plate_detector
    device = models.device

    manifest_path = ROOT / "results/integration_three_models/yolo_b_phase3/cctv_extraction_manifest.json"
    records = json.loads(manifest_path.read_text(encoding="utf-8"))[: max(0, args.limit)]
    out_dir = OUT / "v2"
    annotated_dir = out_dir / "annotated"
    annotated_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    current_source = None
    track_history: dict[int, dict[str, Any]] = {}
    smoother = SignalStateSmoother(window_size=3, minimum_votes=2)
    engine = RecordingEngine()

    for index, record in enumerate(records):
        source = str(record["video_source"])
        if source != current_source:
            runtime.reset_tracking_state(model_a)
            track_history = {}
            smoother.reset()
            engine = RecordingEngine()
            current_source = source
        image_path = ROOT / Path(record["image"].replace("\\", "/"))
        frame = read_image(image_path)
        roi = roi_for(source, frame.shape[1], frame.shape[0])
        metadata: dict[str, Any] = {}
        engine_call_start = len(engine.states)
        annotated, events = runtime.process_traffic_frame(
            frame,
            conf_a=0.35,
            conf_b=0.25,
            imgsz_a=640,
            imgsz_b=640,
            track_history=track_history,
            frame_index=int(record["frame_index"]),
            source_id=f"v2:{record['sample_id']}",
            timestamp_seconds=float(record["timestamp_s"]),
            stop_line_config=StopLineConfig(enabled=False),
            signal_roi=roi,
            violation_engine=engine,
            signal_smoother=smoother,
            use_tracking=True,
            analysis_mode=True,
            run_ocr=False,
            frame_metadata=metadata,
        )
        signal_detections = [
            detection for detection in metadata.get("detections", [])
            if detection.get("model_type") == "traffic_light_detector"
        ]
        normalized_signal_detections = [
            Detection(
                class_id=int(detection["class_id"]),
                class_name=str(detection["class_name"]),
                confidence=float(detection["confidence"]),
                bbox=tuple(float(value) for value in detection["bbox"]),
                raw_class_name=str(detection.get("raw_class_name", detection["class_name"])),
            )
            for detection in signal_detections
        ]
        full_frame_state = runtime.detect_signal_state(
            None,
            (0, 0, frame.shape[1], frame.shape[0]),
            detections=normalized_signal_detections,
        )
        output_path = annotated_dir / image_path.name
        runtime.write_evidence_image(output_path, annotated)
        rows.append({
            "sample_id": record["sample_id"],
            "source": source,
            "frame_index": record["frame_index"],
            "timestamp_s": record["timestamp_s"],
            "signal_roi": list(roi) if roi else None,
            "raw_signal_state": metadata.get("raw_signal_state", "unknown"),
            "smoothed_signal_state": metadata.get("signal_state", "unknown"),
            "full_frame_diagnostic_state_roi_ignored": full_frame_state,
            "signal_detections": signal_detections,
            "vehicle_detections": metadata.get("vehicle_detections", 0),
            "plate_detections": metadata.get("plate_detections", 0),
            "engine_evaluate_calls": len(engine.states) - engine_call_start,
            "engine_received_states": engine.states[engine_call_start:],
            "events": len(events),
            "annotated_output": str(output_path.relative_to(ROOT)),
        })

    model_names = tuple(model_b.names[index] for index in sorted(model_b.names))
    if model_names != TRAFFIC_LIGHT_V2_CLASSES:
        raise AssertionError(f"Loaded V2 mapping mismatch: {model_names}")
    summary = {
        "profile": "v2",
        "device": device,
        "checkpoint": str(runtime.MODEL_CONFIG.traffic_light_detector.checkpoint.relative_to(ROOT)),
        "model_names": {str(key): value for key, value in model_b.names.items()},
        "all_three_models_loaded": all(model is not None for model in (model_a, model_b, model_c)),
        "sample_count": len(rows),
        "raw_signal_state_counts": dict(Counter(row["raw_signal_state"] for row in rows)),
        "smoothed_signal_state_counts": dict(Counter(row["smoothed_signal_state"] for row in rows)),
        "full_frame_diagnostic_state_counts_roi_ignored": dict(Counter(row["full_frame_diagnostic_state_roi_ignored"] for row in rows)),
        "total_signal_detections": sum(len(row["signal_detections"]) for row in rows),
        "total_vehicle_detections": sum(row["vehicle_detections"] for row in rows),
        "total_plate_detections": sum(row["plate_detections"] for row in rows),
        "engine_evaluate_calls": sum(row["engine_evaluate_calls"] for row in rows),
        "engine_states_received": dict(Counter(state for row in rows for state in row["engine_received_states"])),
        "violation_events": sum(row["events"] for row in rows),
        "samples": rows,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "integration.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key != "samples"}, ensure_ascii=False, indent=2))
    runtime.load_models.cache_clear()
    TEMP.cleanup()


if __name__ == "__main__":
    main()
