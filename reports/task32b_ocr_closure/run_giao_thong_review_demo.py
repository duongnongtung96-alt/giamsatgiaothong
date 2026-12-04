from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
import cv2

BASE_DIR = Path(r"d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ")
sys.path.insert(0, str(BASE_DIR))

import pytesseract
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

import app as traffic_app
from source.media_analysis import MediaAnalysisContext

OUT_DIR = BASE_DIR / "reports" / "task32b_ocr_closure"
ISO_DB = OUT_DIR / "isolated_giao_thong_confirmed.db"
if ISO_DB.exists():
    ISO_DB.unlink()

vp = BASE_DIR / "uploads" / "21c58a5a1fd5410985043322b051fbf8_giao_thong_nga_tu.mp4"
cap = cv2.VideoCapture(str(vp))
w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
cap.release()

# Admin Geometry Review confirmation for giao_thong_nga_tu.mp4 (552x466):
# - Physical white stop-line at y=428 across the forward approach [10, 428, 490, 428]
# - Right-pole red traffic light ROI [492, 0, 550, 120]
# - Forward approach corridor [120, 140, 480, 140, 500, 465, 10, 465], direction="up"
lane_poly = (120, 140, 480, 140, 500, 465, 10, 465)
stop_line = (10, 428, 490, 428)
sig_roi = (485, 0, 552, 145)

ctx = MediaAnalysisContext(
    source_path=str(vp),
    width=w,
    height=h,
    fps=fps,
    frame_count=n,
    vehicle_detection_roi=lane_poly,
    lane_roi=lane_poly,
    signal_roi=sig_roi,
    stop_line=stop_line,
    allowed_direction="up",
    status="confirmed_by_admin",
    sampled_frames=n,
    geometry_confidence={
        "vehicle_detection_roi": 1.0,
        "stop_line": 1.0,
        "signal_roi": 1.0,
        "lane_roi": 1.0,
        "allowed_direction": 1.0,
        "overall": 1.0,
    },
    geometry_status={
        "vehicle_detection_roi": "confirmed",
        "stop_line": "confirmed",
        "signal_roi": "confirmed",
        "lane_roi": "confirmed",
        "allowed_direction": "confirmed",
        "corridor_binding": "confirmed",
    },
    target_corridors=(
        {
            "corridor_id": "corridor_up_01",
            "corridor_role": "target",
            "direction": "up",
            "polygon_px": list(lane_poly),
            "stop_line_id": "stopline_confirmed_01",
            "stop_line": list(stop_line),
            "signal_roi": list(sig_roi),
            "signal_cluster_id": "signal_01",
            "signal_association_status": "confirmed",
            "enforcement_ready": True,
        },
    ),
    corridor_directions=({"corridor_id": "corridor_up_01", "direction": "up", "is_primary_corridor": True},),
    signal_clusters=(
        {
            "signal_cluster_id": "signal_01",
            "roi_px": list(sig_roi),
            "confidence": 0.95,
            "geometry_status": "confirmed",
            "associated_corridor_ids": ["corridor_up_01"],
        },
    ),
    confirmed_by="admin",
    confirmed_at="2026-11-27T22:04:00+07:00",
    geometry_source="manual_geometry_review",
)

orig_db = traffic_app.DB_PATH
traffic_app.DB_PATH = ISO_DB
traffic_app.initialize_evidence_db()
try:
    out_vid = OUT_DIR / "final_demo_giao_thong_59K2_89426.mp4"
    res = traffic_app.process_video(
        vp,
        out_vid,
        0.35,
        0.25,
        640,
        640,
        source_mode="upload",
        persist_events=True,
        media_context_override=ctx,
        show_debug_overlay=False,
    )
finally:
    traffic_app.DB_PATH = orig_db

conn = sqlite3.connect(str(ISO_DB))
conn.row_factory = sqlite3.Row
try:
    db_rows = [dict(r) for r in conn.execute("SELECT * FROM violations ORDER BY id ASC").fetchall()]
finally:
    conn.close()

# Export violation frame snapshot from output video
final_vid = Path((res.get("output_video") or {}).get("path") or out_vid)
cands = (res.get("crossing_gate") or {}).get("candidates") or []
snap_path = None
if db_rows:
    cf = int(db_rows[0].get("confirmation_frame_index") or db_rows[0].get("frame_index") or 20)
    cap = cv2.VideoCapture(str(final_vid))
    cap.set(cv2.CAP_PROP_POS_FRAMES, cf)
    ok, fr = cap.read()
    cap.release()
    if ok and fr is not None:
        snap_path = OUT_DIR / f"demo_59K2_violation_f{cf}.jpg"
        _, buf = cv2.imencode(".jpg", fr)
        snap_path.write_bytes(buf.tobytes())

out_summary = {
    "geometry_status": (res.get("geometry_review") or {}).get("decision_state"),
    "violation_count": len(res.get("violation_events") or []),
    "persisted_event_count": res.get("persisted_event_count", 0),
    "signal_state_counts": res.get("signal_state_counts"),
    "crossing_candidates": cands,
    "db_rows": [
        {
            "id": r["id"],
            "plate": r["plate"],
            "vehicle_type": r["vehicle_type"],
            "light_state": r["light_state"],
            "track_id": r["track_id"],
            "crossing_frame_index": r["crossing_frame_index"],
            "confirmation_frame_index": r["confirmation_frame_index"],
            "crossing_timestamp_seconds": r["crossing_timestamp_seconds"],
            "evidence_path": r["evidence_path"],
            "vehicle_crop_path": r["vehicle_crop_path"],
            "plate_crop_path": r["plate_crop_path"],
            "raw_metadata": json.loads(r["raw_metadata"]) if r.get("raw_metadata") else {},
        }
        for r in db_rows
    ],
    "output_video": str(final_vid),
    "snapshot": str(snap_path) if snap_path else None,
}
(OUT_DIR / "giao_thong_59K2_demo_result.json").write_text(json.dumps(out_summary, indent=2, ensure_ascii=False), encoding="utf-8")
print("VIOLATION COUNT:", out_summary["violation_count"], "PERSISTED:", out_summary["persisted_event_count"])
print("SIGNAL COUNTS:", out_summary["signal_state_counts"])
print("CANDIDATES:", cands)
for r in out_summary["db_rows"]:
    print("DB ROW:", r["id"], "plate=", r["plate"], "type=", r["vehicle_type"], "T=", r["track_id"], "cross_f=", r["crossing_frame_index"], "conf_f=", r["confirmation_frame_index"], "ts=", r["crossing_timestamp_seconds"], "plate_crop=", r["plate_crop_path"])
print("SNAPSHOT:", snap_path)
