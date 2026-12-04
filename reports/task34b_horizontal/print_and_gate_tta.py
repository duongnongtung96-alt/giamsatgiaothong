"""Print full Task 34B metrics table and test precision-gated blind Rot90 CW TTA (conf >= 0.50, w/h >= 1.5)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "reports" / "task34b_horizontal"))

import app as app_mod  # noqa: E402
import run_task34b_experiments as exp  # noqa: E402
from source.signal_aspects import suppress_overlapping_signal_detections  # noqa: E402


def main() -> None:
    d = json.loads((exp.OUT_DIR / "task34b_experiments_summary.json").read_text(encoding="utf-8"))
    print("=== FULL METRICS TABLE ===")
    for name, r in d["experiments"].items():
        print(
            f"{name:28s} | H30={r['h_recall_iou30']*100:5.1f}% H50={r['h_recall_iou50']*100:5.1f}% Hc={r['h_recall_center']*100:5.1f}% "
            f"| V30={r['v_recall_iou30']*100:5.1f}% Vc={r['v_recall_center']*100:5.1f}% "
            f"| P_raw={r['precision_raw_center']*100:5.1f}% P_post={r['precision_post_iou30']*100:5.1f}% F1_post={r['f1_post_iou30']:.3f} "
            f"| cls={r['cls_acc_post']*100:5.1f}% | fp_r={r['fp_raw']:2d} fp_p={r['fp_post']:2d} | {r['latency_ms']:5.1f}ms"
        )

    # Test precision-gated blind TTA: Original 640 (conf=0.25) + Upper-Band Rot90 CW (conf >= 0.50, w/h >= 1.50, y2 <= 0.35*H)
    gt_entries = json.loads(exp.GT_PATH.read_text(encoding="utf-8"))
    loaded = app_mod.load_models()
    frames_by_key, vehs_by_key = {}, {}
    by_vid = {}
    for e in gt_entries:
        by_vid.setdefault(e["video"], []).append(e)
    for vname, entries in by_vid.items():
        cap = cv2.VideoCapture(str(ROOT / "datasets" / "test_videos" / vname))
        for e in entries:
            cap.set(cv2.CAP_PROP_POS_FRAMES, e["frame_index"])
            ok, fr = cap.read()
            if ok:
                k = (vname, e["frame_index"])
                frames_by_key[k] = fr
                res_a = loaded.vehicle_detector.predict(source=fr, imgsz=640, conf=0.35, verbose=False, device=loaded.device)[0]
                vehs_by_key[k] = app_mod.normalize_result_boxes(res_a, frame_index=e["frame_index"], class_aliases=app_mod.VEHICLE_CLASS_ALIASES)
        cap.release()

    gated_results = {}
    for rot_conf in (0.45, 0.50, 0.55):
        preds, lats = {}, []
        for e in gt_entries:
            k = (e["video"], e["frame_index"])
            fr = frames_by_key[k]
            t0 = time.perf_counter()
            orig_d = exp.predict_raw(loaded.signal_detector, loaded.device, fr, imgsz=640, conf=0.25, fi=e["frame_index"])
            rot_d = [
                det for det in exp.detect_upper_band_rotated(
                    loaded.signal_detector, loaded.device, fr,
                    rotate_code=cv2.ROTATE_90_CLOCKWISE, imgsz=640, conf=rot_conf, fi=e["frame_index"],
                )
                if (det.bbox[2] - det.bbox[0]) >= (det.bbox[3] - det.bbox[1]) * 1.50
                and det.bbox[3] <= fr.shape[0] * 0.35
            ]
            preds[k] = suppress_overlapping_signal_detections(orig_d + rot_d, iou_threshold=0.35, ios_threshold=0.60)
            lats.append((time.perf_counter() - t0) * 1000.0)
        res = exp.evaluate_predictions(gt_entries, preds, frames_by_key, vehs_by_key, lats)
        key_name = f"D3_Gated_TTA_Rot90_c{int(rot_conf*100)}"
        gated_results[key_name] = res
        print(
            f"{key_name:28s} | H30={res['h_recall_iou30']*100:5.1f}% H50={res['h_recall_iou50']*100:5.1f}% Hc={res['h_recall_center']*100:5.1f}% "
            f"| V30={res['v_recall_iou30']*100:5.1f}% Vc={res['v_recall_center']*100:5.1f}% "
            f"| P_raw={res['precision_raw_center']*100:5.1f}% P_post={res['precision_post_iou30']*100:5.1f}% F1_post={res['f1_post_iou30']:.3f} "
            f"| cls={res['cls_acc_post']*100:5.1f}% | fp_r={res['fp_raw']:2d} fp_p={res['fp_post']:2d} | {res['latency_ms']:5.1f}ms"
        )
    (exp.OUT_DIR / "task34b_gated_tta.json").write_text(json.dumps(gated_results, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
