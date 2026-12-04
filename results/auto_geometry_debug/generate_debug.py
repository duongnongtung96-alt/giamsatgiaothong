from __future__ import annotations

import hashlib
import argparse
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import app
from source.media_analysis import estimate_upload_context
from source.violation_engine import SignalStateSmoother


OUT = ROOT / "results" / "auto_geometry_debug"
MANDATORY = [
    ROOT / "results/video_repair/inputs/cctv_6s_h264.mp4",
    ROOT / "results/video_repair/inputs/real_sky_5s.mp4",
]


def video_candidates() -> list[Path]:
    candidates = list(MANDATORY)
    for folder in (ROOT / "results/video_repair/inputs", ROOT / "uploads"):
        if folder.is_dir():
            candidates.extend(path for path in folder.iterdir() if path.suffix.lower() in {".mp4", ".avi", ".mov", ".mkv"})
    seen: set[str] = set()
    unique: list[Path] = []
    for path in candidates:
        if not path.is_file():
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest not in seen:
            seen.add(digest)
            unique.append(path)
    return unique


def direction(points: list[tuple[int, int]]) -> str:
    if len(points) < 5:
        return "pending"
    dx, dy = points[-1][0] - points[0][0], points[-1][1] - points[0][1]
    if math.hypot(dx, dy) < 20:
        return "pending"
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "down" if dy > 0 else "up"


def color_for_state(state: str) -> tuple[int, int, int]:
    return {"red": (0, 0, 255), "green": (0, 220, 0), "yellow": (0, 220, 255)}.get(state, (170, 170, 170))


def process(path: Path, vehicle_model, signal_model) -> dict:
    context = estimate_upload_context(path, vehicle_model, conf=0.35, imgsz=640, signal_detector=signal_model)
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    debug_scale = min(1.0, 1280.0 / max(width, height))
    debug_width, debug_height = max(1, round(width * debug_scale)), max(1, round(height * debug_scale))
    output = OUT / f"{path.stem}_debug.mp4"
    writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*"mp4v"), fps, (debug_width, debug_height))
    if not cap.isOpened() or not writer.isOpened():
        cap.release()
        writer.release()
        raise RuntimeError(f"Could not open input/output for {path}")

    app.reset_tracking_state(vehicle_model)
    histories: dict[int, list[tuple[int, int]]] = {}
    seen_frames: dict[int, list[int]] = {}
    signal_counts = {"red": 0, "green": 0, "yellow": 0, "unknown": 0}
    state_smoother = SignalStateSmoother(window_size=3, minimum_votes=2)
    selected_indices = {0, max(0, count // 4), max(0, count // 2), max(0, count * 3 // 4), max(0, count - 1)}
    contact_frames: list[tuple[int, np.ndarray]] = []
    horizontal_line_hits: dict[tuple[int, int, int, int], int] = {}
    idx = 0
    start = time.perf_counter()
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if debug_scale < 1.0:
                frame = cv2.resize(frame, (debug_width, debug_height), interpolation=cv2.INTER_AREA)
            frame_h, frame_w = frame.shape[:2]
            overlay = frame.copy()
            if context.vehicle_detection_roi:
                x1, y1, x2, y2 = (round(value * debug_scale) for value in context.vehicle_detection_roi)
                cv2.rectangle(overlay, (x1, y1), (x2, y2), (255, 0, 180), 2)
                cv2.putText(overlay, f"Vehicle ROI estimated, temporal={context.geometry_confidence['vehicle_detection_roi']:.2f}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, .52, (255, 0, 180), 2)
            if context.signal_roi:
                x1, y1, x2, y2 = (round(value * debug_scale) for value in context.signal_roi)
                cv2.rectangle(overlay, (x1, y1), (x2, y2), (255, 180, 0), 2)
                cv2.putText(overlay, f"Signal ROI estimated, temporal={context.geometry_confidence['signal_roi']:.2f}", (10, 47), cv2.FONT_HERSHEY_SIMPLEX, .52, (255, 180, 0), 2)

            # No guessed lane, direction vector, or stop line is drawn.
            cv2.putText(overlay, "Lane ROI: UNKNOWN | direction: UNKNOWN | stop line: UNKNOWN", (10, height - 15), cv2.FONT_HERSHEY_SIMPLEX, .5, (255, 255, 255), 2)

            a_result = vehicle_model.track(source=frame, imgsz=640, conf=.35, verbose=False, persist=True, tracker="bytetrack.yaml", device=app.get_runtime_device())[0]
            names_a = getattr(a_result, "names", {}) or {}
            boxes_a = getattr(a_result, "boxes", None)
            if boxes_a is not None and len(boxes_a):
                xyxy = boxes_a.xyxy.cpu().numpy()
                classes = boxes_a.cls.cpu().numpy().astype(int)
                ids = boxes_a.id.int().cpu().tolist() if boxes_a.id is not None else [None] * len(xyxy)
                for box, class_id, track_id in zip(xyxy, classes, ids):
                    class_name = names_a.get(int(class_id), str(class_id))
                    if class_name not in {"car", "motorcycle", "motorbike", "truck", "bus"}:
                        continue
                    x1, y1, x2, y2 = (int(value) for value in box)
                    center = ((x1 + x2) // 2, y2)
                    roi_scaled = tuple(round(value * debug_scale) for value in context.vehicle_detection_roi) if context.vehicle_detection_roi else None
                    inside = roi_scaled is None or (
                        roi_scaled[0] <= center[0] <= roi_scaled[2]
                        and roi_scaled[1] <= center[1] <= roi_scaled[3]
                    )
                    track_id = int(track_id) if track_id is not None else -1
                    if track_id > 0:
                        histories.setdefault(track_id, []).append(center)
                        seen_frames.setdefault(track_id, []).append(idx)
                    color = (0, 220, 0) if inside else (0, 130, 255)
                    reason = "IN VEHICLE ROI" if inside else "OUTSIDE VEHICLE ROI"
                    label = f"A {class_name} ID={track_id} {direction(histories.get(track_id, []))} {reason}"
                    cv2.rectangle(overlay, (x1, y1), (x2, y2), color, 2)
                    cv2.putText(overlay, label[:90], (x1, max(16, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, .42, color, 1, cv2.LINE_AA)

            b_result = signal_model.predict(source=frame, imgsz=640, conf=.25, verbose=False, device=app.get_runtime_device())[0]
            raw_state = app.detect_signal_state(b_result, signal_roi=context.signal_roi)
            state = state_smoother.update(raw_state)
            signal_counts[state] += 1
            boxes_b = getattr(b_result, "boxes", None)
            if boxes_b is not None and len(boxes_b):
                names_b = getattr(b_result, "names", {}) or {}
                for box in boxes_b:
                    coords = box.xyxy[0].cpu().tolist()
                    class_id = int(box.cls[0])
                    raw_name = names_b.get(class_id, str(class_id))
                    internal = {"red": "red_light", "green": "green_light", "yellow": "yellow_light"}.get(raw_name, raw_name)
                    display = {"red_light": "RED", "green_light": "GREEN", "yellow_light": "YELLOW"}.get(internal, "UNKNOWN")
                    x1, y1, x2, y2 = map(int, coords)
                    cv2.rectangle(overlay, (x1, y1), (x2, y2), color_for_state(display.lower()), 2)
                    cv2.putText(overlay, f"B {display} {float(box.conf[0]):.2f}", (x1, max(16, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, .45, color_for_state(display.lower()), 1)
            cv2.putText(overlay, f"Signal state: {state.upper()} (raw={raw_state.upper()})", (10, 70), cv2.FONT_HERSHEY_SIMPLEX, .6, color_for_state(state), 2)

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 60, 160)
            lines = cv2.HoughLinesP(edges, 1, math.pi / 180, max(35, frame_w // 20), minLineLength=max(30, frame_w // 12), maxLineGap=max(8, frame_w // 80))
            if lines is not None:
                for raw in lines.reshape(-1, 4):
                    x1, y1, x2, y2 = map(int, raw)
                    dx, dy = x2 - x1, y2 - y1
                    if abs(dx) >= frame_w * .12 and abs(dy) <= max(8, abs(dx) * .12):
                        cv2.line(overlay, (x1, y1), (x2, y2), (255, 255, 0), 1, cv2.LINE_AA)
                        key = (round(min(x1, x2) / 20) * 20, round(min(y1, y2) / 12) * 12, round(max(x1, x2) / 20) * 20, round(max(y1, y2) / 12) * 12)
                        horizontal_line_hits[key] = horizontal_line_hits.get(key, 0) + 1
            for candidate in context.stop_line_candidates:
                if (candidate[1] + candidate[3]) / 2 < height * .5:
                    continue
                cx1, cy1, cx2, cy2 = (round(value * debug_scale) for value in candidate)
                cv2.line(overlay, (cx1, cy1), (cx2, cy2), (0, 210, 255), 2, cv2.LINE_AA)
            cv2.putText(overlay, "CYAN: Hough horizontal | YELLOW: recurring road-area candidate, NOT confirmed stop line", (10, 95), cv2.FONT_HERSHEY_SIMPLEX, .40, (255, 255, 0), 1)
            cv2.putText(overlay, f"Frame {idx + 1}/{count} | current processing time {time.perf_counter() - start:.1f}s", (10, 118), cv2.FONT_HERSHEY_SIMPLEX, .43, (255, 255, 255), 1)
            writer.write(overlay)
            if idx in selected_indices:
                contact_frames.append((idx, overlay.copy()))
            idx += 1
    finally:
        cap.release()
        writer.release()
        app.reset_tracking_state(vehicle_model)

    # Contact sheet: representative real frames plus explicit unknown-geometry panel.
    tile_w, tile_h = 640, 360
    sheet = np.zeros((tile_h * 3, tile_w * 2, 3), dtype=np.uint8)
    for slot, (frame_index, image) in enumerate(contact_frames[:5]):
        thumb = cv2.resize(image, (tile_w, tile_h))
        row, col = divmod(slot, 2)
        sheet[row * tile_h:(row + 1) * tile_h, col * tile_w:(col + 1) * tile_w] = thumb
        cv2.putText(sheet, f"Frame {frame_index}", (col * tile_w + 8, row * tile_h + 22), cv2.FONT_HERSHEY_SIMPLEX, .6, (255, 255, 255), 2)
    panel = sheet[tile_h * 2:(tile_h * 3), tile_w:tile_w * 2]
    lines_text = [
        path.name[:48], f"{width}x{height} | {count} frames | {fps:.1f} FPS",
        f"Vehicle ROI: {context.geometry_status['vehicle_detection_roi']} / support {context.geometry_confidence['vehicle_detection_roi']:.2f}",
        f"Signal ROI: {context.geometry_status['signal_roi']} / support {context.geometry_confidence['signal_roi']:.2f}",
        "Lane ROI: UNKNOWN / 0.00", "Direction: UNKNOWN / 0.00", "Stop line: UNKNOWN / 0.00",
        f"Signal state frames: R{signal_counts['red']} G{signal_counts['green']} Y{signal_counts['yellow']} ?{signal_counts['unknown']}",
        f"Track IDs: {len(histories)} | lane-direction clusters not validated",
        f"Recurring road-area line candidates: {len(context.stop_line_candidates)}",
        "No candidate promoted to Stop Line; lane crossing link absent.",
    ]
    for row, text in enumerate(lines_text):
        cv2.putText(panel, text[:52], (10, 35 + row * 29), cv2.FONT_HERSHEY_SIMPLEX, .40, (230, 230, 230), 1, cv2.LINE_AA)
    contact_path = OUT / f"{path.stem}_contact_sheet.jpg"
    cv2.imwrite(str(contact_path), sheet)

    summary = {
        "input": str(path.relative_to(ROOT)), "width": width, "height": height, "debug_width": debug_width, "debug_height": debug_height, "fps": fps,
        "frame_count": count, "processed_frames": idx, "runtime_seconds": round(time.perf_counter() - start, 2),
        "debug_video": str(output.relative_to(ROOT)), "contact_sheet": str(contact_path.relative_to(ROOT)),
        "context": context.as_dict(), "signal_state_frames": signal_counts,
        "track_ids": len(histories),
        "track_directions": {str(track_id): direction(points) for track_id, points in histories.items()},
        "track_observation_counts": {str(track_id): len(points) for track_id, points in histories.items()},
        "hough_horizontal_candidates": sorted(horizontal_line_hits.items(), key=lambda item: item[1], reverse=True)[:15],
        "violation_events": "not evaluated or persisted by diagnostic harness",
    }
    (OUT / f"{path.stem}_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    parser = argparse.ArgumentParser()
    parser.add_argument("videos", nargs="*", help="Optional video paths (relative to the project or absolute)")
    args = parser.parse_args()
    vehicle, signal, _, _ = app.load_models()
    paths = [Path(value).resolve() for value in args.videos] if args.videos else video_candidates()
    summaries = [process(path, vehicle, signal) for path in paths]
    (OUT / "index.json").write_text(json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summaries, ensure_ascii=False, indent=2))
    app.load_models.cache_clear()


if __name__ == "__main__":
    main()
