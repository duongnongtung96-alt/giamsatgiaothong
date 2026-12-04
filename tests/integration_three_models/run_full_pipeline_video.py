"""Run the real three-model pipeline and ByteTrack on an existing test video.

The app receives an isolated temporary database/uploads/output directory. The
saved camera zone comes only from the existing test-only zone JSON. Events are
not persisted. If lane/direction calibration is absent from that fixture,
violation evaluation stays gated and the summary records that limitation.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TEMP = tempfile.TemporaryDirectory(prefix="three_model_video_integration_")
os.environ["TRAFFIC_AI_MODEL_MODE"] = "three_models"
os.environ["TRAFFIC_AI_DB_PATH"] = str(Path(TEMP.name) / "integration.db")
os.environ["TRAFFIC_AI_UPLOAD_DIR"] = str(Path(TEMP.name) / "uploads")
os.environ["TRAFFIC_AI_OUTPUT_DIR"] = str(Path(TEMP.name) / "outputs")

import app as runtime


def main() -> None:
    video = ROOT / "results/video_repair/inputs/cctv_6s_h264.mp4"
    config_path = ROOT / "tests/integration_three_models/configs/video_acceptance_zone.json"
    if not video.is_file():
        raise FileNotFoundError(f"Existing integration video not found: {video}")
    zone = json.loads(config_path.read_text(encoding="utf-8"))
    runtime.save_camera_zone(zone["camera_id"], {
        "stop_line_ratio": zone.get("stop_line_ratio", 0.74),
        "stop_line_x1": zone["stop_line_x1"],
        "stop_line_y1": zone["stop_line_y1"],
        "stop_line_x2": zone["stop_line_x2"],
        "stop_line_y2": zone["stop_line_y2"],
        "direction": zone.get("direction", "down"),
        "signal_roi": zone.get("signal_roi"),
        "lane_roi": zone.get("lane_roi"),
        "allowed_direction": zone.get("allowed_direction"),
        "reference_width": zone["reference_width"],
        "reference_height": zone["reference_height"],
        "location": "TEST ONLY - existing integration fixture",
    })

    models = runtime.load_models()
    signal_names = models.signal_detector.names
    model_names = {str(i): str(signal_names[i]) for i in sorted(signal_names)}
    if tuple(model_names[str(i)] for i in range(len(model_names))) != ("green", "red", "yellow"):
        raise AssertionError(f"YOLO-B runtime class order mismatch: {model_names}")

    output_dir = ROOT / "results/integration_three_models/yolo_b_v2_runtime"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "cctv_6s_h264_result.mp4"
    result = runtime.process_video(
        video,
        output_path,
        conf_a=0.35,
        conf_b=0.25,
        imgsz_a=640,
        imgsz_b=640,
        session_id="v2-runtime-integration",
        persist_events=False,
        camera_id=zone["camera_id"],
    )
    report = {
        "video": str(video.relative_to(ROOT)),
        "video_ground_truth": "not provided",
        "models": runtime.model_runtime_info(),
        "yolo_b_class_names": model_names,
        "inference_completed": result["total_frames"] > 0,
        "frame_count": result["total_frames"],
        "detection_counts_by_model": result["detection_counts"],
        "tracking_counts": result["tracking_counts"],
        "lane_direction_filter": result["lane_direction_filter"],
        "signal_state_counts": result["signal_state_counts"],
        "violation_events_in_memory": len(result["violation_events"]),
        "persisted_events": result["persisted_events"],
        "persisted_event_count": result["persisted_event_count"],
        "timings": result["timings"],
        "total_seconds": result["total_seconds"],
        "output_video": result["output_video"],
    }
    report_path = output_dir / "runtime_v2_full_video.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    runtime.load_models.cache_clear()


if __name__ == "__main__":
    try:
        main()
    finally:
        TEMP.cleanup()
