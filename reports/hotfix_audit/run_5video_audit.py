"""Read-only 5-video full pipeline diagnostic audit (YOLO-A/B/C/D).
Writes ONLY to reports/hotfix_audit/ — never touches production DB or checkpoints.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2
import numpy as np

import app as app_module
from source.media_analysis import estimate_upload_context
from source.signal_aspects import is_luminous_traffic_light

VIDEOS = [
    ("388", ROOT / "datasets/test_videos/1795532625388_213613169602811173_4786259612591525823.mp4"),
    ("398", ROOT / "datasets/test_videos/1795532625398_213613169602811173_4786259612591525823.mp4"),
    ("410", ROOT / "datasets/test_videos/1795532625410_213613169602811173_4786259612591525823.mp4"),
    ("428", ROOT / "datasets/test_videos/1795532625428_213613169602811173_4786259612591525823 - Copy.mp4"),
    ("12H", ROOT / "uploads/07052c66e13a4d6bb1a16734dab650a4_Clip-12H-019.21-Vuot.mp4"),
]

OUT_ROOT = ROOT / "reports/hotfix_audit"
RUN_TAG = sys.argv[1] if len(sys.argv) > 1 else "before"
DEBUG_ROOT = OUT_ROOT / f"debug_{RUN_TAG}"
DEBUG_ROOT.mkdir(parents=True, exist_ok=True)


def inspect_yolod_and_yolob_frames(tag: str, video_path: Path, loaded, ctx) -> dict:
    vdir = DEBUG_ROOT / tag
    vdir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    sample_indices = sorted({0, max(0, total // 4), max(0, total // 2), max(0, (3 * total) // 4)})
    frames = {}
    for idx in sample_indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, fr = cap.read()
        if ok and fr is not None:
            frames[idx] = fr
    cap.release()

    # 1. Inspect YOLO-D raw across sampled frames
    yolod_summary = []
    best_d_frame_idx = sample_indices[0]
    best_d_res = None
    best_d_score = -1.0
    for idx, fr in frames.items():
        rd = loaded.stop_line_detector.predict(
            source=fr, imgsz=640, conf=0.15, verbose=False, device=loaded.device
        )[0]
        n_boxes = len(rd.boxes) if rd.boxes is not None else 0
        n_masks = len(rd.masks.data) if (rd.masks is not None and rd.masks.data is not None) else 0
        confs = [round(float(c), 3) for c in rd.boxes.conf.tolist()] if n_boxes else []
        yolod_summary.append({"frame": idx, "boxes": n_boxes, "masks": n_masks, "confs": confs})
        top_c = max(confs) if confs else -1.0
        if top_c > best_d_score:
            best_d_score = top_c
            best_d_frame_idx = idx
            best_d_res = rd

    fr_d = frames[best_d_frame_idx]
    cv2.imwrite(str(vdir / "frame_raw.jpg"), fr_d)
    h, w = fr_d.shape[:2]

    # Save raw mask, threshold mask, polygon, and final overlay
    mask_raw_vis = np.zeros((h, w), dtype=np.uint8)
    mask_thr_vis = np.zeros((h, w), dtype=np.uint8)
    poly_vis = fr_d.copy()
    if best_d_res is not None and best_d_res.masks is not None and best_d_res.masks.data is not None and len(best_d_res.masks.data):
        for mi in range(len(best_d_res.masks.data)):
            m_raw = best_d_res.masks.data[mi].cpu().numpy()
            m_resized = cv2.resize(m_raw, (w, h), interpolation=cv2.INTER_LINEAR)
            mask_raw_vis = np.maximum(mask_raw_vis, np.clip(m_resized * 255.0, 0, 255).astype(np.uint8))
            mask_thr_vis = np.maximum(mask_thr_vis, ((m_resized >= 0.5).astype(np.uint8) * 255))
        if best_d_res.masks.xy:
            for pts in best_d_res.masks.xy:
                if len(pts) >= 3:
                    ipts = np.round(pts).astype(np.int32)
                    cv2.polylines(poly_vis, [ipts], True, (0, 255, 255), 2)
    cv2.imwrite(str(vdir / "yolod_mask_raw.jpg"), mask_raw_vis)
    cv2.imwrite(str(vdir / "yolod_mask_thresh.jpg"), mask_thr_vis)
    cv2.imwrite(str(vdir / "yolod_polygon.jpg"), poly_vis)

    # Final geometry overlay from AutoGeometry context
    overlay = fr_d.copy()
    if ctx.stop_line:
        x1, y1, x2, y2 = [int(round(v)) for v in ctx.stop_line]
        cv2.line(overlay, (x1, y1), (x2, y2), (0, 255, 0), 4)
        cv2.putText(overlay, f"STOP_LINE ({ctx.geometry_status.get('stop_line')})", (x1, max(24, y1 - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    else:
        cv2.putText(overlay, "NO STOP_LINE IN CONTEXT", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)
    if ctx.signal_roi:
        sx1, sy1, sx2, sy2 = [int(round(v)) for v in ctx.signal_roi]
        cv2.rectangle(overlay, (sx1, sy1), (sx2, sy2), (255, 255, 0), 2)
    cv2.imwrite(str(vdir / "final_geometry_overlay.jpg"), overlay)

    # 2. Inspect YOLO-B raw detections on middle frame
    mid_idx = sample_indices[len(sample_indices) // 2]
    fr_b = frames[mid_idx]
    rb = loaded.signal_detector.predict(
        source=fr_b, imgsz=640, conf=0.25, verbose=False, device=loaded.device
    )[0]
    yolob_vis = fr_b.copy()
    yolob_dets = []
    if rb.boxes is not None and len(rb.boxes):
        for bi in range(len(rb.boxes)):
            x1, y1, x2, y2 = [float(v) for v in rb.boxes.xyxy[bi].tolist()]
            conf = float(rb.boxes.conf[bi])
            cls_id = int(rb.boxes.cls[bi])
            cls_name = str(rb.names[cls_id])
            lum = bool(is_luminous_traffic_light(fr_b, (x1, y1, x2, y2), f"{cls_name}_light"))
            yolob_dets.append({
                "cls_id": cls_id,
                "cls_name": cls_name,
                "conf": round(conf, 3),
                "bbox": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
                "w": round(x2 - x1, 1),
                "h": round(y2 - y1, 1),
                "luminous": lum,
            })
            color = (0, 255, 0) if lum else (0, 0, 255)
            cv2.rectangle(yolob_vis, (int(x1), int(y1)), (int(x2), int(y2)), color, 2)
            lbl = f"{cls_name} {conf:.2f} lum={int(lum)}"
            cv2.putText(yolob_vis, lbl, (int(x1), max(16, int(y1) - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.48, color, 1)
    cv2.imwrite(str(vdir / "yolob_raw_debug.jpg"), yolob_vis)
    return {
        "yolod_sampled": yolod_summary,
        "yolob_mid_frame": mid_idx,
        "yolob_raw_dets": yolob_dets,
    }


def main() -> None:
    loaded = app_module.load_models()
    results = {}
    for tag, vpath in VIDEOS:
        print(f"\n================ VIDEO {tag}: {vpath.name} ================", flush=True)
        t0 = time.time()
        ctx = estimate_upload_context(
            vpath,
            loaded.vehicle_detector,
            conf=0.35,
            imgsz=640,
            signal_detector=loaded.signal_detector,
            stop_line_detector=loaded.stop_line_detector,
        )
        diag = inspect_yolod_and_yolob_frames(tag, vpath, loaded, ctx)
        out_vid = OUT_ROOT / "outputs" / f"{tag}_audit_out.mp4"
        out_vid.parent.mkdir(parents=True, exist_ok=True)
        res = app_module.process_video(
            vpath,
            out_vid,
            0.35,
            0.25,
            640,
            640,
            session_id=f"hotfix-audit-{tag}",
            persist_events=False,
            source_mode="upload",
            media_context_override=ctx,
        )
        dt = time.time() - t0
        evs = res.get("violation_events") or []
        entry = {
            "video": vpath.as_posix(),
            "elapsed_s": round(dt, 1),
            "decision_state": ctx.decision_state,
            "is_violation_ready": bool(ctx.is_violation_ready),
            "stop_line": list(ctx.stop_line) if ctx.stop_line else None,
            "signal_roi": list(ctx.signal_roi) if ctx.signal_roi else None,
            "allowed_direction": ctx.allowed_direction,
            "geometry_status": dict(ctx.geometry_status or {}),
            "geometry_confidence": {k: round(float(v), 3) for k, v in (ctx.geometry_confidence or {}).items()},
            "blocking_reasons": list(getattr(ctx, "blocking_reasons", []) or []),
            "yolod_sampled": diag["yolod_sampled"],
            "yolob_raw_count": len(diag["yolob_raw_dets"]),
            "yolob_raw_dets": diag["yolob_raw_dets"],
            "violation_count": len(evs),
            "events": [
                {
                    "plate": e.get("plate"),
                    "raw_ocr": e.get("raw_ocr"),
                    "ocr_conf": e.get("ocr_confidence"),
                    "vehicle_type": e.get("vehicle_type"),
                    "signal": e.get("crossing_signal_state"),
                    "frame": e.get("crossing_frame_index"),
                }
                for e in evs
            ],
            "debug_dir": str(DEBUG_ROOT / tag),
        }
        results[tag] = entry
        print(
            f"  [{tag}] state={entry['decision_state']} ready={entry['is_violation_ready']} "
            f"stop_line={entry['stop_line']} signal_roi={entry['signal_roi']} "
            f"dir={entry['allowed_direction']} yolod_masks={[x['masks'] for x in entry['yolod_sampled']]} "
            f"yolob_raw={entry['yolob_raw_count']} violations={entry['violation_count']} ({dt:.1f}s)",
            flush=True,
        )
        if entry["blocking_reasons"]:
            print(f"  [{tag}] blocking_reasons={entry['blocking_reasons']}", flush=True)
        for e in entry["events"]:
            print(f"  [{tag}] EVENT: {e}", flush=True)

    summary_path = OUT_ROOT / f"audit_{RUN_TAG}_fix.json"
    summary_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSAVED AUDIT SUMMARY: {summary_path}", flush=True)


if __name__ == "__main__":
    main()
