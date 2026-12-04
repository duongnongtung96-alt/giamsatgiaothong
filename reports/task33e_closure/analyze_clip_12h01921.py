from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as traffic_app
from source.media_analysis import estimate_upload_context

OUT_DIR = ROOT / "reports" / "task33e_closure"
FRAMES_DIR = OUT_DIR / "frames"
PLATES_DIR = OUT_DIR / "plates"
FRAMES_DIR.mkdir(parents=True, exist_ok=True)
PLATES_DIR.mkdir(parents=True, exist_ok=True)

VIDEO_PATH = ROOT / "datasets" / "test_videos" / "Clip-12H-019.21-Vuot.mp4"


def imwrite_u(path: Path, img: np.ndarray) -> None:
    ok, enc = cv2.imencode(path.suffix or ".png", img)
    if ok:
        path.write_bytes(enc.tobytes())


def main() -> None:
    assert VIDEO_PATH.exists(), f"Missing video: {VIDEO_PATH}"
    loaded = traffic_app.load_models()
    device = loaded.device
    model_a = loaded.vehicle_detector
    model_b = loaded.signal_detector
    model_c = loaded.plate_detector
    model_d = loaded.stop_line_detector

    cap = cv2.VideoCapture(str(VIDEO_PATH))
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 29.88)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    vw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    vh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

    # Spatial clusters for YOLO-B detections (grid 40px)
    sig_clusters: dict[tuple[int, int, str], dict] = {}
    car_timeline = []
    yolo_d_hits = []
    plate_hits = []

    key_frame_indices = {0, 90, 145, 155, 165, 175, 185, 195, 210, 225, 260, 320}
    fidx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t_sec = round(fidx / fps, 3)

        # Run YOLO-A every 2 frames (and every frame in 140..230)
        run_a = (140 <= fidx <= 230) or (fidx % 3 == 0)
        # Run YOLO-B every 3 frames (and every 2 frames in 140..230)
        run_b = (140 <= fidx <= 230 and fidx % 2 == 0) or (fidx % 6 == 0)
        # Run YOLO-D every 15 frames
        run_d = (fidx % 15 == 0)

        a_boxes_out = []
        if run_a:
            ra = model_a.predict(source=frame, imgsz=640, conf=0.30, verbose=False, device=device)[0]
            for box in getattr(ra, "boxes", []) or []:
                cls_name = model_a.names.get(int(box.cls[0]), "")
                conf = round(float(box.conf[0]), 4)
                x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
                w, h = x2 - x1, y2 - y1
                cx, cy = round(0.5 * (x1 + x2), 1), y2
                a_boxes_out.append({"cls": cls_name, "conf": conf, "bbox": [x1, y1, x2, y2], "w": w, "h": h, "cp": [cx, cy]})
                # Check YOLO-C on large cars (>= 120px wide) during 140..225
                if cls_name == "car" and w >= 120 and 140 <= fidx <= 225 and fidx % 2 == 0:
                    vcrop = frame[max(0, y1):min(vh, y2), max(0, x1):min(vw, x2)]
                    if vcrop.size > 0:
                        _, pconf, pcrop, pbbox = traffic_app.detect_plate_crop_with_bbox(vcrop, model_c, device)
                        if pcrop is not None and pcrop.size > 0 and pbbox is not None:
                            rx1, ry1, rx2, ry2 = pbbox
                            rw, rh = rx2 - rx1, ry2 - ry1
                            ph, pw = pcrop.shape[:2]
                            # Save top candidates around 5.0..6.5s
                            plate_hits.append({
                                "frame": fidx,
                                "t_sec": t_sec,
                                "car_bbox": [x1, y1, x2, y2],
                                "car_size": [w, h],
                                "raw_plate_wh": [rw, rh],
                                "padded_plate_wh": [pw, ph],
                                "plate_bbox_local": [rx1, ry1, rx2, ry2],
                                "plate_conf": round(float(pconf), 4),
                                "crop": pcrop,
                            })
            if a_boxes_out and (fidx % 5 == 0 or (145 <= fidx <= 225 and fidx % 3 == 0)):
                car_timeline.append({"frame": fidx, "t_sec": t_sec, "vehicles": a_boxes_out})

        b_boxes_out = []
        if run_b:
            rb = model_b.predict(source=frame, imgsz=640, conf=0.18, verbose=False, device=device)[0]
            for box in getattr(rb, "boxes", []) or []:
                cls_name = model_b.names.get(int(box.cls[0]), "")
                conf = round(float(box.conf[0]), 4)
                x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
                b_boxes_out.append({"cls": cls_name, "conf": conf, "bbox": [x1, y1, x2, y2]})
                key = (int((x1 + x2) / 2 // 50) * 50, int((y1 + y2) / 2 // 50) * 50, cls_name)
                cl = sig_clusters.setdefault(key, {"count": 0, "max_conf": 0.0, "sample_bbox": [x1, y1, x2, y2], "first_f": fidx, "last_f": fidx})
                cl["count"] += 1
                cl["last_f"] = fidx
                if conf > cl["max_conf"]:
                    cl["max_conf"] = conf
                    cl["sample_bbox"] = [x1, y1, x2, y2]

        if run_d and model_d is not None:
            rd = model_d.predict(source=frame, imgsz=640, conf=0.05, verbose=False, device=device)[0]
            d_boxes = getattr(rd, "boxes", None)
            d_masks = getattr(rd, "masks", None)
            if d_boxes is not None and len(d_boxes) > 0:
                items = []
                for bi in range(len(d_boxes)):
                    bx = [int(round(v)) for v in d_boxes.xyxy[bi].tolist()]
                    items.append({"conf": round(float(d_boxes.conf[bi]), 4), "bbox": bx})
                yolo_d_hits.append({
                    "frame": fidx,
                    "t_sec": t_sec,
                    "num_boxes": len(d_boxes),
                    "num_masks": len(d_masks.data) if (d_masks is not None and d_masks.data is not None) else 0,
                    "boxes": items,
                })

        # Save annotated key frames for visual inspection
        if fidx in key_frame_indices:
            vis = frame.copy()
            for v in a_boxes_out:
                x1, y1, x2, y2 = v["bbox"]
                cv2.rectangle(vis, (x1, y1), (x2, y2), (255, 200, 0), 2)
                cv2.putText(vis, f"{v['cls']} {v['conf']:.2f}", (x1, max(18, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 200, 0), 2)
            for s in b_boxes_out:
                x1, y1, x2, y2 = s["bbox"]
                col = (0, 0, 255) if s["cls"] == "red" else ((0, 255, 0) if s["cls"] == "green" else (0, 255, 255))
                cv2.rectangle(vis, (x1, y1), (x2, y2), col, 2)
                cv2.putText(vis, f"{s['cls']} {s['conf']:.2f}", (x1, max(18, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)
            # Resize 50% for quick inspection
            vis_small = cv2.resize(vis, (vw // 2, vh // 2))
            imwrite_u(FRAMES_DIR / f"frame_{fidx:03d}_{t_sec:.2f}s.jpg", vis_small)

        fidx += 1
    cap.release()

    # Save top 10 largest raw plate crops and test current OCR on top 5
    plate_hits.sort(key=lambda item: (item["raw_plate_wh"][0] * item["raw_plate_wh"][1], item["plate_conf"]), reverse=True)
    top_plates = []
    for rank, item in enumerate(plate_hits[:10]):
        pfile = PLATES_DIR / f"rank{rank}_f{item['frame']:03d}_{item['t_sec']:.2f}s_raw{item['raw_plate_wh'][0]}x{item['raw_plate_wh'][1]}.png"
        imwrite_u(pfile, item["crop"])
        ocr_out = None
        if rank < 6:
            ocr_out = traffic_app.ocr_plate_details(item["crop"], vehicle_type="car")
        top_plates.append({
            "rank": rank,
            "frame": item["frame"],
            "t_sec": item["t_sec"],
            "car_bbox": item["car_bbox"],
            "car_size": item["car_size"],
            "raw_plate_wh": item["raw_plate_wh"],
            "padded_plate_wh": item["padded_plate_wh"],
            "plate_bbox_local": item["plate_bbox_local"],
            "plate_conf": item["plate_conf"],
            "crop_file": str(pfile.relative_to(ROOT)),
            "ocr": ocr_out,
        })

    # Run current estimate_upload_context() to inspect AutoGeometry
    ctx = estimate_upload_context(
        VIDEO_PATH,
        vehicle_detector=model_a,
        signal_detector=model_b,
        stop_line_detector=model_d,
        conf=0.35,
        imgsz=640,
    )
    ctx_dict = ctx.to_dict() if hasattr(ctx, "to_dict") else {}

    clusters_list = [
        {"grid_x": k[0], "grid_y": k[1], "cls": k[2], **v}
        for k, v in sorted(sig_clusters.items(), key=lambda kv: kv[1]["count"], reverse=True)
    ]

    report = {
        "video": {
            "path": str(VIDEO_PATH),
            "resolution": [vw, vh],
            "fps": round(fps, 3),
            "total_frames": total_frames,
            "duration_s": round(total_frames / fps, 2) if fps > 0 else 0.0,
        },
        "yolo_b_spatial_clusters": clusters_list,
        "yolo_d_hits": yolo_d_hits,
        "auto_geometry_context": {
            "geometry_decision": getattr(ctx, "geometry_decision", None),
            "is_violation_ready": bool(getattr(ctx, "is_violation_ready", False)),
            "stop_line": getattr(ctx, "stop_line", None),
            "traffic_light_roi": getattr(ctx, "traffic_light_roi", None),
            "lane_roi": getattr(ctx, "lane_roi", None),
            "direction": getattr(ctx, "direction", None),
            "notes": getattr(ctx, "notes", None),
        },
        "plate_hits_total": len(plate_hits),
        "top10_plates": top_plates,
        "car_timeline_sample_count": len(car_timeline),
        "car_timeline": car_timeline,
    }
    out_json = OUT_DIR / "phase1_analysis.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print("WROTE", out_json)
    print("YOLO-B CLUSTERS:", json.dumps(clusters_list[:15], indent=2))
    print("YOLO-D HITS:", len(yolo_d_hits), yolo_d_hits[:3])
    print("AUTO GEOM:", json.dumps(report["auto_geometry_context"], indent=2, default=str))
    print("TOP 6 PLATES:", json.dumps([{k: v for k, v in p.items() if k != "ocr"} | {"norm_ocr": (p["ocr"] or {}).get("normalized_ocr"), "raw_ocr": (p["ocr"] or {}).get("raw_ocr"), "ocr_conf": (p["ocr"] or {}).get("ocr_confidence")} for p in top_plates[:6]], indent=2))


if __name__ == "__main__":
    main()
