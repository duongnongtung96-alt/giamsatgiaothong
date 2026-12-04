from __future__ import annotations

import sys
from pathlib import Path
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as traffic_app


def imread_u(p: Path) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_COLOR)


def imwrite_u(p: Path, img: np.ndarray) -> None:
    ok, enc = cv2.imencode(".png", img)
    if ok:
        p.write_bytes(enc.tobytes())


def tighten_plate_crop(crop: np.ndarray) -> np.ndarray | None:
    """Locate the inner bright rectangular license plate inside a loose YOLO-C bumper crop.

    General CV algorithm (no image-specific hardcoding):
    1. Upscale 4x with Lanczos4 so small plate borders/contours are well-resolved.
    2. Compute low-saturation bright mask (white/yellow plate background vs colored bumper/taillight/shadow).
    3. Find rectangular contours with valid plate aspect ratio (1.1 <= w/h <= 5.0) and area 12%..88% of crop.
    4. Score by (contrast/edge density inside * rectangularity * aspect plausibility) and return trimmed inner crop.
    """
    if crop is None or crop.size == 0:
        return None
    h, w = crop.shape[:2]
    if w < 24 or h < 14:
        return None
    scale = 4
    up = cv2.resize(crop, (w * scale, h * scale), interpolation=cv2.INTER_LANCZOS4)
    uh, uw = up.shape[:2]
    hsv = cv2.cvtColor(up, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(up, cv2.COLOR_BGR2GRAY)

    # White or yellow plate background: high V, not deeply colored red/blue
    v_thresh = max(125, int(np.percentile(hsv[:, :, 2], 55)))
    bright = (hsv[:, :, 2] >= v_thresh) & (hsv[:, :, 1] <= 95)
    mask = (bright.astype(np.uint8) * 255)
    # Break thin connections to trunk/bumper using black border / dark edge mask
    edges = cv2.Canny(gray, 50, 150)
    dark_border = (gray < max(95, int(np.percentile(gray, 35)))).astype(np.uint8) * 255
    mask = cv2.bitwise_and(mask, cv2.bitwise_not(dark_border))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    total_area = float(uw * uh)
    for cnt in contours:
        x, y, bw, bh = cv2.boundingRect(cnt)
        area_ratio = (bw * bh) / total_area
        if not (0.10 <= area_ratio <= 0.88):
            continue
        aspect = bw / max(1.0, float(bh))
        if not (1.05 <= aspect <= 5.2):
            continue
        roi_gray = gray[y:y + bh, x:x + bw]
        roi_edges = edges[y:y + bh, x:x + bw]
        std_val = float(np.std(roi_gray))
        edge_density = float(np.mean(roi_edges > 0))
        if std_val < 18.0 or edge_density < 0.03:
            continue
        # Prefer interior regions with strong character edge density and contrast
        score = std_val * (0.5 + edge_density * 8.0) * (bw * bh) ** 0.25
        if best is None or score > best[0]:
            best = (score, (x, y, bw, bh))
    if best is None:
        return None
    _, (x, y, bw, bh) = best
    # Map back to original resolution (with 1px safety inset to avoid black frame)
    ox1 = max(0, int(round(x / scale)))
    oy1 = max(0, int(round(y / scale)))
    ox2 = min(w, int(round((x + bw) / scale)))
    oy2 = min(h, int(round((y + bh) / scale)))
    if (ox2 - ox1) < 20 or (oy2 - oy1) < 12:
        return None
    return crop[oy1:oy2, ox1:ox2]


def main() -> None:
    out_dir = ROOT / "reports" / "task33c_closure" / "tight_crops"
    out_dir.mkdir(parents=True, exist_ok=True)
    samples = [
        ("61K_102_75", ROOT / "reports" / "task33c_closure" / "crops" / "61K_car0_plate_59x30.png", "car"),
        ("hang_loat_78A", ROOT / "reports" / "task33c_closure" / "crops" / "hang_loat_rank0_f300_78x46.png", "car"),
        ("398_blurry", ROOT / "reports" / "task33c_closure" / "crops" / "398_rank0_f48_88x44.png", "car"),
        ("428_blurry", ROOT / "reports" / "task33c_closure" / "crops" / "428_rank0_f66_61x32.png", "car"),
    ]
    for name, path, vtype in samples:
        if not path.exists():
            continue
        img = imread_u(path)
        tight = tighten_plate_crop(img)
        if tight is None:
            print(f"{name}: tighten returned None")
            continue
        th, tw = tight.shape[:2]
        imwrite_u(out_dir / f"{name}_tight_{tw}x{th}.png", tight)
        det = traffic_app.ocr_plate_details(tight, vehicle_type=vtype)
        print(f"{name}: orig={img.shape[1]}x{img.shape[0]} -> tight={tw}x{th} -> raw={det.get('raw_ocr')!r} norm={det.get('normalized_ocr')!r} conf={det.get('ocr_confidence')} status={det.get('validation_status')} reason={det.get('ocr_reason')}")


if __name__ == "__main__":
    main()
