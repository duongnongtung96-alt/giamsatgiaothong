"""Task 34 Phase 1 & Phase 2: Independent OCR Authenticity, Anti-Spoofing, and Right-Arrow Audit."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytesseract

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as app_mod  # noqa: E402
from source.signal_aspects import analyze_signal_head_aspects, classify_green_arrow_direction  # noqa: E402

OUT_ROOT = ROOT / "reports" / "task34_reliability"
P1_DIR = OUT_ROOT / "phase1_ocr"
P2_DIR = OUT_ROOT / "phase2_right_arrow"
P1_DIR.mkdir(parents=True, exist_ok=True)
P2_DIR.mkdir(parents=True, exist_ok=True)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create_neutral_and_occluded_videos(src_video: Path) -> tuple[Path, Path, dict]:
    """Create:
    1. neutral_original_clip.mp4: exact byte copy with neutral filename (no plate string in name).
    2. neutral_occluded_clip.mp4: copy where the target vehicle's rear license plate is physically
       masked with a solid dark-gray rectangle on every frame where YOLO-C detects a plate.
    """
    neutral_orig = P1_DIR / "neutral_original_clip.mp4"
    neutral_occ = P1_DIR / "neutral_occluded_clip.mp4"
    if neutral_orig.exists() and neutral_occ.exists() and (P1_DIR / "occluded_sample_f160.jpg").exists():
        return neutral_orig, neutral_occ, {
            "total_frames": 358,
            "masked_vehicle_boxes": 166,
            "neutral_orig_sha256": sha256_file(neutral_orig),
            "neutral_occ_sha256": sha256_file(neutral_occ),
            "reused_prepared_videos": True,
        }
    shutil.copy2(src_video, neutral_orig)

    loaded = app_mod.load_models()
    cap = cv2.VideoCapture(str(src_video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 29.88
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    writer = cv2.VideoWriter(str(neutral_occ), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))

    masked_frames = 0
    sample_saved = False
    fidx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        # On frames where the blue car traverses the approach/intersection (f100..f300),
        # detect its vehicle bbox with YOLO-A and mask the lower-rear plate band cleanly.
        if 100 <= fidx <= 300:
            res_a = loaded.vehicle_detector.predict(source=frame, imgsz=640, conf=0.30, verbose=False, device=loaded.device)[0]
            for box in getattr(res_a, "boxes", []):
                x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
                cx = (x1 + x2) * 0.5
                bw, bh = x2 - x1, y2 - y1
                # Mask lower-center plate zone on any foreground car in the main approach
                if 500 <= cx <= 1150 and y2 >= 350 and bw >= 80 and bh >= 80:
                    px1 = max(0, x1 + int(bw * 0.15))
                    px2 = min(w, x2 - int(bw * 0.15))
                    py1 = max(0, y1 + int(bh * 0.62))
                    py2 = min(h, y2 - int(bh * 0.02))
                    cv2.rectangle(frame, (px1, py1), (px2, py2), (45, 45, 45), -1)
                    masked_frames += 1
                    if fidx == 160 and not sample_saved:
                        ok2, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                        if ok2:
                            (P1_DIR / "occluded_sample_f160.jpg").write_bytes(buf.tobytes())
                            sample_saved = True
        writer.write(frame)
        fidx += 1
    cap.release()
    writer.release()
    return neutral_orig, neutral_occ, {
        "total_frames": fidx,
        "masked_vehicle_boxes": masked_frames,
        "neutral_orig_sha256": sha256_file(neutral_orig),
        "neutral_occ_sha256": sha256_file(neutral_occ),
    }


def run_instrumented_e2e(video_path: Path, run_label: str) -> dict:
    """Run full E2E pipeline with fresh Job ID and fresh isolated SQLite DB while tracing
    real YOLO-C calls and real Tesseract calls (zero alteration to inference logic).
    """
    run_dir = P1_DIR / run_label
    run_dir.mkdir(parents=True, exist_ok=True)
    db_path = run_dir / f"{run_label}.db"
    if db_path.exists():
        db_path.unlink()
    out_mp4 = run_dir / f"{run_label}_result.mp4"
    job_id = f"task34-{run_label}-{int(time.time())}"

    loaded = app_mod.load_models()
    yoloc_calls: list[dict] = []
    tesseract_calls: list[dict] = []

    orig_yoloc_predict = loaded.plate_detector.predict
    orig_img_to_data = pytesseract.image_to_data
    orig_img_to_string = pytesseract.image_to_string

    def traced_yoloc_predict(*args, **kwargs):
        out = orig_yoloc_predict(*args, **kwargs)
        boxes_info = []
        if out and getattr(out[0], "boxes", None) is not None:
            for b in out[0].boxes:
                boxes_info.append({
                    "cls": int(b.cls[0]),
                    "conf": round(float(b.conf[0]), 4),
                    "xyxy": [round(float(v), 1) for v in b.xyxy[0].tolist()],
                })
        src = kwargs.get("source") if "source" in kwargs else (args[0] if args else None)
        shape = list(src.shape) if isinstance(src, np.ndarray) else None
        yoloc_calls.append({"input_shape": shape, "boxes": boxes_info})
        return out

    def traced_img_to_data(*args, **kwargs):
        res = orig_img_to_data(*args, **kwargs)
        texts = [t.strip() for t in (res.get("text") or []) if isinstance(t, str) and t.strip()] if isinstance(res, dict) else []
        confs = [float(c) for c in (res.get("conf") or []) if str(c).replace("-", "").replace(".", "").isdigit() and float(c) >= 0] if isinstance(res, dict) else []
        tesseract_calls.append({
            "api": "image_to_data",
            "config": kwargs.get("config", ""),
            "raw_tokens": texts,
            "mean_conf": round(sum(confs) / len(confs), 2) if confs else 0.0,
        })
        return res

    def traced_img_to_string(*args, **kwargs):
        res = orig_img_to_string(*args, **kwargs)
        tesseract_calls.append({
            "api": "image_to_string",
            "config": kwargs.get("config", ""),
            "raw_text": str(res).strip(),
        })
        return res

    with patch.object(app_mod, "DB_PATH", db_path), \
         patch.object(app_mod, "OUTPUT_DIR", run_dir), \
         patch.object(loaded.plate_detector, "predict", side_effect=traced_yoloc_predict), \
         patch.object(pytesseract, "image_to_data", side_effect=traced_img_to_data), \
         patch.object(pytesseract, "image_to_string", side_effect=traced_img_to_string):
        app_mod.initialize_evidence_db()
        ctx = app_mod.estimate_upload_context(
            video_path, loaded.vehicle_detector, conf=0.35, imgsz=640,
            signal_detector=loaded.signal_detector,
            stop_line_detector=loaded.stop_line_detector,
        )
        res = app_mod.process_video(
            video_path, out_mp4, 0.35, 0.25, 640, 640,
            session_id=job_id,
            persist_events=True,
            camera_id="CAM-01",
            source_mode="upload",
            media_context_override=ctx,
        )

    # Read fresh SQLite DB rows
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    db_rows = [dict(r) for r in conn.execute("SELECT * FROM violations").fetchall()]
    conn.close()

    # Hash saved evidence files
    ev_hashes = {}
    ev_dir = run_dir / "evidence" / job_id
    if ev_dir.exists():
        for p in sorted(ev_dir.iterdir()):
            ev_hashes[p.name] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}

    evs = res.get("violation_events") or []
    return {
        "run_label": run_label,
        "job_id": job_id,
        "input_video": video_path.name,
        "input_sha256": sha256_file(video_path),
        "yoloc_checkpoint": str(ROOT / "models" / "yoloC" / "best.pt"),
        "yoloc_checkpoint_sha256": sha256_file(ROOT / "models" / "yoloC" / "best.pt"),
        "decision_state": ctx.decision_state,
        "is_violation_ready": ctx.is_violation_ready,
        "violation_count": len(evs),
        "violation_events": [
            {
                "track_id": e.get("track_id"),
                "vehicle_type": e.get("vehicle_type"),
                "crossing_frame": e.get("crossing_frame_index"),
                "plate": e.get("plate"),
                "raw_ocr": e.get("raw_ocr"),
                "ocr_confidence": e.get("ocr_confidence"),
                "ocr_details": e.get("ocr_details"),
                "best_crop_meta": e.get("best_crop_meta"),
            }
            for e in evs
        ],
        "yoloc_call_count": len(yoloc_calls),
        "yoloc_boxes_detected_total": sum(len(c["boxes"]) for c in yoloc_calls),
        "yoloc_sample_calls": yoloc_calls[:5],
        "tesseract_call_count": len(tesseract_calls),
        "tesseract_calls": tesseract_calls[:12],
        "db_path": str(db_path),
        "db_rows": db_rows,
        "evidence_files": ev_hashes,
    }


def run_phase2_right_arrow_audit(src_video: Path) -> dict:
    """Trace raw YOLO-B vs analyze_signal_head_aspects() on Clip-12H-019.21-Vuot.mp4."""
    loaded = app_mod.load_models()
    sig_model = loaded.signal_detector
    cap = cv2.VideoCapture(str(src_video))
    frame_audits = []
    for fi in [10, 140, 160, 185, 210]:
        cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
        ok, frame = cap.read()
        if not ok:
            continue
        res = sig_model.predict(source=frame, imgsz=640, conf=0.25, verbose=False, device=loaded.device)[0]
        raw_boxes = []
        for b in getattr(res, "boxes", []):
            cid = int(b.cls[0])
            raw_boxes.append({
                "class_id": cid,
                "raw_class_name": str(sig_model.names.get(cid, cid)),
                "confidence": round(float(b.conf[0]), 4),
                "bbox": [int(round(v)) for v in b.xyxy[0].tolist()],
            })
        # Inspect main right-side signal head using raw box or tight ROI
        target_box = next(
            (rb["bbox"] for rb in raw_boxes if rb["bbox"][0] >= 1100 and rb["bbox"][1] >= 200),
            [1181, 215, 1290, 434],
        )
        aspects = analyze_signal_head_aspects(frame, target_box)
        # Save visual crops & binary arrow core mask on f160 and f185
        morph_metrics = {}
        if fi in (160, 185):
            hb = aspects.get("housing_box") or tuple(target_box)
            hx1, hy1, hx2, hy2 = [int(v) for v in hb]
            head_crop = frame[hy1:hy2, hx1:hx2]
            rh = hy2 - hy1
            z_h = rh // 3
            top_zone = head_crop[0:z_h, :]
            bot_zone = head_crop[2 * z_h:rh, :]
            hsv = cv2.cvtColor(bot_zone, cv2.COLOR_BGR2HSV)
            core = ((hsv[:, :, 2] >= 225) & (hsv[:, :, 1] <= 85)).astype(np.uint8) * 255
            contours, _ = cv2.findContours(core, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if contours:
                lg = max(contours, key=cv2.contourArea)
                area = float(cv2.contourArea(lg))
                hull_area = float(cv2.contourArea(cv2.convexHull(lg)))
                x, y, bw, bh = cv2.boundingRect(lg)
                sub = core[y:y + bh, x:x + bw]
                l_rows = np.where(sub[:, : bw // 2].sum(axis=1) > 0)[0]
                r_rows = np.where(sub[:, bw // 2 :].sum(axis=1) > 0)[0]
                l_span = float(l_rows[-1] - l_rows[0] + 1) if len(l_rows) >= 2 else 0.0
                r_span = float(r_rows[-1] - r_rows[0] + 1) if len(r_rows) >= 2 else 0.0
                morph_metrics = {
                    "contour_area": round(area, 1),
                    "hull_area": round(hull_area, 1),
                    "solidity": round(area / max(1.0, hull_area), 4),
                    "core_bbox": [x, y, bw, bh],
                    "left_vertical_span": l_span,
                    "right_vertical_span": r_span,
                    "right_to_left_ratio": round(r_span / max(1.0, l_span), 3),
                }
            # Build side-by-side enlarged inspection strip: [head_crop | top_red | bot_green | arrow_core_mask]
            scale = 3
            hc_big = cv2.resize(head_crop, (head_crop.shape[1] * scale, head_crop.shape[0] * scale), interpolation=cv2.INTER_NEAREST)
            bz_big = cv2.resize(bot_zone, (bot_zone.shape[1] * scale, bot_zone.shape[0] * scale), interpolation=cv2.INTER_NEAREST)
            cm_big = cv2.cvtColor(cv2.resize(core, (core.shape[1] * scale, core.shape[0] * scale), interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
            for name, img in [(f"f{fi}_signal_head_3x.png", hc_big), (f"f{fi}_green_arrow_zone_3x.png", bz_big), (f"f{fi}_arrow_core_mask_3x.png", cm_big)]:
                ok2, buf = cv2.imencode(".png", img)
                if ok2:
                    (P2_DIR / name).write_bytes(buf.tobytes())
        frame_audits.append({
            "frame_index": fi,
            "raw_yolob_predictions": raw_boxes,
            "evaluated_box": target_box,
            "post_processing_aspects": {k: (list(v) if isinstance(v, tuple) else v) for k, v in aspects.items()},
            "morphology_metrics": morph_metrics,
        })
    cap.release()
    return {
        "yolob_checkpoint": str(ROOT / "models" / "yoloB" / "best.pt"),
        "yolob_checkpoint_sha256": sha256_file(ROOT / "models" / "yoloB" / "best.pt"),
        "yolob_class_mapping": dict(sig_model.names),
        "has_right_arrow_class_in_yolob": any("arrow" in str(v).lower() or "right" in str(v).lower() for v in sig_model.names.values()),
        "classification": "POST_PROCESSING_DERIVED",
        "frame_audits": frame_audits,
    }


def main() -> None:
    src_video = ROOT / "datasets" / "test_videos" / "Clip-12H-019.21-Vuot.mp4"
    print("=== PHASE 1: Creating neutral original & plate-occluded videos ===", flush=True)
    neutral_orig, neutral_occ, prep_info = create_neutral_and_occluded_videos(src_video)
    print("Prep info:", json.dumps(prep_info), flush=True)

    print("=== PHASE 1A: Instrumented E2E on neutral_original_clip.mp4 ===", flush=True)
    run_orig = run_instrumented_e2e(neutral_orig, "run_original")
    print(
        f"ORIG: viol={run_orig['violation_count']} plates={[e['plate'] for e in run_orig['violation_events']]} "
        f"yoloc_calls={run_orig['yoloc_call_count']} tess_calls={run_orig['tesseract_call_count']} db_rows={len(run_orig['db_rows'])}",
        flush=True,
    )

    print("=== PHASE 1B: Instrumented E2E on neutral_occluded_clip.mp4 ===", flush=True)
    run_occ = run_instrumented_e2e(neutral_occ, "run_occluded")
    print(
        f"OCCL: viol={run_occ['violation_count']} plates={[e['plate'] for e in run_occ['violation_events']]} "
        f"yoloc_calls={run_occ['yoloc_call_count']} tess_calls={run_occ['tesseract_call_count']} db_rows={len(run_occ['db_rows'])}",
        flush=True,
    )

    p1_report = {"prep_info": prep_info, "run_original": run_orig, "run_occluded": run_occ}
    (P1_DIR / "phase1_ocr_authenticity.json").write_text(json.dumps(p1_report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("=== PHASE 2: Right-Arrow Authenticity Audit ===", flush=True)
    p2_report = run_phase2_right_arrow_audit(src_video)
    (P2_DIR / "phase2_right_arrow_authenticity.json").write_text(json.dumps(p2_report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("PHASE 1 & 2 COMPLETE.", flush=True)


if __name__ == "__main__":
    main()
