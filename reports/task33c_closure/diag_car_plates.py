from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as traffic_app

OUT_DIR = ROOT / "reports" / "task33c_closure"
CROP_DIR = OUT_DIR / "crops"
CROP_DIR.mkdir(parents=True, exist_ok=True)


def imread_unicode(path: Path) -> np.ndarray | None:
    if not path.exists():
        return None
    buf = np.frombuffer(path.read_bytes(), dtype=np.uint8)
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def imwrite_unicode(path: Path, img: np.ndarray) -> None:
    ok, enc = cv2.imencode(path.suffix or ".png", img)
    if ok:
        path.write_bytes(enc.tobytes())


def main() -> None:
    models = traffic_app.load_models()
    model_a = models.vehicle_detector
    model_c = models.plate_detector
    device = models.device

    report: dict[str, object] = {}

    # 1. Inspect 61K-102.75 image
    img_matches = sorted((ROOT / "uploads").glob("*94a446f7e031dcb1c8336c4dc3c19c40*"))
    if img_matches:
        img_path = img_matches[-1]
        img = imread_unicode(img_path)
        assert img is not None
        ih, iw = img.shape[:2]
        res_a = model_a.predict(source=img, imgsz=640, conf=0.25, verbose=False, device=device)[0]
        cars = []
        for idx, box in enumerate(getattr(res_a, "boxes", []) or []):
            cls_id = int(box.cls[0])
            cls_name = model_a.names.get(cls_id, str(cls_id))
            conf = float(box.conf[0])
            x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
            vcrop = img[max(0, y1):min(ih, y2), max(0, x1):min(iw, x2)]
            _, pconf, pcrop, pbbox = traffic_app.detect_plate_crop_with_bbox(vcrop, model_c, device)
            p_info = None
            if pcrop is not None and pcrop.size > 0:
                ph, pw = pcrop.shape[:2]
                imwrite_unicode(CROP_DIR / f"61K_car{idx}_plate_{pw}x{ph}.png", pcrop)
                ocr_det = traffic_app.ocr_plate_details(pcrop, vehicle_type=cls_name)
                p_info = {
                    "plate_conf": round(pconf, 4),
                    "plate_w": pw,
                    "plate_h": ph,
                    "plate_bbox_local": list(pbbox) if pbbox else None,
                    "ocr": ocr_det,
                }
            cars.append({
                "idx": idx,
                "class": cls_name,
                "conf": round(conf, 4),
                "bbox": [x1, y1, x2, y2],
                "crop_w": x2 - x1,
                "crop_h": y2 - y1,
                "plate": p_info,
            })
        # Also test YOLO-C directly on full image
        res_c_full = model_c.predict(source=img, imgsz=1280, conf=0.15, verbose=False, device=device)[0]
        full_plates = []
        for box in getattr(res_c_full, "boxes", []) or []:
            x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
            full_plates.append({
                "conf": round(float(box.conf[0]), 4),
                "bbox": [x1, y1, x2, y2],
                "w": x2 - x1,
                "h": y2 - y1,
            })
        report["image_61K_102_75"] = {
            "path": str(img_path),
            "resolution": [iw, ih],
            "vehicles": cars,
            "full_img_yoloC_1280": full_plates,
        }

    # 2. Scan ALL frames of 398, 410, 428, and Hang loat for largest plate crop on ANY car
    videos = [
        ("398", ROOT / "datasets" / "test_videos" / "1795532625398_213613169602811173_4786259612591525823.mp4"),
        ("410", ROOT / "datasets" / "test_videos" / "1795532625410_213613169602811173_4786259612591525823.mp4"),
        ("428", ROOT / "datasets" / "test_videos" / "1795532625428_213613169602811173_4786259612591525823 - Copy.mp4"),
    ]
    hang_loat = sorted((ROOT / "uploads").glob("*Hàng loạt*"))
    if hang_loat:
        videos.append(("hang_loat", hang_loat[-1]))

    vid_reports = {}
    for label, vpath in videos:
        if not vpath.exists():
            continue
        cap = cv2.VideoCapture(str(vpath))
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        vw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        vh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        step = 3 if total_frames > 150 else 2
        best_plates = []
        fidx = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if fidx % step == 0:
                res_a = model_a.predict(source=frame, imgsz=640, conf=0.30, verbose=False, device=device)[0]
                for box in getattr(res_a, "boxes", []) or []:
                    cls_id = int(box.cls[0])
                    cls_name = model_a.names.get(cls_id, str(cls_id))
                    if cls_name not in {"car", "bus", "truck"}:
                        continue
                    x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
                    vcrop = frame[max(0, y1):min(vh, y2), max(0, x1):min(vw, x2)]
                    if vcrop.size == 0 or (x2 - x1) < 40:
                        continue
                    _, pconf, pcrop, pbbox = traffic_app.detect_plate_crop_with_bbox(vcrop, model_c, device)
                    if pcrop is not None and pcrop.size > 0:
                        ph, pw = pcrop.shape[:2]
                        best_plates.append({
                            "frame": fidx,
                            "class": cls_name,
                            "car_w": x2 - x1,
                            "car_h": y2 - y1,
                            "plate_w": pw,
                            "plate_h": ph,
                            "plate_area": pw * ph,
                            "plate_conf": round(pconf, 4),
                            "crop": pcrop,
                        })
            fidx += 1
        cap.release()
        best_plates.sort(key=lambda item: (item["plate_area"], item["plate_conf"]), reverse=True)
        top_summary = []
        for rank, item in enumerate(best_plates[:5]):
            ocr_det = traffic_app.ocr_plate_details(item["crop"], vehicle_type=item["class"])
            crop_file = CROP_DIR / f"{label}_rank{rank}_f{item['frame']}_{item['plate_w']}x{item['plate_h']}.png"
            imwrite_unicode(crop_file, item["crop"])
            top_summary.append({
                "rank": rank,
                "frame": item["frame"],
                "class": item["class"],
                "car_size": [item["car_w"], item["car_h"]],
                "plate_size": [item["plate_w"], item["plate_h"]],
                "plate_conf": item["plate_conf"],
                "raw_ocr": ocr_det.get("raw_ocr"),
                "normalized_ocr": ocr_det.get("normalized_ocr"),
                "ocr_conf": ocr_det.get("ocr_confidence"),
                "validation_status": ocr_det.get("validation_status"),
                "ocr_reason": ocr_det.get("ocr_reason"),
                "crop_file": str(crop_file.relative_to(ROOT)),
            })
        vid_reports[label] = {
            "path": str(vpath),
            "resolution": [vw, vh],
            "fps": round(fps, 2),
            "total_frames": total_frames,
            "total_car_plate_hits": len(best_plates),
            "top5_largest_car_plates": top_summary,
        }
    report["videos"] = vid_reports

    out_json = OUT_DIR / "diag_car_plates.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"WROTE {out_json}")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
