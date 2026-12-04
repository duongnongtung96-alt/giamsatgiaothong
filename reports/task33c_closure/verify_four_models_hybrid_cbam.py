from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as traffic_app
from source.media_analysis import estimate_upload_context

OUT_DIR = ROOT / "reports" / "task33c_closure"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def sha256_prefix(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16].upper()


def inspect_yolo_model(name: str, ckpt_path: Path, model_obj) -> dict:
    cbam_layers = []
    for idx, mod in enumerate(getattr(model_obj.model, "model", [])):
        cls_name = type(mod).__name__
        if "cbam" in cls_name.lower():
            cbam_layers.append({"layer_index": idx, "class_name": cls_name})
    total_params = sum(p.numel() for p in model_obj.model.parameters())
    return {
        "model_key": name,
        "checkpoint": str(ckpt_path.relative_to(ROOT)),
        "size_mb": round(ckpt_path.stat().st_size / (1024 * 1024), 2),
        "sha256_16": sha256_prefix(ckpt_path),
        "task": getattr(model_obj, "task", "unknown"),
        "names": dict(getattr(model_obj, "names", {})),
        "cbam_layers": cbam_layers,
        "has_cbam": len(cbam_layers) > 0,
        "total_params": int(total_params),
        "num_top_modules": len(getattr(model_obj.model, "model", [])),
    }


def main() -> None:
    loaded = traffic_app.load_models()
    device = loaded.device

    models_audit = {
        "YOLO-A": inspect_yolo_model("vehicle_detector", traffic_app.MODEL_A_PATH, loaded.vehicle_detector),
        "YOLO-B": inspect_yolo_model("signal_detector", traffic_app.MODEL_B_PATH, loaded.signal_detector),
        "YOLO-C": inspect_yolo_model("plate_detector", traffic_app.MODEL_C_PATH, loaded.plate_detector),
        "YOLO-D": inspect_yolo_model("stop_line_detector", traffic_app.MODEL_D_PATH, loaded.stop_line_detector)
        if loaded.stop_line_detector is not None
        else {"loaded": False, "checkpoint": str(traffic_app.MODEL_D_PATH)},
    }

    # Live inference check across all 6 official videos (sample mid-frame + full estimate_upload_context for YOLO-D!)
    videos = sorted((ROOT / "datasets" / "test_videos").glob("*.mp4"))
    live_inference = []
    for vpath in videos:
        cap = cv2.VideoCapture(str(vpath))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        target_f = min(max(0, total_frames // 2), max(0, total_frames - 1))
        cap.set(cv2.CAP_PROP_POS_FRAMES, target_f)
        ok, frame = cap.read()
        cap.release()
        if not ok or frame is None:
            continue

        ra = loaded.vehicle_detector.predict(source=frame, imgsz=640, conf=0.35, verbose=False, device=device)[0]
        rb = loaded.signal_detector.predict(source=frame, imgsz=640, conf=0.25, verbose=False, device=device)[0]
        rc = loaded.plate_detector.predict(source=frame, imgsz=640, conf=0.18, verbose=False, device=device)[0]

        d_boxes = 0
        d_masks = 0
        d_max_conf = 0.0
        if loaded.stop_line_detector is not None:
            rd = loaded.stop_line_detector.predict(source=frame, imgsz=640, conf=0.15, verbose=False, device=device)[0]
            boxes_obj = getattr(rd, "boxes", None)
            masks_obj = getattr(rd, "masks", None)
            d_boxes = len(boxes_obj) if boxes_obj is not None else 0
            d_masks = len(masks_obj.data) if (masks_obj is not None and getattr(masks_obj, "data", None) is not None) else 0
            if boxes_obj is not None and len(boxes_obj) > 0:
                d_max_conf = round(max(float(b.conf[0]) for b in boxes_obj), 4)

        # Also run estimate_upload_context to verify actual YOLO-D stop-line geometry integration!
        ctx = estimate_upload_context(
            vpath,
            vehicle_detector=loaded.vehicle_detector,
            signal_detector=loaded.signal_detector,
            stop_line_detector=loaded.stop_line_detector,
            conf=0.35,
            imgsz=640,
        )
        ctx_dict = ctx.to_dict() if hasattr(ctx, "to_dict") else {}
        sl_bd = ctx_dict.get("stop_line_breakdown") or {}
        live_inference.append({
            "video": vpath.name,
            "sample_frame": target_f,
            "yoloA_detections": len(getattr(ra, "boxes", []) or []),
            "yoloB_detections": len(getattr(rb, "boxes", []) or []),
            "yoloC_fullframe_detections": len(getattr(rc, "boxes", []) or []),
            "yoloD_sample_boxes": d_boxes,
            "yoloD_sample_masks": d_masks,
            "yoloD_sample_max_conf": d_max_conf,
            "context_geometry_decision": ctx_dict.get("geometry_decision") or getattr(ctx, "geometry_decision", None),
            "context_is_violation_ready": bool(ctx_dict.get("is_violation_ready", getattr(ctx, "is_violation_ready", False))),
            "context_stop_line_endpoints": ctx_dict.get("stop_line") or getattr(ctx, "stop_line", None),
            "active_stop_line_source": sl_bd.get("active_source"),
            "yolo_d_enabled": sl_bd.get("yolo_d_enabled"),
            "yolo_d_confidence": sl_bd.get("yolo_d_confidence"),
            "yolo_d_status": sl_bd.get("yolo_d_status"),
            "yolo_d_rejection_reasons": sl_bd.get("yolo_d_rejection_reasons"),
        })

    out = {
        "architecture": "Hybrid YOLO11n + CBAM (4 Models: YOLO-A, YOLO-B, YOLO-C, YOLO-D)",
        "models_audit": models_audit,
        "live_inference_6_videos": live_inference,
    }
    out_path = OUT_DIR / "four_models_audit.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
