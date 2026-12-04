"""Phase 3 YOLO-B diagnosis and CCTV annotation queue.

This script is intentionally independent from app.py and the production DB.
It reads the unchanged YOLO-B checkpoint, extracts de-duplicated frames from
explicitly selected local videos, and writes only diagnostic artifacts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from ultralytics import YOLO


CLASS_NAMES = {0: "green", 1: "red", 2: "yellow"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def frame_signature(frame: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (32, 18), interpolation=cv2.INTER_AREA).astype(np.float32)
    small -= float(small.mean())
    norm = float(np.linalg.norm(small))
    return small / norm if norm else small


def distinct_frame_indices(total: int, target: int) -> list[int]:
    if total <= 0:
        return []
    if target <= 1:
        return [0]
    values = np.linspace(0, total - 1, target)
    return sorted({int(round(value)) for value in values})


def read_frame(cap: cv2.VideoCapture, index: int) -> np.ndarray | None:
    cap.set(cv2.CAP_PROP_POS_FRAMES, index)
    ok, frame = cap.read()
    return frame if ok and frame is not None else None


def save_jpeg(path: Path, image: np.ndarray) -> None:
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise RuntimeError(f"Could not encode {path}")
    path.write_bytes(encoded.tobytes())


def video_metadata(root: Path, path: Path) -> dict[str, Any]:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        cap.release()
        return {"path": str(path.relative_to(root)), "opened": False}
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()
    return {
        "path": str(path.relative_to(root)),
        "opened": True,
        "fps": fps,
        "frames": frames,
        "width": width,
        "height": height,
        "duration_s": frames / fps if fps else 0.0,
        "sha256": sha256(path),
        "bytes": path.stat().st_size,
    }


def choose_frames(root: Path, video: Path, output_dir: Path, target: int) -> list[dict[str, Any]]:
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        cap.release()
        return []
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    video_id = hashlib.sha1(str(video.relative_to(root)).encode("utf-8")).hexdigest()[:10]
    selected: list[tuple[int, np.ndarray, np.ndarray]] = []
    # Candidate positions are spread over the full clip. A normalized image
    # distance prevents saving a run of almost identical neighboring frames.
    for index in distinct_frame_indices(total, target):
        frame = read_frame(cap, index)
        if frame is None:
            continue
        signature = frame_signature(frame)
        if any(float(np.mean(np.abs(signature - previous))) < 0.0005 for _, _, previous in selected):
            continue
        selected.append((index, frame, signature))
        if len(selected) >= target:
            break
    cap.release()

    records: list[dict[str, Any]] = []
    for ordinal, (index, frame, _) in enumerate(selected, start=1):
        timestamp_s = index / fps if fps else 0.0
        filename = f"{video_id}_{ordinal:02d}_frame_{index:06d}_t_{timestamp_s:08.3f}.jpg"
        destination = output_dir / filename
        save_jpeg(destination, frame)
        records.append(
            {
                "sample_id": f"{video_id}_{ordinal:02d}",
                "image": str(destination.relative_to(root)),
                "video_source": str(video.relative_to(root)),
                "video_sha256": sha256(video),
                "frame_index": index,
                "timestamp_s": round(timestamp_s, 6),
                "width": int(frame.shape[1]),
                "height": int(frame.shape[0]),
                "annotation_status": "NEEDS_HUMAN_LABEL",
                "class_id": "",
                "class_name": "",
                "human_observation": "",
            }
        )
    return records


def draw_detections(image: np.ndarray, detections: list[dict[str, Any]]) -> np.ndarray:
    output = image.copy()
    for detection in detections:
        x1, y1, x2, y2 = [int(round(value)) for value in detection["bbox_xyxy"]]
        label = f"{detection['class_name']} {detection['confidence']:.3f}"
        cv2.rectangle(output, (x1, y1), (x2, y2), (0, 165, 255), 3)
        cv2.putText(output, label, (x1, max(25, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 165, 255), 2, cv2.LINE_AA)
    return output


def run_inference(root: Path, records: list[dict[str, Any]], checkpoint: Path, output_dir: Path) -> dict[str, Any]:
    model = YOLO(str(checkpoint))
    image_paths = [root / record["image"] for record in records]
    detections: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    all_annotated = output_dir / "annotated_conf_0.001"
    reliable_annotated = output_dir / "annotated_conf_0.25"
    all_annotated.mkdir(parents=True, exist_ok=True)
    reliable_annotated.mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    results = model.predict(image_paths, imgsz=640, conf=0.001, device="cpu", verbose=False, stream=False)
    elapsed = time.perf_counter() - started
    for record, result in zip(records, results):
        image = cv2.imread(str(root / record["image"]))
        frame_detections: list[dict[str, Any]] = []
        if result.boxes is not None:
            xyxy = result.boxes.xyxy.cpu().numpy()
            confs = result.boxes.conf.cpu().numpy()
            classes = result.boxes.cls.cpu().numpy().astype(int)
            for bbox, confidence, class_id in zip(xyxy, confs, classes):
                item = {
                    "sample_id": record["sample_id"],
                    "image": record["image"],
                    "video_source": record["video_source"],
                    "frame_index": record["frame_index"],
                    "timestamp_s": record["timestamp_s"],
                    "class_id": int(class_id),
                    "class_name": CLASS_NAMES.get(int(class_id), f"class_{class_id}"),
                    "confidence": float(confidence),
                    "reliable_at_0_25": bool(float(confidence) >= 0.25),
                    "bbox_xyxy": [float(value) for value in bbox],
                    "bbox_width": float(bbox[2] - bbox[0]),
                    "bbox_height": float(bbox[3] - bbox[1]),
                    "bbox_area_fraction": float((bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) / (record["width"] * record["height"])),
                }
                frame_detections.append(item)
                detections.append(item)
        weak_image = draw_detections(image, frame_detections)
        reliable = [item for item in frame_detections if item["reliable_at_0_25"]]
        reliable_image = draw_detections(image, reliable)
        output_name = Path(record["image"]).name
        save_jpeg(all_annotated / output_name, weak_image)
        save_jpeg(reliable_annotated / output_name, reliable_image)
        summaries.append(
            {
                **{key: record[key] for key in ("sample_id", "image", "video_source", "frame_index", "timestamp_s")},
                "detections_at_0.001": len(frame_detections),
                "reliable_detections_at_0.25": len(reliable),
                "max_confidence": max((item["confidence"] for item in frame_detections), default=0.0),
                "note": "No ground truth label; inference is diagnostic only",
            }
        )
    return {
        "checkpoint": str(checkpoint.relative_to(root)),
        "checkpoint_sha256": sha256(checkpoint),
        "imgsz": 640,
        "conf": 0.001,
        "reliable_conf": 0.25,
        "elapsed_s": elapsed,
        "images_per_second": len(records) / elapsed if elapsed else 0.0,
        "detections": detections,
        "frame_summaries": summaries,
    }


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def make_contact_sheet(root: Path, records: list[dict[str, Any]], image_dir: Path, destination: Path) -> None:
    if not records:
        return
    columns = 4
    tile_width, tile_height = 480, 300
    rows = math.ceil(len(records) / columns)
    sheet = np.full((rows * tile_height, columns * tile_width, 3), 245, dtype=np.uint8)
    for index, record in enumerate(records):
        image = cv2.imread(str(image_dir / Path(record["image"]).name))
        if image is None:
            continue
        image = cv2.resize(image, (tile_width, tile_height - 34), interpolation=cv2.INTER_AREA)
        x = (index % columns) * tile_width
        y = (index // columns) * tile_height
        sheet[y : y + tile_height - 34, x : x + tile_width] = image
        label = f"{record['sample_id']}  f={record['frame_index']}  t={record['timestamp_s']:.2f}s"
        source = Path(record["video_source"]).name[:48]
        cv2.putText(sheet, label, (x + 5, y + tile_height - 21), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (20, 20, 20), 1, cv2.LINE_AA)
        cv2.putText(sheet, source, (x + 5, y + tile_height - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (50, 50, 50), 1, cv2.LINE_AA)
    save_jpeg(destination, sheet)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--checkpoint", type=Path, default=Path("models/yoloB/best.pt"))
    parser.add_argument("--target-per-video", type=int, default=12)
    args = parser.parse_args()
    root = args.root.resolve()
    checkpoint = (root / args.checkpoint).resolve() if not args.checkpoint.is_absolute() else args.checkpoint.resolve()
    output_dir = root / "results/integration_three_models/yolo_b_phase3"
    samples_dir = output_dir / "cctv_samples"
    output_dir.mkdir(parents=True, exist_ok=True)
    samples_dir.mkdir(parents=True, exist_ok=True)

    # Explicit inputs only. Aliased copies in uploads/results are not sampled.
    sources = [
        root / "datasets/test_videos/test_traffic.mp4",
        root / "uploads/03f9a57f860c4a179c6def130c5f275b_videoTest (1).mp4",
    ]
    sources = [source for source in sources if source.exists()]
    inventory = [video_metadata(root, source) for source in sources]
    all_records: list[dict[str, Any]] = []
    for source in sources:
        all_records.extend(choose_frames(root, source, samples_dir, args.target_per_video))

    with (output_dir / "video_inventory.json").open("w", encoding="utf-8") as handle:
        json.dump(inventory, handle, ensure_ascii=True, indent=2)
    with (output_dir / "cctv_extraction_manifest.json").open("w", encoding="utf-8") as handle:
        json.dump(all_records, handle, ensure_ascii=True, indent=2)
    make_contact_sheet(root, all_records, samples_dir, output_dir / "cctv_input_contact_sheet.jpg")
    write_csv(output_dir / "cctv_extraction_manifest.csv", all_records, list(all_records[0].keys()) if all_records else ["sample_id"])
    write_csv(
        output_dir / "needs_human_label.csv",
        all_records,
        ["sample_id", "image", "video_source", "video_sha256", "frame_index", "timestamp_s", "width", "height", "annotation_status", "class_id", "class_name", "human_observation"],
    )

    inference = run_inference(root, all_records, checkpoint, output_dir) if all_records else {"detections": [], "frame_summaries": []}
    with (output_dir / "yolo_b_cctv_detection_results.json").open("w", encoding="utf-8") as handle:
        json.dump(inference, handle, ensure_ascii=True, indent=2)
    make_contact_sheet(root, all_records, output_dir / "annotated_conf_0.001", output_dir / "cctv_annotated_conf_0.001_contact_sheet.jpg")
    make_contact_sheet(root, all_records, output_dir / "annotated_conf_0.25", output_dir / "cctv_annotated_conf_0.25_contact_sheet.jpg")
    write_csv(
        output_dir / "yolo_b_cctv_frame_summary.csv",
        inference["frame_summaries"],
        ["sample_id", "image", "video_source", "frame_index", "timestamp_s", "detections_at_0.001", "reliable_detections_at_0.25", "max_confidence", "note"],
    )
    write_csv(
        output_dir / "yolo_b_cctv_detections.csv",
        inference["detections"],
        ["sample_id", "image", "video_source", "frame_index", "timestamp_s", "class_id", "class_name", "confidence", "reliable_at_0_25", "bbox_xyxy", "bbox_width", "bbox_height", "bbox_area_fraction"],
    )

    summary = {
        "phase": "3",
        "labeled_ground_truth_used": False,
        "evaluation_note": "This diagnostic extraction is not a labeled accuracy evaluation.",
        "sources": inventory,
        "extracted_samples": len(all_records),
        "all_samples_need_human_label": True,
        "checkpoint": str(checkpoint.relative_to(root)),
        "checkpoint_sha256": sha256(checkpoint),
        "class_mapping": CLASS_NAMES,
        "train_val_split_status": "NOT ASSIGNED: only two local sources and no verified labels; split by source must be decided after annotation.",
        "inference": {key: inference[key] for key in ("imgsz", "conf", "reliable_conf", "elapsed_s", "images_per_second") if key in inference},
    }
    with (output_dir / "phase3_summary.json").open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=True, indent=2)
    print(json.dumps(summary, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
