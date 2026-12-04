"""Task 05 – Standalone OCR Diagnostic, YOLO-C Evaluation & Preprocessing Benchmark.

Strictly READ-ONLY on production code, YOLO checkpoints, and data/traffic_evidence.db.
Collects real plate crops from existing project videos & uploaded images, runs baseline
production OCR (app.ocr_plate_details), exports visual variants for manual inspection,
evaluates YOLO-C separately, and benchmarks independent preprocessing pipelines using a
single fair Tesseract configuration.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytesseract

ROOT = Path(r"d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ")
sys.path.insert(0, str(ROOT))

import app as runtime
from source.track_ledger import VehicleTrackLedger
from source.vehicle_zones import PreTrackByteTracker

REPORT_DIR = ROOT / "reports" / "task05_ocr_diagnostic"
SAMPLES_DIR = REPORT_DIR / "samples"
SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

PROTECTED_FILES = [
    "app.py",
    "data/traffic_evidence.db",
    "models/yoloA/best.pt",
    "models/yoloB/best.pt",
    "models/yoloC/best.pt",
    "models/yoloD/best.pt",
]

WHITELIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def save_png(path: Path, img: np.ndarray | None) -> bool:
    if img is None or img.size == 0:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        return False
    buf.tofile(str(path))
    return True


def read_image_unicode(path: Path) -> np.ndarray | None:
    if not path.exists():
        return None
    raw = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(raw, cv2.IMREAD_COLOR) if raw.size else None


def measure_image_stats(img: np.ndarray) -> tuple[float, float]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    brightness = float(np.mean(gray))
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    return round(brightness, 2), round(lap_var, 2)


def detect_plate_color_hint(crop: np.ndarray) -> str:
    """Rough HSV hint for diagnostic grouping only (white/yellow/blue/dark)."""
    if crop is None or crop.size == 0 or crop.ndim != 3:
        return "unknown"
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    total = max(1, h.size)
    yellow_ratio = float(np.sum((h >= 15) & (h <= 38) & (s >= 70) & (v >= 70))) / total
    blue_ratio = float(np.sum((h >= 95) & (h <= 135) & (s >= 70) & (v >= 40))) / total
    mean_v = float(np.mean(v))
    if blue_ratio >= 0.22:
        return "blue"
    if yellow_ratio >= 0.22:
        return "yellow"
    if mean_v < 70:
        return "dark_low_light"
    return "white_or_neutral"


def classify_prelim_group(
    plate_w: int,
    plate_h: int,
    deskew_angle: float,
    brightness: float,
    lap_var: float,
) -> str:
    """Preliminary objective grouping (A..F) based strictly on measured image properties."""
    if plate_w < 28 or plate_h < 12 or (plate_w * plate_h) < 400:
        return "F_insufficient_info"
    aspect_hw = plate_h / max(1.0, float(plate_w))
    if brightness < 68.0 or brightness > 225.0:
        return "D_low_light_or_glare"
    if abs(deskew_angle) >= 4.0:
        return "C_tilted_perspective"
    if aspect_hw >= 0.48:
        return "E_two_line"
    if plate_w >= 85 and plate_h >= 24 and lap_var >= 80.0:
        return "A_clear_large"
    return "B_small_readable"


def run_single_tesseract(image: np.ndarray, *, psm: int) -> dict[str, Any]:
    """Run one controlled Tesseract invocation for fair preprocessing comparison."""
    started = time.perf_counter()
    try:
        data = pytesseract.image_to_data(
            image,
            config=f"--psm {psm} --oem 3 -c tessedit_char_whitelist={WHITELIST}",
            output_type=pytesseract.Output.DICT,
            lang="eng",
            timeout=3,
        )
        raw = " ".join(v for v in data.get("text", []) if v and v.strip()).strip()
        cleaned = runtime._normalize_ocr_text(raw)
        confs: list[float] = []
        for txt, val in zip(data.get("text", []), data.get("conf", [])):
            if not str(txt).strip():
                continue
            try:
                num = float(val)
            except (TypeError, ValueError):
                continue
            if num >= 0:
                confs.append(num)
        conf_score = round(sum(confs) / len(confs) / 100.0, 4) if confs else 0.0
        valid = bool(cleaned and runtime._is_valid_plate_format(cleaned))
        trusted = bool(valid and conf_score >= 0.55)
        reason = "ok" if trusted else ("empty_ocr_output" if not cleaned else ("invalid_vn_plate_format" if not valid else "below_confidence_threshold"))
        return {
            "raw_ocr": raw or "UNKNOWN",
            "normalized": cleaned if cleaned else "UNKNOWN",
            "final_plate": cleaned if trusted else "UNKNOWN",
            "ocr_conf": conf_score,
            "format_valid": valid,
            "trusted": trusted,
            "reason": reason,
            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }
    except Exception as exc:
        return {
            "raw_ocr": f"ERR:{type(exc).__name__}",
            "normalized": "UNKNOWN",
            "final_plate": "UNKNOWN",
            "ocr_conf": 0.0,
            "format_valid": False,
            "trusted": False,
            "reason": "ocr_exception",
            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }


def build_preprocessing_variants(
    raw_crop: np.ndarray,
    padded_crop: np.ndarray,
) -> tuple[dict[str, np.ndarray], float]:
    """Generate independent preprocessing variants A..H without mutating originals."""
    ph, pw = padded_crop.shape[:2]
    is_two_line = (ph / max(1.0, float(pw))) >= 0.48
    target_h = 128 if is_two_line else 96

    def resize_to_target(img: np.ndarray) -> np.ndarray:
        ih, iw = img.shape[:2]
        scale = max(1.0, min(6.0, float(target_h) / max(1.0, float(ih))))
        resized = cv2.resize(img, (max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))), interpolation=cv2.INTER_CUBIC)
        return cv2.copyMakeBorder(resized, 12, 12, 12, 12, cv2.BORDER_REPLICATE)

    def to_gray(img: np.ndarray) -> np.ndarray:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img.copy()

    # A. Original raw crop (no padding, no resize)
    var_a = raw_crop.copy()

    # B. Padding + resize
    var_b = resize_to_target(padded_crop)

    # C. Grayscale + CLAHE
    gray_b = to_gray(var_b)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    var_c = clahe.apply(gray_b)

    # D. Bilateral / light denoise on C
    var_d = cv2.bilateralFilter(var_c, d=5, sigmaColor=40, sigmaSpace=40)

    # E. Light sharpen (unsharp mask) on C
    blur_e = cv2.GaussianBlur(var_c, (0, 0), sigmaX=1.2)
    var_e = cv2.addWeighted(var_c, 1.4, blur_e, -0.4, 0)

    # F. Adaptive threshold on C
    blur_f = cv2.GaussianBlur(var_c, (3, 3), 0)
    var_f = cv2.adaptiveThreshold(blur_f, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 9)

    # G. Deskew + resize (gray)
    deskewed, deskew_angle = runtime._deskew_plate_crop(padded_crop)
    var_g = to_gray(resize_to_target(deskewed))

    # H. Combined (deskew + pad/resize + CLAHE + light bilateral + mild sharpen)
    h_clahe = clahe.apply(var_g)
    h_denoise = cv2.bilateralFilter(h_clahe, d=5, sigmaColor=35, sigmaSpace=35)
    h_blur = cv2.GaussianBlur(h_denoise, (0, 0), sigmaX=1.0)
    var_h = cv2.addWeighted(h_denoise, 1.35, h_blur, -0.35, 0)

    return (
        {
            "A_original": var_a,
            "B_pad_resize": var_b,
            "C_gray_clahe": var_c,
            "D_bilateral_denoise": var_d,
            "E_sharpen": var_e,
            "F_adaptive_thresh": var_f,
            "G_deskew_resize": var_g,
            "H_combo_deskew_clahe_denoise_sharpen": var_h,
        },
        deskew_angle,
    )


def run_twoline_split_experiment(img_h: np.ndarray) -> dict[str, Any]:
    """Diagnostic-only 2-line split experiment on variant H (top 52% + bottom 52% with PSM 7)."""
    h, w = img_h.shape[:2]
    mid = h // 2
    top = img_h[: min(h, int(round(h * 0.54))), :]
    bot = img_h[max(0, int(round(h * 0.44))) :, :]
    r_top = run_single_tesseract(top, psm=7)
    r_bot = run_single_tesseract(bot, psm=7)
    raw_top = "" if r_top["raw_ocr"] == "UNKNOWN" else r_top["raw_ocr"]
    raw_bot = "" if r_bot["raw_ocr"] == "UNKNOWN" else r_bot["raw_ocr"]
    combined_raw = f"{raw_top} {raw_bot}".strip()
    cleaned = runtime._normalize_ocr_text(combined_raw)
    confs = [c for c in (r_top["ocr_conf"], r_bot["ocr_conf"]) if c > 0]
    conf_score = round(sum(confs) / len(confs), 4) if confs else 0.0
    valid = bool(cleaned and runtime._is_valid_plate_format(cleaned))
    trusted = bool(valid and conf_score >= 0.55)
    return {
        "raw_ocr": combined_raw or "UNKNOWN",
        "normalized": cleaned if cleaned else "UNKNOWN",
        "final_plate": cleaned if trusted else "UNKNOWN",
        "ocr_conf": conf_score,
        "format_valid": valid,
        "trusted": trusted,
        "reason": "ok" if trusted else ("empty_ocr_output" if not cleaned else ("invalid_vn_plate_format" if not valid else "below_confidence_threshold")),
        "elapsed_ms": round(r_top["elapsed_ms"] + r_bot["elapsed_ms"], 2),
    }


def extract_yolo_c_details(
    source_img: np.ndarray,
    plate_detector: Any,
    device: str,
    conf_thresh: float = 0.22,
) -> dict[str, Any]:
    """Run YOLO-C and return ALL boxes (for detection failure & multi-box analysis)."""
    res = plate_detector.predict(source=source_img, imgsz=640, conf=conf_thresh, verbose=False, device=device)[0]
    ih, iw = source_img.shape[:2]
    boxes_info: list[dict[str, Any]] = []
    for box in getattr(res, "boxes", []):
        conf = float(box.conf[0]) if len(box.conf) else 0.0
        x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
        x1c, y1c = max(0, x1), max(0, y1)
        x2c, y2c = min(iw, x2), min(ih, y2)
        if x2c <= x1c or y2c <= y1c:
            continue
        pad_x = max(2, int((x2c - x1c) * 0.08))
        pad_y = max(2, int((y2c - y1c) * 0.15))
        px1, py1 = max(0, x1c - pad_x), max(0, y1c - pad_y)
        px2, py2 = min(iw, x2c + pad_x), min(ih, y2c + pad_y)
        edge_clipped = (x1c <= 2 or y1c <= 2 or x2c >= iw - 2 or y2c >= ih - 2)
        boxes_info.append({
            "conf": round(conf, 4),
            "bbox": [x1c, y1c, x2c, y2c],
            "raw_w": x2c - x1c,
            "raw_h": y2c - y1c,
            "padded_bbox": [px1, py1, px2, py2],
            "padded_w": px2 - px1,
            "padded_h": py2 - py1,
            "edge_clipped": edge_clipped,
            "raw_crop": source_img[y1c:y2c, x1c:x2c].copy(),
            "padded_crop": source_img[py1:py2, px1:px2].copy(),
        })
    boxes_info.sort(key=lambda b: b["conf"], reverse=True)
    return {"box_count": len(boxes_info), "boxes": boxes_info}


def audit_vn_plate_validator() -> list[dict[str, Any]]:
    """Test current normalize_plate / _is_valid_plate_format against real VN plate patterns."""
    cases = [
        ("white_1line_car_5d", "51G-123.45", True),
        ("white_1line_car_nodash", "30A12345", True),
        ("white_2line_moto_5d", "59X1 234.56", True),
        ("white_2line_moto_5d_compact", "29E212345", True),
        ("white_car_4d_legacy", "29A-1234", True),
        ("white_moto_4d_legacy", "59X1-1234", True),
        ("yellow_commercial_5d", "51F-678.90", True),
        ("blue_gov_5d", "80A-012.34", True),
        ("two_letter_series_LD", "51LD-123.45", True),
        ("two_letter_series_new_moto", "59AA-123.45", True),
        ("electric_moto_MD1", "29MD1-123.45", True),
        ("trailer_RM", "51RM-123.45", True),
        ("military_2letter_4d", "TM-12-34", True),
        ("diplomatic_NG", "80-123-NG-45", True),
        ("confusable_O_instead_of_0", "51A-12O.45", False),
        ("confusable_I_instead_of_1", "51A-I23.45", False),
        ("confusable_Z_instead_of_2", "51A-Z23.45", False),
        ("confusable_S_instead_of_5", "S1A-123.45", False),
        ("confusable_B_instead_of_8", "51A-123.4B", False),
        ("junk_single_digit", "7", False),
        ("junk_random_text", "ABCDEFGH", False),
        ("swapped_2line_order", "12345 59A1", False),
    ]
    out = []
    for name, text, expected_real_vn_valid in cases:
        norm = runtime.normalize_plate(text)
        fmt_ok = runtime._is_valid_plate_format(text)
        out.append({
            "case": name,
            "input": text,
            "expected_real_vn_plate": expected_real_vn_valid,
            "current_normalize_plate": norm,
            "current_is_valid_plate_format": fmt_ok,
            "gap": expected_real_vn_valid != fmt_ok,
        })
    return out


def main() -> None:
    started = time.perf_counter()
    hashes_before = {p: sha256_file(ROOT / p) for p in PROTECTED_FILES}

    tess_path = runtime.configure_tesseract_if_available()
    loaded = runtime.load_models()
    veh_det = loaded.vehicle_detector
    plt_det = loaded.plate_detector
    device = loaded.device
    vehicle_class_ids = [
        idx for idx, name in veh_det.names.items()
        if runtime.VEHICLE_CLASS_ALIASES.get(name, name) in runtime.VEHICLE_CLASSES
    ]

    # Track YOLO-C metrics across all evaluated vehicles
    yolo_c_stats = {
        "total_vehicle_crops_evaluated": 0,
        "vehicle_crops_with_plate": 0,
        "vehicle_crops_no_plate": 0,
        "direct_full_images_evaluated": 0,
        "direct_full_images_with_plate": 0,
        "multi_bbox_cases": 0,
        "edge_clipped_cases": 0,
        "multi_crop_same_vehicle_tracks": 0,
        "all_confidences": [],
        "all_raw_widths": [],
        "all_raw_heights": [],
    }

    collected: list[dict[str, Any]] = []
    sample_counter = 0

    def register_sample(
        *,
        source_type: str,
        source_media: str,
        frame_index: int,
        track_id: int | None,
        journey_id: int | None,
        vehicle_crop: np.ndarray | None,
        box_info: dict[str, Any],
        box_count: int,
        note: str = "",
    ) -> None:
        nonlocal sample_counter
        sample_counter += 1
        sid = f"S{sample_counter:03d}"
        raw_crop = box_info["raw_crop"]
        padded_crop = box_info["padded_crop"]
        vh, vw = (vehicle_crop.shape[:2] if vehicle_crop is not None and vehicle_crop.size else (0, 0))
        rh, rw = raw_crop.shape[:2]
        ph, pw = padded_crop.shape[:2]

        yolo_c_stats["all_confidences"].append(box_info["conf"])
        yolo_c_stats["all_raw_widths"].append(rw)
        yolo_c_stats["all_raw_heights"].append(rh)
        if box_count > 1:
            yolo_c_stats["multi_bbox_cases"] += 1
        if box_info["edge_clipped"]:
            yolo_c_stats["edge_clipped_cases"] += 1

        # Baseline production OCR runs on padded_crop (matching estimate_plate_from_crop)
        baseline = runtime.ocr_plate_details(padded_crop)
        brightness, lap_var = measure_image_stats(padded_crop)
        color_hint = detect_plate_color_hint(padded_crop)
        variants, deskew_angle = build_preprocessing_variants(raw_crop, padded_crop)
        group = classify_prelim_group(rw, rh, deskew_angle, brightness, lap_var)

        # Save visual artifacts for every collected sample
        sdir = SAMPLES_DIR / sid
        if vehicle_crop is not None and vehicle_crop.size:
            save_png(sdir / f"{sid}_vehicle_orig.png", vehicle_crop)
        save_png(sdir / f"{sid}_plate_orig.png", raw_crop)
        save_png(sdir / f"{sid}_plate_padded.png", padded_crop)
        save_png(sdir / f"{sid}_plate_upscaled.png", variants["B_pad_resize"])
        save_png(sdir / f"{sid}_plate_gray.png", cv2.cvtColor(variants["B_pad_resize"], cv2.COLOR_BGR2GRAY) if variants["B_pad_resize"].ndim == 3 else variants["B_pad_resize"])
        save_png(sdir / f"{sid}_plate_clahe.png", variants["C_gray_clahe"])
        save_png(sdir / f"{sid}_plate_adaptive.png", variants["F_adaptive_thresh"])
        if abs(deskew_angle) >= 2.5:
            save_png(sdir / f"{sid}_plate_deskew.png", variants["G_deskew_resize"])

        # Fair single-PSM preprocessing benchmark (same PSM for all A..H on this sample)
        aspect_hw = rh / max(1.0, float(rw))
        fair_psm = 6 if aspect_hw >= 0.48 else 7
        prep_results: dict[str, dict[str, Any]] = {}
        for vname, vimg in variants.items():
            prep_results[vname] = run_single_tesseract(vimg, psm=fair_psm)
        if aspect_hw >= 0.48:
            prep_results["I_twoline_split_H"] = run_twoline_split_experiment(variants["H_combo_deskew_clahe_denoise_sharpen"])

        final_plate = (
            baseline.get("normalized_ocr", "UNKNOWN")
            if baseline.get("validation_status") == "format_valid"
            else "UNKNOWN"
        )
        collected.append({
            "sample_id": sid,
            "source_type": source_type,
            "source_media": source_media,
            "frame_index": frame_index,
            "track_id": track_id,
            "journey_id": journey_id,
            "group": group,
            "color_hint": color_hint,
            "veh_w": vw,
            "veh_h": vh,
            "plate_raw_w": rw,
            "plate_raw_h": rh,
            "plate_padded_w": pw,
            "plate_padded_h": ph,
            "plate_aspect_hw": round(aspect_hw, 3),
            "yolo_c_conf": box_info["conf"],
            "yolo_c_box_count": box_count,
            "edge_clipped": box_info["edge_clipped"],
            "brightness_mean": brightness,
            "laplacian_var": lap_var,
            "deskew_angle": deskew_angle,
            "baseline_raw_ocr": baseline.get("raw_ocr", "UNKNOWN"),
            "baseline_ocr_conf": baseline.get("ocr_confidence"),
            "baseline_normalized": baseline.get("normalized_ocr", "UNKNOWN"),
            "baseline_validation_status": baseline.get("validation_status", "unverified"),
            "baseline_final_plate": final_plate,
            "baseline_rejection_reason": baseline.get("ocr_reason", ""),
            "baseline_tesseract_calls": baseline.get("tesseract_calls", 0),
            "baseline_early_exit": baseline.get("early_exit", False),
            "baseline_elapsed_ms": baseline.get("ocr_elapsed_ms", 0.0),
            "fair_psm": fair_psm,
            "preprocessing": prep_results,
            "note": note,
        })

    # ------------------------------------------------------------------
    # PART 1: 4 core videos + 1 extra unique upload video via YOLO-A -> ByteTrack -> TrackCropBuffer -> YOLO-C
    # ------------------------------------------------------------------
    video_jobs = [
        ("cctv_6s_h264.mp4", ROOT / "datasets/test_videos/cctv_6s_h264.mp4", 96, 1, 8),
        ("giao_thong_nga_tu.mp4", ROOT / "datasets/test_videos/giao_thong_nga_tu.mp4", 52, 1, 8),
        ("Download.mp4", ROOT / "datasets/test_videos/Download.mp4", 180, 2, 14),
        ("test_traffic.mp4", ROOT / "uploads/d051f8f921b449a6b3e71aa4265c828c_test_traffic.mp4", 120, 3, 12),
        ("videoTest (1).mp4", ROOT / "uploads/03f9a57f860c4a179c6def130c5f275b_videoTest (1).mp4", 150, 3, 10),
    ]
    per_video_summary: dict[str, Any] = {}

    for vname, vpath, max_frames, step, max_samples_from_video in video_jobs:
        if not vpath.exists():
            continue
        cap = cv2.VideoCapture(str(vpath))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        tracker = PreTrackByteTracker(frame_rate=fps)
        ledger = VehicleTrackLedger(fps=fps)
        buf = runtime.TrackCropBuffer(max_crops_per_track=5, max_tracks=128)
        fidx = 0
        sampled_frames = 0
        while fidx < max_frames:
            ok, frame = cap.read()
            if not ok:
                break
            if fidx % step == 0:
                sampled_frames += 1
                res_a = veh_det.predict(source=frame, imgsz=640, conf=0.35, classes=vehicle_class_ids, verbose=False, device=device)[0]
                raw_dets = runtime.normalize_result_boxes(
                    res_a, frame_index=fidx, source_id=vname, timestamp=fidx / max(1.0, fps),
                    model_type="vehicle_detector", class_aliases=runtime.VEHICLE_CLASS_ALIASES,
                )
                tracked = tracker.update(raw_dets, frame)
                ledger.update(tracked, fidx)
                all_boxes = [d.bbox for d in tracked if d.track_id is not None]
                for idx_d, d in enumerate(tracked):
                    if d.track_id is None:
                        continue
                    jid = ledger.track_to_entity.get(d.track_id)
                    others = [b for j, b in enumerate(all_boxes) if j != idx_d]
                    buf.record(
                        track_id=d.track_id, journey_id=jid, frame_index=fidx,
                        frame=frame, bbox=d.bbox, detection_conf=d.confidence, other_bboxes=others,
                    )
            fidx += 1
        cap.release()

        # Evaluate YOLO-C on buffered best crops per journey
        v_eval = 0
        v_hit = 0
        v_added = 0
        v_multi_crop_tracks = 0
        for jid in sorted(buf._by_journey.keys()):
            crops = buf.get_best_crops(track_id=-1, journey_id=jid, limit=3)
            hits_this_journey = 0
            best_hit_for_journey = None
            for entry in crops:
                v_crop = entry["crop"]
                v_eval += 1
                yolo_c_stats["total_vehicle_crops_evaluated"] += 1
                yc = extract_yolo_c_details(v_crop, plt_det, device, conf_thresh=0.22)
                if yc["box_count"] > 0:
                    v_hit += 1
                    hits_this_journey += 1
                    yolo_c_stats["vehicle_crops_with_plate"] += 1
                    cand = (entry, yc)
                    if best_hit_for_journey is None or yc["boxes"][0]["conf"] > best_hit_for_journey[1]["boxes"][0]["conf"]:
                        best_hit_for_journey = cand
                else:
                    yolo_c_stats["vehicle_crops_no_plate"] += 1
            if hits_this_journey >= 2:
                v_multi_crop_tracks += 1
                yolo_c_stats["multi_crop_same_vehicle_tracks"] += 1
            if best_hit_for_journey is not None and v_added < max_samples_from_video:
                entry, yc = best_hit_for_journey
                note = ""
                if vname == "cctv_6s_h264.mp4" and entry["frame_index"] == 24:
                    note = "TASK04_CCTV_VIOLATOR_F24_SAMPLE"
                register_sample(
                    source_type="video_vehicle_crop",
                    source_media=vname,
                    frame_index=entry["frame_index"],
                    track_id=entry["track_id"],
                    journey_id=jid,
                    vehicle_crop=entry["crop"],
                    box_info=yc["boxes"][0],
                    box_count=yc["box_count"],
                    note=note,
                )
                v_added += 1

        per_video_summary[vname] = {
            "resolution": [w, h],
            "fps": round(fps, 2),
            "frames_read": fidx,
            "frames_sampled": sampled_frames,
            "journeys_buffered": len(buf._by_journey),
            "vehicle_crops_evaluated": v_eval,
            "vehicle_crops_with_plate": v_hit,
            "vehicle_crops_no_plate": v_eval - v_hit,
            "plate_detection_rate": round(v_hit / max(1, v_eval), 4),
            "multi_crop_tracks_with_plate": v_multi_crop_tracks,
            "samples_collected": v_added,
        }
        print(f"[VIDEO {vname}] journeys={len(buf._by_journey)} eval={v_eval} hit={v_hit} collected={v_added}")

    # Ensure the EXACT Task 04 CCTV violating motorbike crop (68x142 -> 10x9 at f=24) is explicitly present
    has_task04_cctv = any(s["note"] == "TASK04_CCTV_VIOLATOR_F24_SAMPLE" for s in collected)
    if not has_task04_cctv:
        t4_veh = read_image_unicode(Path(r"C:\Users\ADMIN\.gemini\antigravity\brain\73468518-fbe5-4614-b5d8-74798194bb7c\scratch\task04_integration\outputs\evidence\task04-cctv-y470\track_5_frame_45_vehicle.jpg"))
        if t4_veh is not None:
            yc = extract_yolo_c_details(t4_veh, plt_det, device, conf_thresh=0.22)
            if yc["box_count"] > 0:
                register_sample(
                    source_type="video_vehicle_crop",
                    source_media="cctv_6s_h264.mp4",
                    frame_index=24,
                    track_id=5,
                    journey_id=1,
                    vehicle_crop=t4_veh,
                    box_info=yc["boxes"][0],
                    box_count=yc["box_count"],
                    note="TASK04_CCTV_VIOLATOR_F24_SAMPLE",
                )

    # ------------------------------------------------------------------
    # PART 2: Unique real uploaded images in uploads/ (deduped by MD5)
    # ------------------------------------------------------------------
    seen_md5: set[str] = set()
    img_files = sorted(
        p for p in (ROOT / "uploads").iterdir()
        if p.is_file()
        and p.suffix.lower() in (".jpg", ".jpeg", ".png")
        and "geometry_preview" not in p.name.lower()
    )
    image_summary: dict[str, Any] = {}
    for img_path in img_files:
        md5 = hashlib.md5(img_path.read_bytes()).hexdigest()
        if md5 in seen_md5:
            continue
        seen_md5.add(md5)
        img = read_image_unicode(img_path)
        if img is None or img.size == 0:
            continue
        yolo_c_stats["direct_full_images_evaluated"] += 1
        yc = extract_yolo_c_details(img, plt_det, device, conf_thresh=0.22)
        if yc["box_count"] > 0:
            yolo_c_stats["direct_full_images_with_plate"] += 1
            for b_idx, binfo in enumerate(yc["boxes"][:4]):
                register_sample(
                    source_type="uploaded_image_direct",
                    source_media=img_path.name,
                    frame_index=b_idx,
                    track_id=None,
                    journey_id=None,
                    vehicle_crop=img,
                    box_info=binfo,
                    box_count=yc["box_count"],
                    note=f"direct_yolo_c_box_{b_idx}",
                )
        else:
            # Also check if image itself IS already a tight plate crop (e.g. plate_ocr_temp.png)
            ih, iw = img.shape[:2]
            if iw <= 400 and ih <= 260:
                binfo = {
                    "conf": 0.0,
                    "bbox": [0, 0, iw, ih],
                    "raw_w": iw, "raw_h": ih,
                    "padded_bbox": [0, 0, iw, ih],
                    "padded_w": iw, "padded_h": ih,
                    "edge_clipped": False,
                    "raw_crop": img.copy(),
                    "padded_crop": img.copy(),
                }
                register_sample(
                    source_type="pre_cropped_plate_image",
                    source_media=img_path.name,
                    frame_index=0,
                    track_id=None,
                    journey_id=None,
                    vehicle_crop=None,
                    box_info=binfo,
                    box_count=0,
                    note="yolo_c_no_box_on_tight_plate_crop",
                )
        image_summary[img_path.name] = {
            "shape": list(img.shape),
            "yolo_c_boxes": yc["box_count"],
            "confs": [b["conf"] for b in yc["boxes"]],
        }
        print(f"[IMAGE {img_path.name}] shape={img.shape} boxes={yc['box_count']}")

    # ------------------------------------------------------------------
    # Write ocr_samples.csv
    # ------------------------------------------------------------------
    samples_csv = REPORT_DIR / "ocr_samples.csv"
    sample_fields = [
        "sample_id", "source_type", "source_media", "frame_index", "track_id", "journey_id",
        "group", "color_hint", "veh_w", "veh_h", "plate_raw_w", "plate_raw_h",
        "plate_padded_w", "plate_padded_h", "plate_aspect_hw", "yolo_c_conf", "yolo_c_box_count",
        "edge_clipped", "brightness_mean", "laplacian_var", "deskew_angle",
        "baseline_raw_ocr", "baseline_ocr_conf", "baseline_normalized",
        "baseline_validation_status", "baseline_final_plate", "baseline_rejection_reason",
        "baseline_tesseract_calls", "baseline_early_exit", "baseline_elapsed_ms", "note",
    ]
    with samples_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=sample_fields)
        writer.writeheader()
        for row in collected:
            writer.writerow({k: row.get(k) for k in sample_fields})

    # ------------------------------------------------------------------
    # Write preprocessing_comparison.csv
    # ------------------------------------------------------------------
    prep_csv = REPORT_DIR / "preprocessing_comparison.csv"
    prep_fields = [
        "sample_id", "source_media", "group", "plate_raw_w", "plate_raw_h", "fair_psm",
        "variant", "raw_ocr", "ocr_conf", "normalized", "format_valid", "trusted",
        "final_plate", "reason", "elapsed_ms",
    ]
    variant_agg: dict[str, dict[str, Any]] = {}
    with prep_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=prep_fields)
        writer.writeheader()
        for row in collected:
            for vname, pres in row["preprocessing"].items():
                writer.writerow({
                    "sample_id": row["sample_id"],
                    "source_media": row["source_media"],
                    "group": row["group"],
                    "plate_raw_w": row["plate_raw_w"],
                    "plate_raw_h": row["plate_raw_h"],
                    "fair_psm": row["fair_psm"],
                    "variant": vname,
                    "raw_ocr": pres["raw_ocr"],
                    "ocr_conf": pres["ocr_conf"],
                    "normalized": pres["normalized"],
                    "format_valid": pres["format_valid"],
                    "trusted": pres["trusted"],
                    "final_plate": pres["final_plate"],
                    "reason": pres["reason"],
                    "elapsed_ms": pres["elapsed_ms"],
                })
                agg = variant_agg.setdefault(vname, {
                    "evaluated": 0, "has_raw_text": 0, "format_valid": 0,
                    "trusted_non_unknown": 0, "unknown": 0, "confs": [], "elapsed_ms": [],
                })
                agg["evaluated"] += 1
                if pres["raw_ocr"] not in ("UNKNOWN", "") and not str(pres["raw_ocr"]).startswith("ERR:"):
                    agg["has_raw_text"] += 1
                if pres["format_valid"]:
                    agg["format_valid"] += 1
                if pres["trusted"]:
                    agg["trusted_non_unknown"] += 1
                else:
                    agg["unknown"] += 1
                if pres["ocr_conf"] > 0:
                    agg["confs"].append(pres["ocr_conf"])
                agg["elapsed_ms"].append(pres["elapsed_ms"])

    for vname, agg in variant_agg.items():
        agg["mean_conf_when_non_empty"] = round(statistics.mean(agg["confs"]), 4) if agg["confs"] else 0.0
        agg["mean_elapsed_ms"] = round(statistics.mean(agg["elapsed_ms"]), 2) if agg["elapsed_ms"] else 0.0
        del agg["confs"]
        del agg["elapsed_ms"]

    # ------------------------------------------------------------------
    # Baseline & YOLO-C aggregate stats
    # ------------------------------------------------------------------
    total_samples = len(collected)
    has_raw = sum(1 for r in collected if r["baseline_raw_ocr"] not in ("UNKNOWN", "", "OCR_UNAVAILABLE"))
    accepted = sum(1 for r in collected if r["baseline_validation_status"] == "format_valid")
    unknown_count = sum(1 for r in collected if r["baseline_final_plate"] == "UNKNOWN")
    invalid_format = sum(1 for r in collected if r["baseline_rejection_reason"] == "invalid_vn_plate_format")
    below_conf = sum(1 for r in collected if r["baseline_rejection_reason"] == "below_confidence_threshold")
    empty_ocr = sum(1 for r in collected if r["baseline_rejection_reason"] == "empty_ocr_output")
    too_small = sum(1 for r in collected if r["plate_raw_w"] < 40 or r["plate_raw_h"] < 16)
    insufficient = sum(1 for r in collected if r["group"] == "F_insufficient_info")

    group_counts = dict(Counter(r["group"] for r in collected))
    color_counts = dict(Counter(r["color_hint"] for r in collected))

    def quantiles(vals: list[float]) -> dict[str, Any]:
        if not vals:
            return {}
        sv = sorted(vals)
        n = len(sv)
        return {
            "count": n,
            "min": round(sv[0], 4),
            "p25": round(sv[int(0.25 * (n - 1))], 4),
            "median": round(statistics.median(sv), 4),
            "p75": round(sv[int(0.75 * (n - 1))], 4),
            "max": round(sv[-1], 4),
            "mean": round(statistics.mean(sv), 4),
        }

    hashes_after = {p: sha256_file(ROOT / p) for p in PROTECTED_FILES}
    vn_validator_audit = audit_vn_plate_validator()

    baseline_json = {
        "task": "TASK_05_OCR_DIAGNOSTIC_AND_BASELINE_EVALUATION",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+07:00"),
        "tesseract_path": tess_path,
        "protected_hashes_before": hashes_before,
        "protected_hashes_after": hashes_after,
        "protected_unchanged": hashes_before == hashes_after,
        "baseline_summary": {
            "total_plate_samples_collected": total_samples,
            "samples_with_raw_text": has_raw,
            "samples_validator_accepted_trusted": accepted,
            "samples_unknown": unknown_count,
            "samples_invalid_vn_plate_format": invalid_format,
            "samples_below_confidence_threshold": below_conf,
            "samples_empty_ocr_output": empty_ocr,
            "samples_crop_too_small_lt_40x16": too_small,
            "samples_insufficient_quality_group_F": insufficient,
            "yolo_c_vehicle_crops_no_plate": yolo_c_stats["vehicle_crops_no_plate"],
            "ground_truth_metrics": {
                "exact_match_accuracy": "NOT AVAILABLE (no independent labeled ground-truth dataset)",
                "character_error_rate_cer": "NOT AVAILABLE",
                "accuracy_by_size_group": "NOT AVAILABLE",
                "accuracy_by_1line_vs_2line": "NOT AVAILABLE",
            },
            "group_distribution": group_counts,
            "color_hint_distribution": color_counts,
            "mean_baseline_elapsed_ms": round(statistics.mean(r["baseline_elapsed_ms"] for r in collected), 2) if collected else 0.0,
            "mean_baseline_tesseract_calls": round(statistics.mean(r["baseline_tesseract_calls"] for r in collected), 2) if collected else 0.0,
        },
        "yolo_c_evaluation": {
            "total_vehicle_crops_evaluated": yolo_c_stats["total_vehicle_crops_evaluated"],
            "vehicle_crops_with_plate": yolo_c_stats["vehicle_crops_with_plate"],
            "vehicle_crops_no_plate": yolo_c_stats["vehicle_crops_no_plate"],
            "vehicle_plate_detection_rate": round(
                yolo_c_stats["vehicle_crops_with_plate"] / max(1, yolo_c_stats["total_vehicle_crops_evaluated"]), 4
            ),
            "direct_full_images_evaluated": yolo_c_stats["direct_full_images_evaluated"],
            "direct_full_images_with_plate": yolo_c_stats["direct_full_images_with_plate"],
            "multi_bbox_cases": yolo_c_stats["multi_bbox_cases"],
            "edge_clipped_cases": yolo_c_stats["edge_clipped_cases"],
            "multi_crop_same_vehicle_tracks": yolo_c_stats["multi_crop_same_vehicle_tracks"],
            "confidence_distribution": quantiles(yolo_c_stats["all_confidences"]),
            "plate_raw_width_distribution": quantiles(yolo_c_stats["all_raw_widths"]),
            "plate_raw_height_distribution": quantiles(yolo_c_stats["all_raw_heights"]),
            "tiny_crop_ratio_lt_40w_or_16h": round(too_small / max(1, total_samples), 4),
            "per_video": per_video_summary,
            "per_uploaded_image": image_summary,
        },
        "preprocessing_comparison_summary": variant_agg,
        "vn_plate_validator_audit": vn_validator_audit,
        "cctv_task04_sample": next((r for r in collected if r["note"] == "TASK04_CCTV_VIOLATOR_F24_SAMPLE"), None),
        "samples": [
            {k: v for k, v in r.items() if k != "preprocessing"}
            for r in collected
        ],
        "elapsed_seconds": round(time.perf_counter() - started, 2),
    }

    out_json = REPORT_DIR / "task05_ocr_baseline.json"
    out_json.write_text(json.dumps(baseline_json, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"TASK05_DIAG_DONE samples={total_samples} accepted={accepted} unknown={unknown_count} protected={baseline_json['protected_unchanged']} elapsed={baseline_json['elapsed_seconds']}s")


if __name__ == "__main__":
    main()
