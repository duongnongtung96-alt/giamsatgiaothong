from __future__ import annotations

import json
import sys
from pathlib import Path
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as traffic_app

OUT_DIR = ROOT / "reports" / "task33e_closure"
YELLOW_PLATES = OUT_DIR / "plates_yellow_5s_6s"
YELLOW_PLATES.mkdir(parents=True, exist_ok=True)
VIDEO_PATH = ROOT / "datasets" / "test_videos" / "Clip-12H-019.21-Vuot.mp4"


def imwrite_u(path: Path, img: np.ndarray) -> None:
    ok, enc = cv2.imencode(".png", img)
    if ok:
        path.write_bytes(enc.tobytes())


def main() -> None:
    loaded = traffic_app.load_models()
    model_a = loaded.vehicle_detector
    model_c = loaded.plate_detector
    device = loaded.device

    cap = cv2.VideoCapture(str(VIDEO_PATH))
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 29.88)
    vw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    vh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    results = []
    cap.set(cv2.CAP_PROP_POS_FRAMES, 150)
    for fidx in range(150, 186):
        ok, frame = cap.read()
        if not ok:
            break
        if fidx % 2 != 0:
            continue
        ra = model_a.predict(source=frame, imgsz=640, conf=0.35, verbose=False, device=device)[0]
        # Pick the foreground blue car (largest car in lower-middle x=650..1050, y2>450)
        best_car = None
        for box in getattr(ra, "boxes", []) or []:
            if model_a.names.get(int(box.cls[0]), "") != "car":
                continue
            x1, y1, x2, y2 = [int(round(v)) for v in box.xyxy[0].tolist()]
            if (x2 - x1) >= 120 and y2 >= 480:
                if best_car is None or (x2 - x1) * (y2 - y1) > best_car[0]:
                    best_car = ((x2 - x1) * (y2 - y1), (x1, y1, x2, y2))
        if best_car is None:
            continue
        x1, y1, x2, y2 = best_car[1]
        vcrop = frame[max(0, y1):min(vh, y2), max(0, x1):min(vw, x2)]
        _, pconf, pcrop, pbbox = traffic_app.detect_plate_crop_with_bbox(vcrop, model_c, device)
        if pcrop is None or pcrop.size == 0 or pbbox is None:
            continue
        rx1, ry1, rx2, ry2 = pbbox
        rw, rh = rx2 - rx1, ry2 - ry1
        # Check mean HSV saturation (yellow plate has higher saturation than overexposed white glare!)
        hsv = cv2.cvtColor(pcrop, cv2.COLOR_BGR2HSV)
        mean_sat = round(float(np.mean(hsv[:, :, 1])), 1)
        mean_val = round(float(np.mean(hsv[:, :, 2])), 1)
        det = traffic_app.ocr_plate_details(pcrop, vehicle_type="car")
        pfile = YELLOW_PLATES / f"f{fidx:03d}_{fidx/fps:.2f}s_raw{rw}x{rh}_sat{int(mean_sat)}.png"
        imwrite_u(pfile, pcrop)
        results.append({
            "frame": fidx,
            "t_sec": round(fidx / fps, 3),
            "car_y2": y2,
            "raw_wh": [rw, rh],
            "plate_conf": round(float(pconf), 4),
            "mean_sat": mean_sat,
            "mean_val": mean_val,
            "raw_ocr": det.get("raw_ocr"),
            "normalized_ocr": det.get("normalized_ocr"),
            "ocr_conf": det.get("ocr_confidence"),
            "validation_status": det.get("validation_status"),
            "crop_file": str(pfile.relative_to(ROOT)),
        })
    cap.release()
    print(json.dumps(results, indent=2, ensure_ascii=False))
    (OUT_DIR / "yellow_plates_150_185.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
