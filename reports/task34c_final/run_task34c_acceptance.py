"""Task 34C: Final Production Acceptance & Performance Benchmark across ALL 7 Official Videos.

Fresh Job IDs, fresh isolated SQLite DB, fresh output videos & evidence (zero reuse of prior outputs).
Measures C3 (Confirmed Horizontal ROI + 2x Upscaling + 90 deg CW Rotation) activation, detections,
violation preservation, Download.mp4 negative check, OCR 12H-019.21, E2E FPS, latency, and RAM/CPU.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

try:
    import psutil
except ImportError:
    psutil = None

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as app_mod  # noqa: E402

OUT_DIR = ROOT / "reports" / "task34c_final"
VID_OUT_DIR = OUT_DIR / "outputs"
FRAMES_DIR = OUT_DIR / "frames"
VID_OUT_DIR.mkdir(parents=True, exist_ok=True)
FRAMES_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = OUT_DIR / "task34c_acceptance.db"
if DB_PATH.exists():
    DB_PATH.unlink()


def sha256_short(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16].upper()


def get_rss_mb() -> float:
    if psutil is not None:
        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 1)
    return 0.0


def main() -> None:
    checkpoints = {}
    for m in ("yoloA", "yoloB", "yoloC", "yoloD"):
        p = ROOT / "models" / m / "best.pt"
        checkpoints[m] = {"path": str(p), "size_mb": round(p.stat().st_size / (1024 * 1024), 2), "sha256_16": sha256_short(p)}

    loaded = app_mod.load_models()
    orig_detect_roi = app_mod.detect_signals_on_confirmed_roi
    orig_sig_predict = loaded.signal_detector.predict

    results = {}
    proc = psutil.Process(os.getpid()) if psutil is not None else None

    with patch.object(app_mod, "DB_PATH", DB_PATH), \
         patch.object(app_mod, "OUTPUT_DIR", VID_OUT_DIR):
        app_mod.initialize_evidence_db()

        for vp in sorted((ROOT / "datasets" / "test_videos").glob("*.mp4")):
            job_id = f"task34c-{vp.stem[:10].replace(' ', '_')}-{int(time.time())}"
            cap = cv2.VideoCapture(str(vp))
            n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            cap.release()

            # Per-video instrumentation counters
            counters = {
                "roi_calls": 0,
                "c3_triggered_frames": 0,
                "roi_call_ms_total": 0.0,
                "sig_predict_calls": 0,
                "sig_predict_ms_total": 0.0,
                "raw_upright_boxes": 0,
                "rot90_boxes": 0,
                "final_mapped_boxes": 0,
                "duplicate_mapped_frames": 0,
                "in_roi_call": False,
                "call_idx_in_roi": 0,
            }

            def traced_predict(*args, **kwargs):
                t0 = time.perf_counter()
                out = orig_sig_predict(*args, **kwargs)
                dt = (time.perf_counter() - t0) * 1000.0
                counters["sig_predict_calls"] += 1
                counters["sig_predict_ms_total"] += dt
                n_b = len(getattr(out[0], "boxes", [])) if out else 0
                if counters["in_roi_call"]:
                    counters["call_idx_in_roi"] += 1
                    if counters["call_idx_in_roi"] == 1:
                        counters["raw_upright_boxes"] += n_b
                    else:
                        counters["rot90_boxes"] += n_b
                return out

            def traced_detect_roi(*args, **kwargs):
                counters["roi_calls"] += 1
                counters["in_roi_call"] = True
                counters["call_idx_in_roi"] = 0
                t0 = time.perf_counter()
                try:
                    res_tuple = orig_detect_roi(*args, **kwargs)
                finally:
                    counters["roi_call_ms_total"] += (time.perf_counter() - t0) * 1000.0
                    if counters["call_idx_in_roi"] >= 2:
                        counters["c3_triggered_frames"] += 1
                    counters["in_roi_call"] = False
                mapped = res_tuple[1]
                counters["final_mapped_boxes"] += len(mapped)
                if len(mapped) >= 2:
                    counters["duplicate_mapped_frames"] += 1
                return res_tuple

            if proc is not None:
                proc.cpu_percent(interval=None)
            t_start = time.perf_counter()
            rss_before = get_rss_mb()

            ctx = app_mod.estimate_upload_context(
                vp, loaded.vehicle_detector, conf=0.35, imgsz=640,
                signal_detector=loaded.signal_detector,
                stop_line_detector=loaded.stop_line_detector,
            )
            t_geom = time.perf_counter() - t_start

            out_mp4 = VID_OUT_DIR / f"{job_id}_{vp.stem}_result.mp4"
            t_proc_start = time.perf_counter()
            with patch.object(app_mod, "detect_signals_on_confirmed_roi", side_effect=traced_detect_roi), \
                 patch.object(loaded.signal_detector, "predict", side_effect=traced_predict):
                res = app_mod.process_video(
                    vp, out_mp4, 0.35, 0.25, 640, 640,
                    session_id=job_id,
                    persist_events=bool(ctx.is_violation_ready),
                    camera_id="CAM-01",
                    source_mode="upload",
                    media_context_override=ctx,
                )
            t_proc = time.perf_counter() - t_proc_start
            t_total = time.perf_counter() - t_start
            cpu_pct = round(proc.cpu_percent(interval=None), 1) if proc is not None else 0.0
            rss_after = get_rss_mb()

            sig_roi = list(ctx.signal_roi) if ctx.signal_roi else None
            roi_orient = "none"
            if sig_roi:
                rw, rh = sig_roi[2] - sig_roi[0], sig_roi[3] - sig_roi[1]
                roi_orient = "horizontal" if rw > rh * 1.25 else "vertical"

            evs = res.get("violation_events") or []
            # Save sample rendered frame for visual verification
            if out_mp4.exists():
                c2 = cv2.VideoCapture(str(out_mp4))
                sample_fi = 185 if "Clip-12H" in vp.name else (15 if n_frames > 20 else 0)
                c2.set(cv2.CAP_PROP_POS_FRAMES, sample_fi)
                ok, fr = c2.read()
                if ok:
                    ok2, buf = cv2.imencode(".jpg", fr, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                    if ok2:
                        (FRAMES_DIR / f"{vp.stem[:18].replace(' ', '_')}_f{sample_fi:03d}.jpg").write_bytes(buf.tobytes())
                c2.release()

            ev_dir = VID_OUT_DIR / "evidence" / job_id
            ev_count = len(list(ev_dir.iterdir())) if ev_dir.exists() else 0

            v_summary = {
                "job_id": job_id,
                "frames": n_frames,
                "src_fps": round(src_fps, 2),
                "decision_state": ctx.decision_state,
                "is_violation_ready": ctx.is_violation_ready,
                "signal_roi": sig_roi,
                "signal_roi_orientation": roi_orient,
                "stop_line": list(ctx.stop_line) if ctx.stop_line else None,
                "c3_roi_calls": counters["roi_calls"],
                "c3_triggered_frames": counters["c3_triggered_frames"],
                "raw_upright_boxes": counters["raw_upright_boxes"],
                "rot90_boxes": counters["rot90_boxes"],
                "final_mapped_boxes": counters["final_mapped_boxes"],
                "signal_state_counts": res.get("signal_state_counts"),
                "violation_count": len(evs),
                "violations": [
                    {
                        "track_id": e.get("track_id"),
                        "vehicle_type": e.get("vehicle_type"),
                        "crossing_frame": e.get("crossing_frame_index"),
                        "crossing_signal": e.get("crossing_signal_state"),
                        "plate": e.get("plate"),
                        "raw_ocr": e.get("raw_ocr"),
                        "ocr_confidence": e.get("ocr_confidence"),
                    }
                    for e in evs
                ],
                "evidence_file_count": ev_count,
                "timing": {
                    "autogeometry_s": round(t_geom, 2),
                    "process_video_s": round(t_proc, 2),
                    "total_pipeline_s": round(t_total, 2),
                    "e2e_fps_process_only": round(n_frames / max(0.01, t_proc), 2),
                    "e2e_fps_total": round(n_frames / max(0.01, t_total), 2),
                    "yolob_avg_ms_per_frame": round(counters["sig_predict_ms_total"] / max(1, n_frames), 2),
                    "roi_fn_avg_ms_per_frame": round(counters["roi_call_ms_total"] / max(1, counters["roi_calls"]), 2) if counters["roi_calls"] else 0.0,
                    "rss_before_mb": rss_before,
                    "rss_after_mb": rss_after,
                    "cpu_pct": cpu_pct,
                },
            }
            results[vp.name] = v_summary
            print(
                f"{vp.name[:28]:28s} | {ctx.decision_state:18s} | roi={roi_orient:10s} C3={counters['c3_triggered_frames']:3d} "
                f"| viol={len(evs)} plates={[e.get('plate') for e in evs]} | ev={ev_count} "
                f"| FPS={v_summary['timing']['e2e_fps_process_only']:4.2f} yolob={v_summary['timing']['yolob_avg_ms_per_frame']:5.1f}ms | RAM={rss_after}MB",
                flush=True,
            )

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    db_rows = [dict(r) for r in conn.execute("SELECT id, session_id, plate, vehicle_type, crossing_frame_index, light_state, status FROM violations").fetchall()]
    conn.close()

    payload = {"checkpoints": checkpoints, "videos": results, "db_rows": db_rows}
    (OUT_DIR / "task34c_acceptance_summary.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"DONE TASK 34C 7-VIDEO ACCEPTANCE. DB rows saved: {len(db_rows)}", flush=True)


if __name__ == "__main__":
    main()
