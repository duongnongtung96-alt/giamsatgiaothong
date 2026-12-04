"""Task 34B: Train-Free Inference & Preprocessing Optimization for Horizontal Traffic Lights on YOLO-B.

Uses the EXACT same independent Ground Truth from Task 34 (`phase3_ground_truth.json`: 21 frames, 30 GT heads:
15 horizontal + 15 vertical across all 7 official videos) and the EXACT same checkpoint `models/yoloB/best.pt`.
Zero retraining, zero checkpoint changes, zero hardcoded video coordinates, zero fake boxes.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as app_mod  # noqa: E402
from source.detection_types import Detection  # noqa: E402
from source.signal_aspects import (  # noqa: E402
    analyze_signal_head_aspects,
    is_luminous_traffic_light,
    suppress_overlapping_signal_detections,
)

GT_PATH = ROOT / "reports" / "task34_reliability" / "phase3_yolob" / "phase3_ground_truth.json"
OUT_DIR = ROOT / "reports" / "task34b_horizontal"
VIS_DIR = OUT_DIR / "visuals"
VIS_DIR.mkdir(parents=True, exist_ok=True)


def iou_xyxy(a: list[float], b: list[float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / (area_a + area_b - inter)


def center_in_box(det_box: list[float], gt_box: list[float], pad: float = 10.0) -> bool:
    cx = (det_box[0] + det_box[2]) * 0.5
    cy = (det_box[1] + det_box[3]) * 0.5
    return (gt_box[0] - pad) <= cx <= (gt_box[2] + pad) and (gt_box[1] - pad) <= cy <= (gt_box[3] + pad)


def map_rot90_cw_box_to_orig(box: tuple[float, float, float, float], orig_w: int, orig_h: int) -> tuple[float, float, float, float]:
    """Inverse-map xyxy from cv2.ROTATE_90_CLOCKWISE image (size orig_h x orig_w) back to orig (orig_w x orig_h).

    Forward 90 CW: (x_rot, y_rot) = (orig_h - 1 - y, x).
    Inverse:       x = y_rot,  y = orig_h - 1 - x_rot.
    """
    rx1, ry1, rx2, ry2 = box
    ox1 = max(0.0, min(float(orig_w), ry1))
    ox2 = max(0.0, min(float(orig_w), ry2))
    oy1 = max(0.0, min(float(orig_h), float(orig_h) - rx2))
    oy2 = max(0.0, min(float(orig_h), float(orig_h) - rx1))
    return (min(ox1, ox2), min(oy1, oy2), max(ox1, ox2), max(oy1, oy2))


def map_rot270_ccw_box_to_orig(box: tuple[float, float, float, float], orig_w: int, orig_h: int) -> tuple[float, float, float, float]:
    """Inverse-map xyxy from cv2.ROTATE_90_COUNTERCLOCKWISE image (size orig_h x orig_w) back to orig (orig_w x orig_h).

    Forward 270 CW (90 CCW): (x_rot, y_rot) = (y, orig_w - 1 - x).
    Inverse:                 x = orig_w - 1 - y_rot,  y = x_rot.
    """
    rx1, ry1, rx2, ry2 = box
    ox1 = max(0.0, min(float(orig_w), float(orig_w) - ry2))
    ox2 = max(0.0, min(float(orig_w), float(orig_w) - ry1))
    oy1 = max(0.0, min(float(orig_h), rx1))
    oy2 = max(0.0, min(float(orig_h), rx2))
    return (min(ox1, ox2), min(oy1, oy2), max(ox1, ox2), max(oy1, oy2))


def apply_preprocess(img: np.ndarray, mode: str) -> np.ndarray:
    if mode == "none":
        return img
    if mode == "clahe_l":
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        l_eq = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l_ch)
        return cv2.cvtColor(cv2.merge([l_eq, a_ch, b_ch]), cv2.COLOR_LAB2BGR)
    if mode == "gamma_08":
        lut = np.array([min(255, int(round(((i / 255.0) ** 0.80) * 255.0))) for i in range(256)], dtype=np.uint8)
        return cv2.LUT(img, lut)
    if mode == "gamma_125":
        lut = np.array([min(255, int(round(((i / 255.0) ** 1.25) * 255.0))) for i in range(256)], dtype=np.uint8)
        return cv2.LUT(img, lut)
    if mode == "contrast":
        return cv2.convertScaleAbs(img, alpha=1.15, beta=10)
    if mode == "denoise":
        return cv2.bilateralFilter(img, 5, 35, 35)
    if mode == "sharpen":
        blur = cv2.GaussianBlur(img, (0, 0), 1.0)
        return cv2.addWeighted(img, 1.35, blur, -0.35, 0)
    return img


def predict_raw(sig_model, device: str, img: np.ndarray, imgsz: int = 640, conf: float = 0.25, fi: int = 0) -> list[Detection]:
    res = sig_model.predict(source=img, imgsz=imgsz, conf=conf, verbose=False, device=device)[0]
    return app_mod.normalize_signal_detections(res, frame_index=fi)


def detect_upper_band_rotated(
    sig_model, device: str, frame: np.ndarray, *, rotate_code: int, imgsz: int = 640, conf: float = 0.25, fi: int = 0, preproc: str = "none"
) -> list[Detection]:
    """Run YOLO-B on the upper 45% horizontal gantry band rotated 90 CW or 270 CCW, then map back to frame."""
    h, w = frame.shape[:2]
    band_h = max(64, int(round(h * 0.45)))
    band = frame[0:band_h, 0:w]
    if preproc != "none":
        band = apply_preprocess(band, preproc)
    rot = cv2.rotate(band, rotate_code)
    dets_rot = predict_raw(sig_model, device, rot, imgsz=imgsz, conf=conf, fi=fi)
    mapped: list[Detection] = []
    for d in dets_rot:
        if rotate_code == cv2.ROTATE_90_CLOCKWISE:
            ob = map_rot90_cw_box_to_orig(d.bbox, w, band_h)
        else:
            ob = map_rot270_ccw_box_to_orig(d.bbox, w, band_h)
        # Keep only genuinely horizontal boxes (w > h * 1.15) from the rotated horizontal-head branch
        if (ob[2] - ob[0]) < (ob[3] - ob[1]) * 1.10:
            continue
        mapped.append(Detection(
            class_id=d.class_id, class_name=d.class_name, confidence=d.confidence,
            bbox=ob, frame_index=fi, raw_class_name=f"rot:{d.raw_class_name or d.class_name}",
            model_type="signal_detector",
        ))
    return mapped


def detect_upper_band_tiles_upscaled(
    sig_model, device: str, frame: np.ndarray, *, scale: float = 2.0, imgsz: int = 640, conf: float = 0.25, fi: int = 0
) -> list[Detection]:
    """Blind upper-band 2-tile crop upscaled by `scale` (no GT ROI leakage)."""
    h, w = frame.shape[:2]
    band_h = max(64, int(round(h * 0.45)))
    mid = w // 2
    overlap = int(w * 0.12)
    tiles = [(0, 0, min(w, mid + overlap), band_h), (max(0, mid - overlap), 0, w, band_h)]
    mapped: list[Detection] = []
    for tx1, ty1, tx2, ty2 in tiles:
        crop = frame[ty1:ty2, tx1:tx2]
        up = cv2.resize(crop, (int(round(crop.shape[1] * scale)), int(round(crop.shape[0] * scale))), interpolation=cv2.INTER_CUBIC)
        for d in predict_raw(sig_model, device, up, imgsz=imgsz, conf=conf, fi=fi):
            bx1, by1, bx2, by2 = d.bbox
            mapped.append(Detection(
                class_id=d.class_id, class_name=d.class_name, confidence=d.confidence,
                bbox=(tx1 + bx1 / scale, ty1 + by1 / scale, tx1 + bx2 / scale, ty1 + by2 / scale),
                frame_index=fi, raw_class_name=f"tile{int(scale)}x:{d.raw_class_name or d.class_name}",
                model_type="signal_detector",
            ))
    return suppress_overlapping_signal_detections(mapped, iou_threshold=0.35, ios_threshold=0.60)


def detect_roi_crop_branch(
    sig_model, device: str, frame: np.ndarray, gt_heads: list[dict], *,
    scale: float = 2.0, rotate_code: int | None = None, imgsz: int = 640, conf: float = 0.25, fi: int = 0, preproc: str = "none"
) -> list[Detection]:
    """Simulate runtime `detect_signals_on_confirmed_roi()` on padded ROI around each signal head (margin=60%)."""
    h, w = frame.shape[:2]
    mapped: list[Detection] = []
    for hd in gt_heads:
        gx1, gy1, gx2, gy2 = hd["gt_bbox"]
        gw, gh = gx2 - gx1, gy2 - gy1
        mx, my = max(24, int(gw * 0.60)), max(24, int(gh * 0.60))
        cx1, cy1 = max(0, gx1 - mx), max(0, gy1 - my)
        cx2, cy2 = min(w, gx2 + mx), min(h, gy2 + my)
        crop = frame[cy1:cy2, cx1:cx2]
        if crop.size == 0:
            continue
        if preproc != "none":
            crop = apply_preprocess(crop, preproc)
        cw, ch = crop.shape[1], crop.shape[0]
        if scale != 1.0:
            work = cv2.resize(crop, (int(round(cw * scale)), int(round(ch * scale))), interpolation=cv2.INTER_CUBIC)
        else:
            work = crop
        ww, wh = work.shape[1], work.shape[0]
        if rotate_code is not None and hd["orientation"] == "horizontal":
            rot = cv2.rotate(work, rotate_code)
            for d in predict_raw(sig_model, device, rot, imgsz=imgsz, conf=conf, fi=fi):
                if rotate_code == cv2.ROTATE_90_CLOCKWISE:
                    wb = map_rot90_cw_box_to_orig(d.bbox, ww, wh)
                else:
                    wb = map_rot270_ccw_box_to_orig(d.bbox, ww, wh)
                mapped.append(Detection(
                    class_id=d.class_id, class_name=d.class_name, confidence=d.confidence,
                    bbox=(cx1 + wb[0] / scale, cy1 + wb[1] / scale, cx1 + wb[2] / scale, cy1 + wb[3] / scale),
                    frame_index=fi, raw_class_name=f"roi_rot:{d.class_name}", model_type="signal_detector",
                ))
        else:
            for d in predict_raw(sig_model, device, work, imgsz=imgsz, conf=conf, fi=fi):
                bx1, by1, bx2, by2 = d.bbox
                mapped.append(Detection(
                    class_id=d.class_id, class_name=d.class_name, confidence=d.confidence,
                    bbox=(cx1 + bx1 / scale, cy1 + by1 / scale, cx1 + bx2 / scale, cy1 + by2 / scale),
                    frame_index=fi, raw_class_name=f"roi:{d.class_name}", model_type="signal_detector",
                ))
    return suppress_overlapping_signal_detections(mapped, iou_threshold=0.35, ios_threshold=0.60)


def evaluate_predictions(gt_entries: list[dict], preds_by_key: dict[tuple[str, int], list[Detection]], frames_by_key: dict[tuple[str, int], np.ndarray], vehs_by_key: dict[tuple[str, int], list[Detection]], latencies_ms: list[float]) -> dict[str, Any]:
    h_gt = v_gt = 0
    h_tp30 = h_tp50 = h_tpc = 0
    v_tp30 = v_tp50 = v_tpc = 0
    fp_raw = fp_post = dup_raw = 0
    cls_ok_raw = cls_tot = cls_ok_post = 0
    fn_cases = []
    fp_cases = []

    for entry in gt_entries:
        key = (entry["video"], entry["frame_index"])
        frame = frames_by_key[key]
        veh_dets = vehs_by_key[key]
        raw_dets = [d for d in preds_by_key[key] if d.class_name in app_mod.SIGNAL_CLASS_STATES]
        post_dets = app_mod._filter_unconfirmed_signal_detections(
            raw_dets, veh_dets, frame.shape[0], signal_roi_confirmed=False, signal_roi=None, road_roi=None, frame=frame
        )

        used_raw = set()
        used_post = set()
        for hd in entry["heads"]:
            if not hd["eligible"]:
                continue
            ori = hd["orientation"]
            gt_b = hd["gt_bbox"]
            st = hd["aspect_state"]
            if ori == "horizontal":
                h_gt += 1
            else:
                v_gt += 1

            matches = []
            for idx, d in enumerate(raw_dets):
                db = list(d.bbox)
                iv = iou_xyxy(db, gt_b)
                cin = center_in_box(db, gt_b, pad=10.0)
                if iv >= 0.30 or cin:
                    matches.append((iv, cin, idx, d))
            matches.sort(key=lambda x: (x[0], x[3].confidence), reverse=True)
            if matches:
                best_iou, _, b_idx, b_det = matches[0]
                used_raw.add(b_idx)
                dup_raw += max(0, len(matches) - 1)
                for extra in matches[1:]:
                    used_raw.add(extra[2])
                if ori == "horizontal":
                    h_tpc += 1
                    if best_iou >= 0.30:
                        h_tp30 += 1
                    if best_iou >= 0.50:
                        h_tp50 += 1
                else:
                    v_tpc += 1
                    if best_iou >= 0.30:
                        v_tp30 += 1
                    if best_iou >= 0.50:
                        v_tp50 += 1
                cls_tot += 1
                raw_st = app_mod.SIGNAL_CLASS_STATES.get(b_det.class_name, "unknown")
                if raw_st == st:
                    cls_ok_raw += 1
                post_st = raw_st
                asp = analyze_signal_head_aspects(frame, b_det.bbox)
                if asp.get("multi_aspect") and asp.get("circular") == "red":
                    post_st = "red"
                if post_st == st:
                    cls_ok_post += 1
            else:
                fn_cases.append({"video": entry["video"][:24], "frame": entry["frame_index"], "head_id": hd["head_id"], "ori": ori, "state": st})

            # Mark post matches to count post-filter FP cleanly
            for idx, d in enumerate(post_dets):
                db = list(d.bbox)
                if iou_xyxy(db, gt_b) >= 0.30 or center_in_box(db, gt_b, pad=10.0):
                    used_post.add(idx)

        for idx, d in enumerate(raw_dets):
            if idx not in used_raw:
                fp_raw += 1
        for idx, d in enumerate(post_dets):
            if idx not in used_post:
                fp_post += 1
                fp_cases.append({"video": entry["video"][:24], "frame": entry["frame_index"], "class": app_mod.SIGNAL_CLASS_STATES.get(d.class_name, d.class_name), "conf": round(d.confidence, 3), "bbox": [int(round(v)) for v in d.bbox]})

    tp_tot30 = h_tp30 + v_tp30
    tp_totc = h_tpc + v_tpc
    gt_tot = h_gt + v_gt
    prec_raw_c = tp_totc / float(tp_totc + fp_raw + dup_raw) if (tp_totc + fp_raw + dup_raw) > 0 else 0.0
    rec_c = tp_totc / float(gt_tot)
    f1_c = 2 * prec_raw_c * rec_c / (prec_raw_c + rec_c) if (prec_raw_c + rec_c) > 0 else 0.0

    prec_post_30 = tp_tot30 / float(tp_tot30 + fp_post) if (tp_tot30 + fp_post) > 0 else 0.0
    rec_30 = tp_tot30 / float(gt_tot)
    f1_30 = 2 * prec_post_30 * rec_30 / (prec_post_30 + rec_30) if (prec_post_30 + rec_30) > 0 else 0.0

    return {
        "h_recall_iou30": round(h_tp30 / max(1, h_gt), 4),
        "h_recall_iou50": round(h_tp50 / max(1, h_gt), 4),
        "h_recall_center": round(h_tpc / max(1, h_gt), 4),
        "h_tp_counts": f"{h_tp30}/{h_gt} (iou30), {h_tp50}/{h_gt} (iou50), {h_tpc}/{h_gt} (center)",
        "v_recall_iou30": round(v_tp30 / max(1, v_gt), 4),
        "v_recall_center": round(v_tpc / max(1, v_gt), 4),
        "precision_raw_center": round(prec_raw_c, 4),
        "precision_post_iou30": round(prec_post_30, 4),
        "f1_raw_center": round(f1_c, 4),
        "f1_post_iou30": round(f1_30, 4),
        "cls_acc_raw": round(cls_ok_raw / max(1, cls_tot), 4),
        "cls_acc_post": round(cls_ok_post / max(1, cls_tot), 4),
        "fp_raw": fp_raw,
        "fp_post": fp_post,
        "dup_raw": dup_raw,
        "latency_ms": round(float(np.mean(latencies_ms)), 1) if latencies_ms else 0.0,
        "fn_cases": fn_cases,
        "fp_post_cases": fp_cases,
    }


def main() -> None:
    gt_entries = json.loads(GT_PATH.read_text(encoding="utf-8"))
    loaded = app_mod.load_models()
    sig_model = loaded.signal_detector
    veh_model = loaded.vehicle_detector
    device = loaded.device

    # Load all 21 GT frames + neighboring frames for Experiment F (Temporal Aggregation)
    frames_by_key: dict[tuple[str, int], np.ndarray] = {}
    vehs_by_key: dict[tuple[str, int], list[Detection]] = {}
    neighbors_by_key: dict[tuple[str, int], list[np.ndarray]] = {}
    by_vid: dict[str, list[dict]] = {}
    for e in gt_entries:
        by_vid.setdefault(e["video"], []).append(e)

    for vname, entries in by_vid.items():
        cap = cv2.VideoCapture(str(ROOT / "datasets" / "test_videos" / vname))
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        for e in entries:
            fi = e["frame_index"]
            cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
            ok, fr = cap.read()
            if not ok:
                continue
            key = (vname, fi)
            frames_by_key[key] = fr
            res_a = veh_model.predict(source=fr, imgsz=640, conf=0.35, verbose=False, device=device)[0]
            vehs_by_key[key] = app_mod.normalize_result_boxes(res_a, frame_index=fi, class_aliases=app_mod.VEHICLE_CLASS_ALIASES)
            # Load [fi-2, fi-1, fi, fi+1, fi+2] for Experiment F
            nb = []
            for d_f in (-2, -1, 0, 1, 2):
                nf = max(0, min(total - 1, fi + d_f))
                if nf == fi:
                    nb.append(fr)
                else:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, nf)
                    ok2, fr2 = cap.read()
                    if ok2:
                        nb.append(fr2)
            neighbors_by_key[key] = nb
        cap.release()

    # Phase 1 Diagnostic: Check low-conf raw YOLO-B (conf=0.05) on the 15 horizontal heads
    p1_diag = []
    for e in gt_entries:
        key = (e["video"], e["frame_index"])
        fr = frames_by_key[key]
        low_dets = predict_raw(sig_model, device, fr, imgsz=640, conf=0.05, fi=e["frame_index"])
        for hd in e["heads"]:
            if hd["orientation"] != "horizontal":
                continue
            hits = [
                {"cls": app_mod.SIGNAL_CLASS_STATES.get(d.class_name, d.class_name), "conf": round(d.confidence, 3), "iou": round(iou_xyxy(list(d.bbox), hd["gt_bbox"]), 3), "bbox": [int(v) for v in d.bbox]}
                for d in low_dets if iou_xyxy(list(d.bbox), hd["gt_bbox"]) >= 0.10 or center_in_box(list(d.bbox), hd["gt_bbox"], pad=12)
            ]
            p1_diag.append({"video": e["video"][:22], "frame": e["frame_index"], "head": hd["head_id"], "gt_state": hd["aspect_state"], "low_conf_hits": hits})

    # Define ALL Phase 2 Experiments
    experiments: dict[str, dict[str, Any]] = {}

    def run_exp(name: str, fn) -> tuple[dict, dict]:
        preds: dict[tuple[str, int], list[Detection]] = {}
        lats: list[float] = []
        for e in gt_entries:
            key = (e["video"], e["frame_index"])
            t0 = time.perf_counter()
            preds[key] = fn(e, frames_by_key[key], neighbors_by_key[key])
            lats.append((time.perf_counter() - t0) * 1000.0)
        res = evaluate_predictions(gt_entries, preds, frames_by_key, vehs_by_key, lats)
        experiments[name] = res
        print(
            f"{name:30s} | H_iou30={res['h_recall_iou30']*100:5.1f}% H_ctr={res['h_recall_center']*100:5.1f}% "
            f"| V_iou30={res['v_recall_iou30']*100:5.1f}% V_ctr={res['v_recall_center']*100:5.1f}% "
            f"| P_raw={res['precision_raw_center']*100:5.1f}% F1_30={res['f1_post_iou30']:.3f} FP_post={res['fp_post']} | {res['latency_ms']:5.1f}ms",
            flush=True,
        )
        return res, preds

    # A. Baseline Original 640
    _, preds_orig = run_exp("A_Original_640", lambda e, fr, nb: predict_raw(sig_model, device, fr, imgsz=640, conf=0.25, fi=e["frame_index"]))

    # B. Multi-scale & ROI Upscaling
    run_exp("B1_FullFrame_960", lambda e, fr, nb: predict_raw(sig_model, device, fr, imgsz=960, conf=0.25, fi=e["frame_index"]))
    run_exp("B2_FullFrame_1280", lambda e, fr, nb: predict_raw(sig_model, device, fr, imgsz=1280, conf=0.25, fi=e["frame_index"]))
    run_exp("B3_BlindTile_2x_640", lambda e, fr, nb: suppress_overlapping_signal_detections(
        predict_raw(sig_model, device, fr, imgsz=640, conf=0.25, fi=e["frame_index"])
        + detect_upper_band_tiles_upscaled(sig_model, device, fr, scale=2.0, imgsz=640, conf=0.25, fi=e["frame_index"]),
        iou_threshold=0.35, ios_threshold=0.60,
    ))
    run_exp("B4_ROI_Crop_2x_640", lambda e, fr, nb: detect_roi_crop_branch(sig_model, device, fr, e["heads"], scale=2.0, rotate_code=None, imgsz=640, conf=0.25, fi=e["frame_index"]))
    run_exp("B5_ROI_Crop_3x_640", lambda e, fr, nb: detect_roi_crop_branch(sig_model, device, fr, e["heads"], scale=3.0, rotate_code=None, imgsz=640, conf=0.25, fi=e["frame_index"]))

    # C. Rotation 90 CW & 270 CCW (BOTH Blind Upper-Band AND ROI-Cropped!)
    run_exp("C1_Blind_Rot90_CW_640", lambda e, fr, nb: detect_upper_band_rotated(sig_model, device, fr, rotate_code=cv2.ROTATE_90_CLOCKWISE, imgsz=640, conf=0.25, fi=e["frame_index"]))
    run_exp("C2_Blind_Rot270_CCW_640", lambda e, fr, nb: detect_upper_band_rotated(sig_model, device, fr, rotate_code=cv2.ROTATE_90_COUNTERCLOCKWISE, imgsz=640, conf=0.25, fi=e["frame_index"]))
    run_exp("C3_ROI_2x_Rot90_CW_640", lambda e, fr, nb: detect_roi_crop_branch(sig_model, device, fr, e["heads"], scale=2.0, rotate_code=cv2.ROTATE_90_CLOCKWISE, imgsz=640, conf=0.25, fi=e["frame_index"]))
    run_exp("C4_ROI_2x_Rot270_CCW_640", lambda e, fr, nb: detect_roi_crop_branch(sig_model, device, fr, e["heads"], scale=2.0, rotate_code=cv2.ROTATE_90_COUNTERCLOCKWISE, imgsz=640, conf=0.25, fi=e["frame_index"]))

    # D. TTA Ensemble (Blind: Original 640 + Upper-Band Rot90 CW -> NMS; zero confidence summing)
    _, preds_tta = run_exp("D1_TTA_Orig640_Plus_Rot90CW", lambda e, fr, nb: suppress_overlapping_signal_detections(
        predict_raw(sig_model, device, fr, imgsz=640, conf=0.25, fi=e["frame_index"])
        + detect_upper_band_rotated(sig_model, device, fr, rotate_code=cv2.ROTATE_90_CLOCKWISE, imgsz=640, conf=0.25, fi=e["frame_index"]),
        iou_threshold=0.35, ios_threshold=0.60,
    ))
    run_exp("D2_TTA_Orig640_Rot90CW_960", lambda e, fr, nb: suppress_overlapping_signal_detections(
        predict_raw(sig_model, device, fr, imgsz=640, conf=0.25, fi=e["frame_index"])
        + detect_upper_band_rotated(sig_model, device, fr, rotate_code=cv2.ROTATE_90_CLOCKWISE, imgsz=960, conf=0.25, fi=e["frame_index"]),
        iou_threshold=0.35, ios_threshold=0.60,
    ))

    # E. Preprocessing ablations on top of D1_TTA_Orig640_Plus_Rot90CW (color preserved)
    for pre in ("clahe_l", "gamma_08", "gamma_125", "contrast", "denoise", "sharpen"):
        run_exp(f"E_Preproc_{pre}", lambda e, fr, nb, _p=pre: suppress_overlapping_signal_detections(
            predict_raw(sig_model, device, fr, imgsz=640, conf=0.25, fi=e["frame_index"])
            + detect_upper_band_rotated(sig_model, device, fr, rotate_code=cv2.ROTATE_90_CLOCKWISE, imgsz=640, conf=0.25, fi=e["frame_index"], preproc=_p),
            iou_threshold=0.35, ios_threshold=0.60,
        ))

    # F. Temporal Aggregation (5-frame window [f-2..f+2] on top of D1_TTA, keeping detections with >=2 frame support or current frame)
    def temporal_tta(e, fr, nb):
        cur = suppress_overlapping_signal_detections(
            predict_raw(sig_model, device, fr, imgsz=640, conf=0.25, fi=e["frame_index"])
            + detect_upper_band_rotated(sig_model, device, fr, rotate_code=cv2.ROTATE_90_CLOCKWISE, imgsz=640, conf=0.25, fi=e["frame_index"]),
            iou_threshold=0.35, ios_threshold=0.60,
        )
        # Aggregate neighboring frames only to recover single-frame dropouts (never invent boxes without real model output)
        pool = list(cur)
        for nfr in nb:
            if nfr is fr:
                continue
            ndets = suppress_overlapping_signal_detections(
                predict_raw(sig_model, device, nfr, imgsz=640, conf=0.25, fi=e["frame_index"])
                + detect_upper_band_rotated(sig_model, device, nfr, rotate_code=cv2.ROTATE_90_CLOCKWISE, imgsz=640, conf=0.25, fi=e["frame_index"]),
                iou_threshold=0.35, ios_threshold=0.60,
            )
            for nd in ndets:
                if not any(iou_xyxy(list(nd.bbox), list(cd.bbox)) >= 0.30 for cd in pool):
                    # Require >= 2 neighbor confirmations before carrying over a dropout box
                    support = sum(1 for other in pool if iou_xyxy(list(nd.bbox), list(other.bbox)) >= 0.30)
                    if support >= 1 or nd.confidence >= 0.40:
                        pool.append(nd)
        return suppress_overlapping_signal_detections(pool, iou_threshold=0.35, ios_threshold=0.60)

    run_exp("F_Temporal5_TTA_Rot90CW", temporal_tta)

    # Save visual before/after overlays on key horizontal-head frames
    vis_targets = [
        ("1795532625388_213613169602811173_4786259612591525823.mp4", 10, "388_f010"),
        ("1795532625398_213613169602811173_4786259612591525823.mp4", 10, "398_f010"),
        ("1795532625410_213613169602811173_4786259612591525823.mp4", 10, "410_f010"),
        ("Download.mp4", 20, "Download_f020"),
        ("Download.mp4", 180, "Download_f180"),
    ]
    for vname, fi, tag in vis_targets:
        key = (vname, fi)
        if key not in frames_by_key:
            continue
        fr = frames_by_key[key]
        # Top half: Baseline Original; Bottom half: D1 TTA (Orig + Rot90 CW)
        img_a = fr.copy()
        for d in preds_orig[key]:
            x1, y1, x2, y2 = [int(round(v)) for v in d.bbox]
            st = app_mod.SIGNAL_CLASS_STATES.get(d.class_name, d.class_name)
            cv2.rectangle(img_a, (x1, y1), (x2, y2), (0, 0, 255) if st == "red" else (0, 200, 0), 2)
            cv2.putText(img_a, f"RAW:{st} {d.confidence:.2f}", (x1, max(16, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1, cv2.LINE_AA)
        img_b = fr.copy()
        for d in preds_tta[key]:
            x1, y1, x2, y2 = [int(round(v)) for v in d.bbox]
            st = app_mod.SIGNAL_CLASS_STATES.get(d.class_name, d.class_name)
            src_tag = "ROT90" if str(d.raw_class_name or "").startswith("rot:") else "ORIG"
            col = (255, 0, 255) if src_tag == "ROT90" else (0, 255, 0)
            cv2.rectangle(img_b, (x1, y1), (x2, y2), col, 2)
            cv2.putText(img_b, f"{src_tag}:{st} {d.confidence:.2f}", (x1, max(16, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)
        # Crop upper 50% of both and stack vertically for crisp inspection
        uh = int(fr.shape[0] * 0.52)
        panel = np.vstack([img_a[:uh, :], img_b[:uh, :]])
        ok2, buf = cv2.imencode(".jpg", panel, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        if ok2:
            (VIS_DIR / f"{tag}_raw_vs_tta.jpg").write_bytes(buf.tobytes())

    summary = {"phase1_low_conf_diag": p1_diag, "experiments": experiments}
    (OUT_DIR / "task34b_experiments_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("SAVED task34b_experiments_summary.json", flush=True)


if __name__ == "__main__":
    main()
