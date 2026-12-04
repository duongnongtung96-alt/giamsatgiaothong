"""Task 34 Phase 3: Independent Ground-Truth Evaluation of YOLO-B Completeness across all 7 official videos.

Ground Truth bounding boxes and states were annotated by direct visual inspection of the gridded frames
in `reports/task34_reliability/phase3_yolob/frames/*_grid.jpg`.
Evaluates Layer 1 (Raw YOLO-B), Layer 2 (Post-processing + ROI/Aspects), and Layer 3 (Error attribution).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as app_mod  # noqa: E402
from source.signal_aspects import analyze_signal_head_aspects  # noqa: E402

OUT_DIR = ROOT / "reports" / "task34_reliability" / "phase3_yolob"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def iou_xyxy(a: list[int], b: list[int]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / float(area_a + area_b - inter)


def center_in_box(det_box: list[int], gt_box: list[int], pad: int = 8) -> bool:
    cx = (det_box[0] + det_box[2]) * 0.5
    cy = (det_box[1] + det_box[3]) * 0.5
    return (gt_box[0] - pad) <= cx <= (gt_box[2] + pad) and (gt_box[1] - pad) <= cy <= (gt_box[3] + pad)


# Visually verified Ground Truth across all 7 videos (3 frames per video = 21 frames total).
# Every coordinate was read directly from the 100px gridded frames in phase3_yolob/frames/.
GROUND_TRUTH: list[dict] = [
    # 1. 1795532625388 (1280x720, 119f @ 27.40fps) — BOTH horizontal gantry head AND vertical right-pole head visible!
    *[
        {
            "video": "1795532625388_213613169602811173_4786259612591525823.mp4",
            "frame_index": fi,
            "timestamp": round(fi / 27.40, 3),
            "heads": [
                {"head_id": "388_H1", "orientation": "horizontal", "groups": ["A", "C"], "gt_bbox": [605, 32, 697, 65], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
                {"head_id": "388_V1", "orientation": "vertical", "groups": ["B", "C"], "gt_bbox": [1069, 215, 1107, 325], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
            ],
        }
        for fi in (10, 59, 104)
    ],
    # 2. 1795532625398 (1280x720, 146f @ 27.67fps) — BOTH horizontal gantry head AND vertical right-pole head visible!
    *[
        {
            "video": "1795532625398_213613169602811173_4786259612591525823.mp4",
            "frame_index": fi,
            "timestamp": round(fi / 27.67, 3),
            "heads": [
                {"head_id": "398_H1", "orientation": "horizontal", "groups": ["A", "C"], "gt_bbox": [603, 44, 690, 77], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
                {"head_id": "398_V1", "orientation": "vertical", "groups": ["B", "C"], "gt_bbox": [1048, 220, 1086, 333], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
            ],
        }
        for fi in (10, 73, 131)
    ],
    # 3. 1795532625410 (1280x720, 133f @ 28.50fps) — Horizontal gantry head visible (left pole [140,315,175,355] is back-facing / occluded).
    *[
        {
            "video": "1795532625410_213613169602811173_4786259612591525823.mp4",
            "frame_index": fi,
            "timestamp": round(fi / 28.50, 3),
            "heads": [
                {"head_id": "410_H1", "orientation": "horizontal", "groups": ["A", "C"], "gt_bbox": [706, 13, 795, 48], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
            ],
        }
        for fi in (10, 66, 118)
    ],
    # 4. 1795532625420 (1280x720, 131f @ 26.94fps) — BOTH horizontal gantry head AND vertical right-pole head visible!
    *[
        {
            "video": "1795532625420_213613169602811173_4786259612591525823.mp4",
            "frame_index": fi,
            "timestamp": round(fi / 26.94, 3),
            "heads": [
                {"head_id": "420_H1", "orientation": "horizontal", "groups": ["A", "C"], "gt_bbox": [608, 49, 697, 82], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
                {"head_id": "420_V1", "orientation": "vertical", "groups": ["B", "C"], "gt_bbox": [1045, 224, 1084, 335], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
            ],
        }
        for fi in (10, 65, 116)
    ],
    # 5. 1795532625428 (1280x720, 104f @ 27.17fps) — Vertical overhead gantry head visible.
    *[
        {
            "video": "1795532625428_213613169602811173_4786259612591525823 - Copy.mp4",
            "frame_index": fi,
            "timestamp": round(fi / 27.17, 3),
            "heads": [
                {"head_id": "428_V1", "orientation": "vertical", "groups": ["B", "C"], "gt_bbox": [575, 0, 616, 98], "aspect_state": "red", "visibility": "clear", "occlusion": "top_edge_touch", "eligible": True},
            ],
        }
        for fi in (10, 52, 89)
    ],
    # 6. Download.mp4 (768x576, 452f @ 29.93fps) — Horizontal overhead head: f20=GREEN, f180=RED, f360=RED.
    {
        "video": "Download.mp4",
        "frame_index": 20,
        "timestamp": round(20 / 29.93, 3),
        "heads": [
            {"head_id": "DL_H1", "orientation": "horizontal", "groups": ["A", "C"], "gt_bbox": [505, 68, 575, 96], "aspect_state": "green", "visibility": "clear", "occlusion": "none", "eligible": True},
        ],
    },
    {
        "video": "Download.mp4",
        "frame_index": 180,
        "timestamp": round(180 / 29.93, 3),
        "heads": [
            {"head_id": "DL_H1", "orientation": "horizontal", "groups": ["A", "C"], "gt_bbox": [505, 68, 575, 96], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
        ],
    },
    {
        "video": "Download.mp4",
        "frame_index": 360,
        "timestamp": round(360 / 29.93, 3),
        "heads": [
            {"head_id": "DL_H1", "orientation": "horizontal", "groups": ["A", "C"], "gt_bbox": [505, 68, 575, 96], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
        ],
    },
    # 7. Clip-12H-019.21-Vuot.mp4 (1572x1080, 358f @ 29.88fps) — Vertical multi-aspect right-pole head (f10=YELLOW, f140/f185=RED + green right arrow).
    {
        "video": "Clip-12H-019.21-Vuot.mp4",
        "frame_index": 10,
        "timestamp": round(10 / 29.88, 3),
        "heads": [
            {"head_id": "12H_V1", "orientation": "vertical", "groups": ["B", "C", "F"], "gt_bbox": [1195, 240, 1278, 408], "aspect_state": "yellow", "visibility": "clear", "occlusion": "none", "eligible": True},
        ],
    },
    {
        "video": "Clip-12H-019.21-Vuot.mp4",
        "frame_index": 140,
        "timestamp": round(140 / 29.88, 3),
        "heads": [
            {"head_id": "12H_V1", "orientation": "vertical", "groups": ["B", "C", "D", "E", "F"], "gt_bbox": [1195, 240, 1278, 408], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
        ],
    },
    {
        "video": "Clip-12H-019.21-Vuot.mp4",
        "frame_index": 185,
        "timestamp": round(185 / 29.88, 3),
        "heads": [
            {"head_id": "12H_V1", "orientation": "vertical", "groups": ["B", "C", "D", "E", "F"], "gt_bbox": [1195, 240, 1278, 408], "aspect_state": "red", "visibility": "clear", "occlusion": "none", "eligible": True},
        ],
    },
]


def evaluate() -> dict:
    loaded = app_mod.load_models()
    sig_model = loaded.signal_detector
    veh_model = loaded.vehicle_detector

    # Cache frames per video
    by_video: dict[str, list[dict]] = {}
    for item in GROUND_TRUTH:
        by_video.setdefault(item["video"], []).append(item)

    overall = {
        "gt_total": 0, "tp_iou30": 0, "tp_iou50": 0, "tp_center": 0,
        "fn_iou30": 0, "fp_raw": 0, "duplicates_raw": 0,
        "cls_correct_raw": 0, "cls_total_matched_raw": 0,
        "cls_correct_post": 0, "cls_total_matched_post": 0,
        "fp_after_post": 0, "duplicates_after_post": 0,
    }
    by_orient = {
        "horizontal": {"gt": 0, "tp_iou30": 0, "tp_iou50": 0, "tp_center": 0, "fn_iou30": 0, "cls_ok_raw": 0, "cls_tot_raw": 0},
        "vertical": {"gt": 0, "tp_iou30": 0, "tp_iou50": 0, "tp_center": 0, "fn_iou30": 0, "cls_ok_raw": 0, "cls_tot_raw": 0},
    }
    by_state = {
        "red": {"gt": 0, "detected": 0, "raw_correct": 0, "post_correct": 0},
        "yellow": {"gt": 0, "detected": 0, "raw_correct": 0, "post_correct": 0},
        "green": {"gt": 0, "detected": 0, "raw_correct": 0, "post_correct": 0},
    }
    detailed_rows = []
    fp_catalog = []

    for vname, entries in by_video.items():
        vp = ROOT / "datasets" / "test_videos" / vname
        cap = cv2.VideoCapture(str(vp))
        for entry in entries:
            fi = entry["frame_index"]
            cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
            ok, frame = cap.read()
            if not ok:
                continue
            res_b = sig_model.predict(source=frame, imgsz=640, conf=0.25, verbose=False, device=loaded.device)[0]
            raw_dets = app_mod.normalize_signal_detections(res_b, frame_index=fi)
            res_a = veh_model.predict(source=frame, imgsz=640, conf=0.35, verbose=False, device=loaded.device)[0]
            veh_dets = app_mod.normalize_result_boxes(res_a, frame_index=fi, class_aliases=app_mod.VEHICLE_CLASS_ALIASES)

            # Layer 2 post-processed (unconfirmed filter: NMS + road-sign + vehicle overlap + top-arch)
            post_dets = app_mod._filter_unconfirmed_signal_detections(
                [d for d in raw_dets if d.class_name in app_mod.SIGNAL_CLASS_STATES],
                veh_dets,
                frame.shape[0],
                signal_roi_confirmed=False,
                signal_roi=None,
                road_roi=None,
                frame=frame,
            )

            gt_heads = [h for h in entry["heads"] if h["eligible"]]
            used_raw = set()
            used_post = set()

            for h in gt_heads:
                overall["gt_total"] += 1
                ori = h["orientation"]
                st = h["aspect_state"]
                by_orient[ori]["gt"] += 1
                by_state[st]["gt"] += 1
                gt_b = h["gt_bbox"]

                # Match against raw YOLO-B
                matches_raw = []
                for idx, d in enumerate(raw_dets):
                    db = [int(round(v)) for v in d.bbox]
                    iv = iou_xyxy(db, gt_b)
                    cin = center_in_box(db, gt_b, pad=10)
                    if iv >= 0.30 or cin:
                        matches_raw.append((iv, cin, idx, d, db))
                matches_raw.sort(key=lambda x: (x[0], x[3].confidence), reverse=True)

                hit_iou30 = False
                hit_iou50 = False
                hit_center = False
                raw_pred_state = None
                post_pred_state = None
                best_iou = 0.0
                dup_cnt = 0

                if matches_raw:
                    best_iou, best_cin, best_idx, best_d, best_db = matches_raw[0]
                    used_raw.add(best_idx)
                    if best_iou >= 0.30:
                        hit_iou30 = True
                        overall["tp_iou30"] += 1
                        by_orient[ori]["tp_iou30"] += 1
                    else:
                        overall["fn_iou30"] += 1
                        by_orient[ori]["fn_iou30"] += 1
                    if best_iou >= 0.50:
                        hit_iou50 = True
                        overall["tp_iou50"] += 1
                        by_orient[ori]["tp_iou50"] += 1
                    if best_iou >= 0.30 or best_cin:
                        hit_center = True
                        overall["tp_center"] += 1
                        by_orient[ori]["tp_center"] += 1
                        by_state[st]["detected"] += 1
                        raw_pred_state = app_mod.SIGNAL_CLASS_STATES.get(best_d.class_name, "unknown")
                        overall["cls_total_matched_raw"] += 1
                        by_orient[ori]["cls_tot_raw"] += 1
                        if raw_pred_state == st:
                            overall["cls_correct_raw"] += 1
                            by_orient[ori]["cls_ok_raw"] += 1
                            by_state[st]["raw_correct"] += 1
                    # Count duplicate raw boxes on the same GT head
                    for extra in matches_raw[1:]:
                        used_raw.add(extra[2])
                        dup_cnt += 1
                        overall["duplicates_raw"] += 1
                else:
                    overall["fn_iou30"] += 1
                    by_orient[ori]["fn_iou30"] += 1

                # Match against Layer 2 post-processed
                matches_post = []
                for idx, d in enumerate(post_dets):
                    db = [int(round(v)) for v in d.bbox]
                    iv = iou_xyxy(db, gt_b)
                    cin = center_in_box(db, gt_b, pad=10)
                    if iv >= 0.30 or cin:
                        matches_post.append((iv, cin, idx, d, db))
                matches_post.sort(key=lambda x: (x[0], x[3].confidence), reverse=True)
                if matches_post:
                    _, _, p_idx, p_d, p_db = matches_post[0]
                    used_post.add(p_idx)
                    post_pred_state = app_mod.SIGNAL_CLASS_STATES.get(p_d.class_name, "unknown")
                    asp = analyze_signal_head_aspects(frame, p_db)
                    if asp.get("multi_aspect") and asp.get("circular") == "red":
                        post_pred_state = "red"
                    overall["cls_total_matched_post"] += 1
                    if post_pred_state == st:
                        overall["cls_correct_post"] += 1
                        by_state[st]["post_correct"] += 1
                    for extra in matches_post[1:]:
                        used_post.add(extra[2])
                        overall["duplicates_after_post"] += 1

                detailed_rows.append({
                    "video": vname[:24],
                    "frame": fi,
                    "head_id": h["head_id"],
                    "orientation": ori,
                    "gt_state": st,
                    "gt_bbox": gt_b,
                    "raw_hit_iou30": hit_iou30,
                    "raw_hit_iou50": hit_iou50,
                    "raw_hit_center": hit_center,
                    "raw_best_iou": round(best_iou, 3),
                    "raw_pred_state": raw_pred_state,
                    "raw_duplicates": dup_cnt,
                    "post_pred_state": post_pred_state,
                    "error_layer": (
                        "none" if (hit_center and post_pred_state == st) else
                        "1_raw_yolob_miss" if not hit_center else
                        "6_post_processing_cls" if (raw_pred_state == st and post_pred_state != st) else
                        "1_raw_yolob_cls_fixed_by_post" if (raw_pred_state != st and post_pred_state == st) else
                        "1_raw_yolob_cls"
                    ),
                })

            # Unmatched raw detections = False Positives
            for idx, d in enumerate(raw_dets):
                if idx not in used_raw:
                    overall["fp_raw"] += 1
                    fp_catalog.append({
                        "layer": "raw_yolob",
                        "video": vname[:24],
                        "frame": fi,
                        "class": app_mod.SIGNAL_CLASS_STATES.get(d.class_name, d.class_name),
                        "conf": round(d.confidence, 3),
                        "bbox": [int(round(v)) for v in d.bbox],
                    })
            for idx, d in enumerate(post_dets):
                if idx not in used_post:
                    overall["fp_after_post"] += 1
                    fp_catalog.append({
                        "layer": "after_unconfirmed_filter",
                        "video": vname[:24],
                        "frame": fi,
                        "class": app_mod.SIGNAL_CLASS_STATES.get(d.class_name, d.class_name),
                        "conf": round(d.confidence, 3),
                        "bbox": [int(round(v)) for v in d.bbox],
                    })
        cap.release()

    def prf(tp: int, fp: int, fn: int) -> dict:
        p = tp / float(tp + fp) if (tp + fp) > 0 else 0.0
        r = tp / float(tp + fn) if (tp + fn) > 0 else 0.0
        f1 = 2 * p * r / (p + r) if (p + r) > 0 else 0.0
        return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4)}

    metrics = {
        "overall_raw_iou30": prf(overall["tp_iou30"], overall["fp_raw"] + overall["duplicates_raw"], overall["fn_iou30"]),
        "overall_raw_center": prf(overall["tp_center"], overall["fp_raw"] + overall["duplicates_raw"], overall["gt_total"] - overall["tp_center"]),
        "raw_cls_accuracy": round(overall["cls_correct_raw"] / max(1, overall["cls_total_matched_raw"]), 4),
        "post_cls_accuracy": round(overall["cls_correct_post"] / max(1, overall["cls_total_matched_post"]), 4),
        "horizontal_recall_iou30": round(by_orient["horizontal"]["tp_iou30"] / max(1, by_orient["horizontal"]["gt"]), 4),
        "horizontal_recall_center": round(by_orient["horizontal"]["tp_center"] / max(1, by_orient["horizontal"]["gt"]), 4),
        "vertical_recall_iou30": round(by_orient["vertical"]["tp_iou30"] / max(1, by_orient["vertical"]["gt"]), 4),
        "vertical_recall_center": round(by_orient["vertical"]["tp_center"] / max(1, by_orient["vertical"]["gt"]), 4),
    }

    report = {
        "gt_frames_evaluated": len(GROUND_TRUTH),
        "overall_counts": overall,
        "metrics": metrics,
        "by_orientation": by_orient,
        "by_state": by_state,
        "fp_catalog": fp_catalog,
        "detailed_rows": detailed_rows,
    }
    (OUT_DIR / "phase3_ground_truth.json").write_text(json.dumps(GROUND_TRUTH, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "phase3_yolob_eval_results.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("=== PHASE 3 YOLO-B COMPLETENESS SUMMARY ===")
    print(json.dumps({"overall_counts": overall, "metrics": metrics, "by_orientation": by_orient, "by_state": by_state}, indent=2))
    print("FP catalog:", json.dumps(fp_catalog, indent=2))


if __name__ == "__main__":
    evaluate()
