from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as traffic_app

OUT_DIR = ROOT / "reports" / "task33d_closure"
CROP_DIR = OUT_DIR / "raw_crops"
CROP_DIR.mkdir(parents=True, exist_ok=True)


def imwrite_u(path: Path, img: np.ndarray) -> None:
    ok, enc = cv2.imencode(".png", img)
    if ok:
        path.write_bytes(enc.tobytes())


def main() -> None:
    loaded = traffic_app.load_models()
    model_a = loaded.vehicle_detector
    model_c = loaded.plate_detector
    device = loaded.device

    targets = [
        ("388", ROOT / "datasets" / "test_videos" / "1795532625388_213613169602811173_4786259612591525823.mp4"),
        ("420", ROOT / "datasets" / "test_videos" / "1795532625420_213613169602811173_4786259612591525823.mp4"),
        ("Download", ROOT / "datasets" / "test_videos" / "Download.mp4"),
    ]
    report = {}
    for label, vpath in targets:
        cap = cv2.VideoCapture(str(vpath))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        vw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        vh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        step = 5 if total_frames > 250 else 3
        hits = []
        fidx = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if fidx % step == 0:
                ra = model_a.predict(source=frame, imgsz=640, conf=0.30, verbose=False, device=device)[0]
                for box in getattr(ra, "boxes", []) or []:
                    cls_name = model_a.names.get(int(box.cls[0]), "")
                    if cls_name not in {"car", "bus", "truck"}:
                        continue
                    x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
                    vcrop = frame[max(0, y1):min(vh, y2), max(0, x1):min(vw, x2)]
                    if vcrop.size == 0 or (x2 - x1) < 40:
                        continue
                    _, pconf, pcrop, pbbox = traffic_app.detect_plate_crop_with_bbox(vcrop, model_c, device)
                    if pcrop is not None and pcrop.size > 0 and pbbox is not None:
                        rx1, ry1, rx2, ry2 = pbbox
                        raw_w = max(0, rx2 - rx1)
                        raw_h = max(0, ry2 - ry1)
                        ph, pw = pcrop.shape[:2]
                        hits.append({
                            "frame": fidx,
                            "timecode_s": round(fidx / fps, 3) if fps > 0 else 0.0,
                            "class": cls_name,
                            "car_size": [x2 - x1, y2 - y1],
                            "raw_bbox_size": [raw_w, raw_h],
                            "padded_crop_size": [pw, ph],
                            "raw_area": raw_w * raw_h,
                            "plate_conf": round(float(pconf), 4),
                            "crop": pcrop,
                        })
            fidx += 1
        cap.release()
        hits.sort(key=lambda item: (item["raw_area"], item["plate_conf"]), reverse=True)
        top3 = []
        for rank, item in enumerate(hits[:3]):
            fname = CROP_DIR / f"{label}_rank{rank}_f{item['frame']}_raw{item['raw_bbox_size'][0]}x{item['raw_bbox_size'][1]}.png"
            imwrite_u(fname, item["crop"])
            top3.append({
                "rank": rank,
                "frame": item["frame"],
                "timecode_s": item["timecode_s"],
                "class": item["class"],
                "car_size": item["car_size"],
                "raw_bbox_size": item["raw_bbox_size"],
                "padded_crop_size": item["padded_crop_size"],
                "plate_conf": item["plate_conf"],
                "crop_file": str(fname.relative_to(ROOT)),
            })
        report[label] = {
            "filename": vpath.name,
            "resolution": [vw, vh],
            "fps": round(fps, 2),
            "total_frames": total_frames,
            "total_car_plate_hits": len(hits),
            "max_raw_plate_w_h": hits[0]["raw_bbox_size"] if hits else [0, 0],
            "meets_90x45": bool(hits and hits[0]["raw_bbox_size"][0] >= 90 and hits[0]["raw_bbox_size"][1] >= 45),
            "top3": top3,
        }
    out_json = OUT_DIR / "scan_remaining_3_videos.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
