from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path
import cv2

BASE_DIR = Path(r"d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ")
sys.path.insert(0, str(BASE_DIR))

import pytesseract
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

import app as traffic_app

OUT_DIR = BASE_DIR / "reports" / "task32c_integrated_acceptance"
VID_DIR = OUT_DIR / "official_outputs"
VID_DIR.mkdir(parents=True, exist_ok=True)
ISO_DB = OUT_DIR / "isolated_official_6videos.db"


def main() -> None:
    if ISO_DB.exists():
        ISO_DB.unlink()
    orig_db = traffic_app.DB_PATH
    traffic_app.DB_PATH = ISO_DB
    traffic_app.initialize_evidence_db()

    # Read official dataset filenames directly from datasets/test_videos/
    official_dir = BASE_DIR / "datasets" / "test_videos"
    official_files = sorted(official_dir.glob("*.mp4"))
    print(f"Found {len(official_files)} official videos in {official_dir}:")

    rows = []
    try:
        for vp in official_files:
            out_v = VID_DIR / f"official_{vp.stem}.mp4"
            t0 = time.perf_counter()
            res = traffic_app.process_video(
                vp,
                out_v,
                0.35,
                0.25,
                640,
                640,
                source_mode="upload",
                persist_events=True,
                show_debug_overlay=False,
            )
            elapsed = round(time.perf_counter() - t0, 2)
            final_vid = Path((res.get("output_video") or {}).get("path") or out_v)
            cap = cv2.VideoCapture(str(final_vid))
            out_ok = cap.isOpened() and int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) > 0
            cap.release()

            timings = res.get("timings") or {}
            cands = (res.get("crossing_gate") or {}).get("candidates") or []
            vevs = res.get("violation_events") or []
            row = {
                "filename": vp.name,
                "geometry_status": (res.get("geometry_review") or {}).get("decision_state"),
                "enforcement_active": (res.get("geometry_review") or {}).get("enforcement_active"),
                "stop_line_configured": res.get("stop_line_configured"),
                "raw_vehicle_detections": (res.get("detection_filter") or {}).get("raw_vehicle_detections_total"),
                "filtered_before_bytetrack": (res.get("detection_filter") or {}).get("rejected_counts"),
                "unique_track_ids": (res.get("tracking_counts") or {}).get("unique_track_ids"),
                "signal_state_counts": res.get("signal_state_counts"),
                "crossing_candidates": cands,
                "violation_count": len(vevs),
                "persisted_event_count": res.get("persisted_event_count", 0),
                "yolo_c_event_calls": timings.get("plate_event_calls", 0),
                "yolo_c_analysis_calls": timings.get("plate_analysis_calls", 0),
                "yolo_c_crop_detector_calls": timings.get("plate_crop_detector_calls", 0),
                "ocr_calls": timings.get("ocr_calls", 0),
                "processing_fps": res.get("processing_fps"),
                "elapsed_sec": elapsed,
                "output_video_readable": out_ok,
                "output_video": str(final_vid),
            }
            rows.append(row)
            print(
                f"  {vp.name}: geom={row['geometry_status']} viol={row['violation_count']} "
                f"yoloC_event={row['yolo_c_event_calls']} yoloC_analysis={row['yolo_c_analysis_calls']} "
                f"ocr_calls={row['ocr_calls']} fps={row['processing_fps']} out_ok={out_ok}"
            )
    finally:
        traffic_app.DB_PATH = orig_db

    conn = sqlite3.connect(str(ISO_DB))
    conn.row_factory = sqlite3.Row
    try:
        db_rows = []
        for r in conn.execute("SELECT * FROM violations ORDER BY id ASC").fetchall():
            d = dict(r)
            rm = json.loads(d["raw_metadata"]) if d.get("raw_metadata") else {}
            db_rows.append({
                "id": d["id"],
                "track_id": d["track_id"],
                "vehicle_type": d["vehicle_type"],
                "plate": d["plate"],
                "light_state": d["light_state"],
                "crossing_frame_index": d["crossing_frame_index"],
                "confirmation_frame_index": d["confirmation_frame_index"],
                "crossing_timestamp_seconds": d["crossing_timestamp_seconds"],
                "evidence_completeness": rm.get("evidence_completeness"),
                "stop_line_coords": rm.get("stop_line_coords"),
            })
        dups = conn.execute("SELECT session_id, track_id, COUNT(*) as c FROM violations GROUP BY session_id, track_id HAVING c > 1").fetchall()
    finally:
        conn.close()

    report = {
        "official_videos": rows,
        "isolated_db_rows": db_rows,
        "isolated_db_duplicates": len(dups),
    }
    out_json = OUT_DIR / "official_6videos_integrated_e2e.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"WROTE {out_json} | DB rows={len(db_rows)} | dups={len(dups)}")


if __name__ == "__main__":
    main()
