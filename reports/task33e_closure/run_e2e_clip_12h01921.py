from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "reports" / "task33e_closure"
OUT_DIR.mkdir(parents=True, exist_ok=True)
ISOLATED_DB = OUT_DIR / "task33e_isolated.db"
ISOLATED_OUT = OUT_DIR / "e2e_outputs"
ISOLATED_OUT.mkdir(parents=True, exist_ok=True)
if ISOLATED_DB.exists():
    ISOLATED_DB.unlink()

os.environ["TRAFFIC_AI_DB_PATH"] = str(ISOLATED_DB)
os.environ["TRAFFIC_AI_OUTPUT_DIR"] = str(ISOLATED_OUT)
sys.path.insert(0, str(ROOT))

import app as traffic_app
from source.media_analysis import confirm_media_context, estimate_upload_context, validate_confirmed_geometry

VIDEO_PATH = ROOT / "datasets" / "test_videos" / "Clip-12H-019.21-Vuot.mp4"


def main() -> None:
    traffic_app.initialize_evidence_db()
    loaded = traffic_app.load_models()

    # 1. Verify multi-aspect signal analyzer on real frame 160
    cap = cv2.VideoCapture(str(VIDEO_PATH))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 160)
    ok, f160 = cap.read()
    cap.release()
    assert ok and f160 is not None
    signal_roi = (1190, 235, 1280, 415)
    aspects = traffic_app.analyze_signal_head_aspects(f160, signal_roi)
    print("MULTI-ASPECT AT F160:", json.dumps(aspects, indent=2))

    # 2. Estimate upload context + Admin Geometry Review confirmation (using YOLO-D stop-line y~588 & confirmed signal ROI)
    ctx = estimate_upload_context(
        VIDEO_PATH,
        vehicle_detector=loaded.vehicle_detector,
        signal_detector=loaded.signal_detector,
        stop_line_detector=loaded.stop_line_detector,
        conf=0.35,
        imgsz=640,
    )
    # Confirm geometry via standard Admin Geometry Review API (validate_confirmed_geometry + confirm_media_context)
    validated_geom = validate_confirmed_geometry(
        {
            "vehicle_detection_roi": [400, 280, 1220, 1075],
            "signal_roi": list(signal_roi),
            "lane_roi": [460, 1070, 580, 320, 1060, 320, 1190, 1070],
            "allowed_direction": "up",
            "direction_vector": [820, 860, 820, 420],
            "stop_line": [610, 588, 1025, 588],
        },
        width=ctx.width,
        height=ctx.height,
    )
    confirmed_ctx = confirm_media_context(
        ctx,
        validated_geom,
        confirmed_by="admin_task33e_review",
    )

    t0 = time.perf_counter()
    out_video = ISOLATED_OUT / "Clip-12H-019.21-Vuot_result.mp4"
    stats = traffic_app.process_video(
        VIDEO_PATH,
        out_video,
        conf_a=0.35,
        conf_b=0.25,
        imgsz_a=640,
        imgsz_b=640,
        camera_id="CAM-DEMO-12H01921",
        source_mode="upload",
        persist_events=True,
        media_context_override=confirmed_ctx,
    )
    elapsed = round(time.perf_counter() - t0, 2)

    events = stats.get("violation_events") or []
    # Check SQLite isolated DB
    with sqlite3.connect(ISOLATED_DB) as conn:
        conn.row_factory = sqlite3.Row
        db_rows = [dict(r) for r in conn.execute("SELECT id, plate, vehicle_type, camera_id, status, evidence_path, vehicle_crop_path, plate_crop_path FROM violations").fetchall()]

    result = {
        "elapsed_s": elapsed,
        "multi_aspect_f160": aspects,
        "output_video_exists": out_video.exists() and out_video.stat().st_size > 0,
        "output_video_mb": round(out_video.stat().st_size / (1024 * 1024), 2) if out_video.exists() else 0.0,
        "violation_count": len(events),
        "stats_keys": sorted(list(stats.keys())),
        "violation_summary": stats.get("violation_summary"),
        "signal_state_counts": stats.get("signal_state_counts"),
        "crossing_gate": stats.get("crossing_gate"),
        "tracking_counts": stats.get("tracking_counts"),
        "stop_line_configured": stats.get("stop_line_configured"),
        "geometry_decision": stats.get("geometry_decision"),
        "events": [
            {
                "track_id": ev.get("track_id"),
                "vehicle_type": ev.get("vehicle_type"),
                "plate": ev.get("plate"),
                "crossing_timestamp_seconds": ev.get("crossing_timestamp_seconds"),
                "signal_state": ev.get("signal_state"),
                "ocr_details": ev.get("ocr_details"),
                "has_original": bool(ev.get("original_frame_path")),
                "has_annotated": bool(ev.get("evidence_path")),
                "has_vehicle_crop": bool(ev.get("vehicle_crop_path")),
                "has_plate_crop": bool(ev.get("plate_crop_path")),
                "plate_crop_path": ev.get("plate_crop_path"),
            }
            for ev in events
        ],
        "sqlite_rows": db_rows,
    }
    out_json = OUT_DIR / "e2e_clip_12h01921_result.json"
    out_json.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
