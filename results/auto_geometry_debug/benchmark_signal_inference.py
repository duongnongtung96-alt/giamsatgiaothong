from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import psutil

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import app
from source.media_analysis import class_aware_nms, map_tile_box_to_frame, overlapping_tile_windows
from source.violation_engine import SignalStateSmoother

OUT = ROOT / "results" / "auto_geometry_debug"
CONFIDENCE = 0.25
METHODS = ("full_640", "multiscale_640_960_1280", "tiles_2x2_640")


def extract(result, *, tile=None, model_input_size=None, frame_shape=None):
    output = []
    names = getattr(result, "names", {}) or {}
    boxes = getattr(result, "boxes", None)
    if boxes is None:
        return output
    for box in boxes:
        cls_id = int(box.cls[0])
        name = str(names.get(cls_id, cls_id))
        coords = tuple(float(value) for value in box.xyxy[0].tolist())
        if tile is not None:
            coords = map_tile_box_to_frame(coords, tile, model_input_size=model_input_size)
        if frame_shape is not None:
            h, w = frame_shape[:2]
            coords = (max(0.0, min(float(w), coords[0])), max(0.0, min(float(h), coords[1])),
                      max(0.0, min(float(w), coords[2])), max(0.0, min(float(h), coords[3])))
        output.append({"class_id": cls_id, "class_name": name, "bbox": coords, "confidence": float(box.conf[0])})
    return output


def infer(model, frame, mode):
    if mode == "full_640":
        raw = extract(model.predict(source=frame, imgsz=640, conf=CONFIDENCE, verbose=False, device=app.get_runtime_device())[0])
    elif mode == "multiscale_640_960_1280":
        raw = []
        for size in (640, 960, 1280):
            raw.extend(extract(model.predict(source=frame, imgsz=size, conf=CONFIDENCE, verbose=False, device=app.get_runtime_device())[0]))
    else:
        h, w = frame.shape[:2]
        raw = []
        for tile in overlapping_tile_windows(w, h, overlap=.2):
            x1, y1, x2, y2 = tile
            crop = frame[y1:y2, x1:x2]
            raw.extend(extract(
                model.predict(source=crop, imgsz=640, conf=CONFIDENCE, verbose=False, device=app.get_runtime_device())[0],
                tile=tile, frame_shape=frame.shape,
            ))
    return class_aware_nms(raw, iou_threshold=.5)


def path_for(summary):
    return (ROOT / Path(summary["input"])).resolve()


def benchmark_video(summary, model):
    path = path_for(summary)
    signal_roi = summary["context"].get("signal_roi")
    cap = cv2.VideoCapture(str(path))
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    sample_ids = sorted({round(index * (frame_count - 1) / 23) for index in range(min(24, frame_count))})
    indices = {frame_index: slot for slot, frame_index in enumerate(sample_ids)}
    frames: dict[int, np.ndarray] = {}
    results = {method: [] for method in METHODS}
    timings = {method: 0.0 for method in METHODS}
    max_rss = psutil.Process().memory_info().rss
    sampled = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        slot = indices.get(sampled)
        if slot is not None:
            frames[slot] = frame
            for method in METHODS:
                started = time.perf_counter()
                detections = infer(model, frame, method)
                timings[method] += time.perf_counter() - started
                results[method].append({"frame_index": sampled, "detections": detections})
                max_rss = max(max_rss, psutil.Process().memory_info().rss)
        sampled += 1
    cap.release()

    method_metrics = {}
    for method, sampled_outputs in results.items():
        class_counts: dict[str, int] = {}
        frame_with_light = 0
        frame_with_box_in_roi = 0
        outside_roi_boxes = 0
        confidence_values = []
        raw_states = []
        for item in sampled_outputs:
            valid = [det for det in item["detections"] if det["class_name"] in {"red", "green", "yellow"}]
            frame_with_light += bool(valid)
            inside = []
            for det in valid:
                class_counts[det["class_name"]] = class_counts.get(det["class_name"], 0) + 1
                confidence_values.append(det["confidence"])
                x1, y1, x2, y2 = det["bbox"]
                center = ((x1 + x2) / 2, (y1 + y2) / 2)
                if signal_roi and signal_roi[0] <= center[0] <= signal_roi[2] and signal_roi[1] <= center[1] <= signal_roi[3]:
                    inside.append(det)
                else:
                    outside_roi_boxes += 1
            frame_with_box_in_roi += bool(inside)
            unique_states = {det["class_name"] for det in inside}
            raw_states.append(next(iter(unique_states)) if len(unique_states) == 1 else "unknown")
        smoother = SignalStateSmoother(window_size=3, minimum_votes=2)
        stable_states = [smoother.update(state) for state in raw_states]
        method_metrics[method] = {
            "sampled_frames": len(sampled_outputs),
            "frames_with_light_box_global": int(frame_with_light),
            "frames_with_box_inside_baseline_signal_roi": int(frame_with_box_in_roi),
            "stable_signal_state_frames_inside_roi": sum(state != "unknown" for state in stable_states),
            "stable_states": {state: stable_states.count(state) for state in ("red", "green", "yellow", "unknown")},
            "post_nms_detection_count": sum(class_counts.values()),
            "class_counts": class_counts,
            "outside_baseline_signal_roi_detections": outside_roi_boxes,
            "mean_confidence": round(float(np.mean(confidence_values)), 4) if confidence_values else None,
            "inference_seconds": round(timings[method], 3),
            "sampled_frame_fps": round(len(sampled_outputs) / timings[method], 3) if timings[method] else None,
        }

    # Comparison mosaic uses identical source frames and the same confidence threshold.
    chosen_slots = sorted({0, max(0, len(sample_ids)//3), max(0, 2*len(sample_ids)//3), max(0, len(sample_ids)-1)})
    tile_w, tile_h = 384, 216
    sheet = np.zeros((3 * tile_h, len(chosen_slots) * tile_w, 3), dtype=np.uint8)
    colors = {"red": (0, 0, 255), "green": (0, 220, 0), "yellow": (0, 220, 255)}
    for col, slot in enumerate(chosen_slots):
        source = cv2.resize(frames[slot], (tile_w, tile_h))
        frame_index = sample_ids[slot]
        for row, method in enumerate(METHODS):
            image = source.copy()
            dets = results[method][slot]["detections"]
            sx, sy = tile_w / frames[slot].shape[1], tile_h / frames[slot].shape[0]
            for det in dets:
                x1, y1, x2, y2 = det["bbox"]
                coords = (round(x1*sx), round(y1*sy), round(x2*sx), round(y2*sy))
                color = colors.get(det["class_name"], (190, 190, 190))
                cv2.rectangle(image, coords[:2], coords[2:], color, 2)
                label = f"{det['class_name']} {det['confidence']:.2f}"
                cv2.putText(image, label, (coords[0], max(13, coords[1]-3)), cv2.FONT_HERSHEY_SIMPLEX, .35, color, 1)
            cv2.putText(image, f"{method} | frame {frame_index}", (5, 18), cv2.FONT_HERSHEY_SIMPLEX, .39, (255, 255, 255), 1)
            sheet[row*tile_h:(row+1)*tile_h, col*tile_w:(col+1)*tile_w] = image
    sheet_path = OUT / f"{path.stem}_signal_benchmark.jpg"
    cv2.imwrite(str(sheet_path), sheet)
    return {
        "video": summary["input"], "frame_count": frame_count, "sampled_frame_indices": sample_ids,
        "confidence_threshold": CONFIDENCE,
        "signal_roi_used_for_temporal_comparison": signal_roi,
        "methods": method_metrics, "comparison_sheet": str(sheet_path.relative_to(ROOT)),
        "resource_note": "RSS high-water during sampled inference; includes loaded model/process baseline",
        "rss_peak_mb": round(max_rss / (1024 * 1024), 1),
        "precision_note": "No labeled ground truth; counts/confidence and ROI location are descriptive only, not precision/recall.",
    }


def main():
    summaries = json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    vehicle, signal, _, _ = app.load_models()
    reports = [benchmark_video(summary, signal) for summary in summaries]
    report = {"model": app.model_runtime_info()["roles"]["traffic_light_detector"], "methods": list(METHODS), "videos": reports}
    (OUT / "signal_inference_benchmark.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    app.load_models.cache_clear()


if __name__ == "__main__":
    main()
