"""Task 34 Phase 3A: Extract representative frames (with coordinate grids) from ALL 7 official videos
so independent Ground Truth signal head bounding boxes and states can be annotated by direct visual inspection.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as app_mod  # noqa: E402

OUT_DIR = ROOT / "reports" / "task34_reliability" / "phase3_yolob" / "frames"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def draw_grid(img, step_x: int = 100, step_y: int = 100):
    g = img.copy()
    h, w = g.shape[:2]
    for x in range(0, w, step_x):
        cv2.line(g, (x, 0), (x, h), (90, 90, 90), 1)
        cv2.putText(g, str(x), (x + 2, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
    for y in range(0, h, step_y):
        cv2.line(g, (0, y), (w, y), (90, 90, 90), 1)
        cv2.putText(g, str(y), (2, y + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
    return g


def main() -> None:
    loaded = app_mod.load_models()
    sig_model = loaded.signal_detector
    summary = {}
    for vp in sorted((ROOT / "datasets" / "test_videos").glob("*.mp4")):
        cap = cv2.VideoCapture(str(vp))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        # Pick 2-3 evenly spaced frames covering early, mid, late phases
        if "Clip-12H" in vp.name:
            indices = [10, 140, 185]
        elif "Download" in vp.name:
            indices = [20, 180, 360]
        else:
            indices = [10, n // 2, max(10, n - 15)]
        short = vp.stem[:18].replace(" ", "_")
        vid_info = {"video": vp.name, "width": w, "height": h, "frames": n, "fps": round(fps, 2), "samples": []}
        for idx, fi in enumerate(indices):
            cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
            ok, frame = cap.read()
            if not ok:
                continue
            res = sig_model.predict(source=frame, imgsz=640, conf=0.25, verbose=False, device=loaded.device)[0]
            raw_dets = []
            for b in getattr(res, "boxes", []):
                cid = int(b.cls[0])
                raw_dets.append({
                    "class_id": cid,
                    "class_name": str(sig_model.names.get(cid, cid)),
                    "conf": round(float(b.conf[0]), 3),
                    "bbox": [int(round(v)) for v in b.xyxy[0].tolist()],
                })
            # Save clean gridded frame for visual GT annotation on first sample (and f140 on Clip-12H)
            if idx == 0 or ("Clip-12H" in vp.name and fi == 140) or ("Download" in vp.name and fi == 180):
                grid_img = draw_grid(frame)
                ok2, buf = cv2.imencode(".jpg", grid_img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                if ok2:
                    (OUT_DIR / f"{short}_f{fi:03d}_grid.jpg").write_bytes(buf.tobytes())
            vid_info["samples"].append({"frame_index": fi, "timestamp": round(fi / fps, 3), "raw_yolob": raw_dets})
        cap.release()
        summary[vp.name] = vid_info
        print(f"{vp.name[:34]:34s} | {w}x{h} | samples={len(vid_info['samples'])} | f0_dets={len(vid_info['samples'][0]['raw_yolob'])}", flush=True)

    (OUT_DIR.parent / "phase3_raw_samples.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("EXTRACTED ALL 7 VIDEOS PHASE 3 FRAMES.")


if __name__ == "__main__":
    main()
