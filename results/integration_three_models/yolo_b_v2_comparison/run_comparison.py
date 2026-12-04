from __future__ import annotations

import hashlib
import json
import platform
import time
from collections import Counter
from pathlib import Path

import cv2
import torch
import ultralytics
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
SAMPLES = ROOT / "results/integration_three_models/yolo_b_phase3/cctv_samples"
MANIFEST = ROOT / "results/integration_three_models/yolo_b_phase3/cctv_extraction_manifest.json"
CHECKPOINTS = {"YOLO-B V2 runtime": ROOT / "models/yoloB/best.pt"}
CONF = 0.25
IMGSZ = 640


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def names_as_dict(names):
    if isinstance(names, dict):
        return {str(int(k)): str(v) for k, v in names.items()}
    return {str(i): str(v) for i, v in enumerate(names)}


def inspect_architecture(model):
    net = model.model
    layers = getattr(net, "model", [])
    cbams = [i for i, layer in enumerate(layers) if layer.__class__.__name__ == "CBAM"]
    head = layers[-1] if layers else None
    return {
        "yaml_scale": (getattr(net, "yaml", {}) or {}).get("scale"),
        "layer_count": len(layers),
        "cbam_layer_indices": cbams,
        "detect_head": head.__class__.__name__ if head is not None else None,
        "detect_head_nc": getattr(head, "nc", None),
        "detect_head_stride": getattr(getattr(head, "stride", None), "tolist", lambda: None)(),
        "model_stride": getattr(net, "stride", None).tolist() if hasattr(getattr(net, "stride", None), "tolist") else None,
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    records = json.loads(MANIFEST.read_text(encoding="utf-8"))
    images = [ROOT / record["image"].replace("\\", "/") for record in records]
    report = {
        "environment": {
            "python": platform.python_version(),
            "python_executable": str(Path(__import__("sys").executable)),
            "platform": platform.platform(),
            "torch": torch.__version__,
            "ultralytics": ultralytics.__version__,
            "device": "cpu",
            "imgsz": IMGSZ,
            "confidence_threshold": CONF,
        },
        "data": {
            "manifest": str(MANIFEST.relative_to(ROOT)),
            "sample_count": len(records),
            "all_have_ground_truth": False,
            "annotation_statuses": dict(Counter(r.get("annotation_status", "missing") for r in records)),
        },
        "checkpoints": {},
    }
    for label, checkpoint in CHECKPOINTS.items():
        entry = {
            "path": str(checkpoint.relative_to(ROOT)),
            "exists": checkpoint.is_file(),
            "sha256": sha256(checkpoint) if checkpoint.is_file() else None,
            "load_status": "not_attempted",
        }
        report["checkpoints"][label] = entry
        if not checkpoint.is_file():
            entry["load_status"] = "missing"
            continue
        try:
            model = YOLO(str(checkpoint))
            entry["load_status"] = "success"
            entry["class_names"] = names_as_dict(model.names)
            entry["architecture"] = inspect_architecture(model)
            entry["input"] = {"requested_imgsz": IMGSZ, "stride": entry["architecture"]["model_stride"]}
        except Exception as exc:
            entry["load_status"] = "failed"
            entry["load_error"] = f"{type(exc).__name__}: {exc}"
            continue

        per_image = []
        for record, image_path in zip(records, images):
            result_item = {
                "sample_id": record["sample_id"],
                "source": record["video_source"],
                "frame_index": record["frame_index"],
                "timestamp_s": record["timestamp_s"],
                "image": record["image"],
            }
            try:
                started = time.perf_counter()
                result = model.predict(source=str(image_path), imgsz=IMGSZ, conf=CONF, device="cpu", verbose=False)[0]
                elapsed = time.perf_counter() - started
                result_item["elapsed_wall_s"] = elapsed
                result_item["ultralytics_speed_ms"] = getattr(result, "speed", None)
                detections = []
                counts = Counter()
                if result.boxes is not None:
                    for box in result.boxes:
                        cid = int(box.cls.item())
                        name = str(model.names.get(cid, cid)) if isinstance(model.names, dict) else str(model.names[cid])
                        conf = float(box.conf.item())
                        xyxy = [round(float(value), 2) for value in box.xyxy[0].tolist()]
                        counts[name] += 1
                        detections.append({"class_id": cid, "class_name": name, "confidence": round(conf, 6), "bbox_xyxy": xyxy})
                result_item["detections"] = detections
                result_item["count_by_class"] = dict(counts)
                result_item["detection_status"] = "detected" if detections else "no_detection_at_conf_0.25"
                annotated_dir = OUT / label / "annotated"
                annotated_dir.mkdir(parents=True, exist_ok=True)
                annotated_path = annotated_dir / image_path.name
                if not cv2.imwrite(str(annotated_path), result.plot()):
                    result_item["annotated_output_error"] = "cv2.imwrite returned false"
                else:
                    result_item["annotated_output"] = str(annotated_path.relative_to(ROOT))
            except Exception as exc:
                result_item["detection_status"] = "inference_failed"
                result_item["inference_error"] = f"{type(exc).__name__}: {exc}"
            per_image.append(result_item)
        entry["images"] = per_image
        entry["aggregate"] = {
            "image_count": len(per_image),
            "detected_images": sum(i.get("detection_status") == "detected" for i in per_image),
            "no_detection_images": sum(i.get("detection_status") == "no_detection_at_conf_0.25" for i in per_image),
            "inference_failures": sum(i.get("detection_status") == "inference_failed" for i in per_image),
            "detection_count_by_class": dict(Counter(d["class_name"] for i in per_image for d in i.get("detections", []))),
            "mean_wall_s_per_image": (sum(i.get("elapsed_wall_s", 0) for i in per_image if "elapsed_wall_s" in i) / max(1, sum("elapsed_wall_s" in i for i in per_image))),
        }
        del model
    (OUT / "runtime_v2_migration.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"environment": report["environment"], "data": report["data"], "checkpoints": {k: {a: b for a, b in v.items() if a != "images"} for k, v in report["checkpoints"].items()}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
