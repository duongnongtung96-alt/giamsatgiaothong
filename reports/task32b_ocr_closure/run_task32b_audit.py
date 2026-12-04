from __future__ import annotations

import json
import sys
from pathlib import Path
import cv2
import numpy as np

BASE_DIR = Path(r"d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ")
sys.path.insert(0, str(BASE_DIR))

import pytesseract
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

import app as traffic_app

OUT_DIR = BASE_DIR / "reports" / "task32b_ocr_closure"
CROP_DIR = OUT_DIR / "plate_crops"
CROP_DIR.mkdir(parents=True, exist_ok=True)


def discover_distinct_videos() -> list[Path]:
    search_roots = [
        BASE_DIR / "datasets",
        BASE_DIR / "uploads",
        BASE_DIR / "test_video",
        BASE_DIR / "videos",
    ]
    seen_sig: set[tuple[int, int, int, int]] = set()
    distinct: list[Path] = []
    for root in search_roots:
        if not root.exists():
            continue
        for ext in ("*.mp4", "*.avi", "*.mov", "*.mkv"):
            for p in sorted(root.rglob(ext)):
                cap = cv2.VideoCapture(str(p))
                if not cap.isOpened():
                    cap.release()
                    continue
                w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                cap.release()
                if w <= 0 or h <= 0 or n <= 0:
                    continue
                sig = (p.stat().st_size, w, h, n)
                if sig in seen_sig:
                    continue
                seen_sig.add(sig)
                distinct.append(p)
    return distinct


def main() -> None:
    models = traffic_app.load_models()
    videos = discover_distinct_videos()
    print(f"Found {len(videos)} distinct videos across workspace:")
    audit_rows = []

    for vp in videos:
        cap = cv2.VideoCapture(str(vp))
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = round(float(cap.get(cv2.CAP_PROP_FPS) or 0.0), 2)

        step = max(1, n // 40)  # Sample ~40 evenly spaced frames across ENTIRE video timeline
        max_veh_area = 0
        max_veh_wh = [0, 0]
        plate_hits = []
        valid_ocr_hits = []

        for fidx in range(0, n, step):
            cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            ra = models.vehicle_detector.predict(source=frame, imgsz=640, conf=0.35, verbose=False)[0]
            veh_boxes = []
            for b in ra.boxes:
                x1, y1, x2, y2 = [int(v) for v in b.xyxy[0].tolist()]
                bw, bh = max(0, x2 - x1), max(0, y2 - y1)
                if bw * bh > max_veh_area:
                    max_veh_area = bw * bh
                    max_veh_wh = [bw, bh]
                if bw >= 60 and bh >= 50:
                    veh_boxes.append((x1, y1, x2, y2))

            # Run YOLO-C on full frame AND on largest foreground vehicle crops (closer resolution!)
            rc = models.plate_detector.predict(source=frame, imgsz=640, conf=0.20, verbose=False)[0]
            for b in rc.boxes:
                px1, py1, px2, py2 = [int(v) for v in b.xyxy[0].tolist()]
                pw, ph = max(0, px2 - px1), max(0, py2 - py1)
                pconf = float(b.conf[0])
                if pw < 24 or ph < 12:
                    continue
                crop = frame[max(0, py1):min(h, py2), max(0, px1):min(w, px2)]
                if crop.size == 0:
                    continue
                gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
                score = pw * ph * pconf * (1.0 + min(sharp, 1000.0) / 500.0)
                plate_hits.append((score, fidx, round(fidx / max(fps, 1.0), 3), round(pconf, 3), pw, ph, round(sharp, 1), crop))

            # Also run YOLO-C inside the top 2 largest vehicle crops (catches plates missed at full-frame 640!)
            veh_boxes.sort(key=lambda bb: (bb[2] - bb[0]) * (bb[3] - bb[1]), reverse=True)
            for vx1, vy1, vx2, vy2 in veh_boxes[:2]:
                vcrop = frame[max(0, vy1):min(h, vy2), max(0, vx1):min(w, vx2)]
                if vcrop.size == 0:
                    continue
                rc_v = models.plate_detector.predict(source=vcrop, imgsz=640, conf=0.25, verbose=False)[0]
                for b in rc_v.boxes:
                    px1, py1, px2, py2 = [int(v) for v in b.xyxy[0].tolist()]
                    pw, ph = max(0, px2 - px1), max(0, py2 - py1)
                    pconf = float(b.conf[0])
                    if pw < 28 or ph < 14:
                        continue
                    crop = vcrop[max(0, py1):min(vcrop.shape[0], py2), max(0, px1):min(vcrop.shape[1], px2)]
                    if crop.size == 0:
                        continue
                    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                    sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
                    score = pw * ph * pconf * (1.0 + min(sharp, 1000.0) / 500.0)
                    plate_hits.append((score, fidx, round(fidx / max(fps, 1.0), 3), round(pconf, 3), pw, ph, round(sharp, 1), crop))
        cap.release()

        plate_hits.sort(key=lambda x: x[0], reverse=True)
        best_plate_wh = [plate_hits[0][4], plate_hits[0][5]] if plate_hits else [0, 0]
        top_ocr_results = []
        stem_safe = vp.stem[:24].replace(" ", "_")
        for rank, item in enumerate(plate_hits[:5]):
            score, fidx, ts, pconf, pw, ph, sharp, crop = item
            ocr = traffic_app.ocr_plate_details(crop)
            orig_p = CROP_DIR / f"{stem_safe}_r{rank}_f{fidx}_{pw}x{ph}_orig.jpg"
            enc, buf = cv2.imencode(".jpg", crop)
            if enc:
                orig_p.write_bytes(buf.tobytes())
            # Also save processed binarized variant for visual inspection
            variants, _ = traffic_app._ocr_variants(crop)
            proc_p = None
            if variants:
                proc_p = CROP_DIR / f"{stem_safe}_r{rank}_f{fidx}_{pw}x{ph}_proc.jpg"
                enc2, buf2 = cv2.imencode(".jpg", variants[0])
                if enc2:
                    proc_p.write_bytes(buf2.tobytes())
            entry = {
                "rank": rank,
                "frame": fidx,
                "timestamp": ts,
                "plate_conf": pconf,
                "plate_wh": [pw, ph],
                "sharpness": sharp,
                "raw_ocr": ocr.get("raw_ocr"),
                "normalized_ocr": ocr.get("normalized_ocr"),
                "validation_status": ocr.get("validation_status"),
                "orig_crop": str(orig_p),
                "proc_crop": str(proc_p) if proc_p else None,
            }
            top_ocr_results.append(entry)
            if ocr.get("validation_status") == "format_valid":
                valid_ocr_hits.append(entry)

        potential = (
            "HIGH (VALID OCR FOUND)" if valid_ocr_hits
            else ("MEDIUM" if best_plate_wh[0] >= 75 and best_plate_wh[1] >= 35 else "LOW (PLATE TOO SMALL/BLURRY)")
        )
        row = {
            "rel_path": str(vp.relative_to(BASE_DIR)),
            "resolution": f"{w}x{h}",
            "frames": n,
            "fps": fps,
            "max_vehicle_wh": f"{max_veh_wh[0]}x{max_veh_wh[1]}",
            "plate_detections_sampled": len(plate_hits),
            "best_plate_wh": f"{best_plate_wh[0]}x{best_plate_wh[1]}",
            "valid_ocr_count": len(valid_ocr_hits),
            "ocr_potential": potential,
            "top_ocr_samples": top_ocr_results[:3],
        }
        audit_rows.append(row)
        print(
            f"  {row['rel_path']} | {row['resolution']} | {fps}fps | max_veh={row['max_vehicle_wh']} "
            f"| best_plate={row['best_plate_wh']} | valid_ocr={row['valid_ocr_count']} | {potential}"
        )
        for s in valid_ocr_hits[:2]:
            print(f"     >>> VALID OCR: f={s['frame']} ({s['timestamp']}s) {s['plate_wh']} conf={s['plate_conf']} -> {s['normalized_ocr']} (raw={s['raw_ocr']})")

    out_json = OUT_DIR / "task32b_media_ocr_audit.json"
    out_json.write_text(json.dumps(audit_rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWROTE {out_json}")


if __name__ == "__main__":
    main()
