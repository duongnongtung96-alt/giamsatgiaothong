from __future__ import annotations

import json
import sys
import time
from pathlib import Path
import cv2
import numpy as np

BASE_DIR = Path(r"d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ")
sys.path.insert(0, str(BASE_DIR))

import pytesseract
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

import app as traffic_app

OUT_DIR = BASE_DIR / "reports" / "task33b_final_closure"
CROP_DIR = OUT_DIR / "ocr_benchmark_crops"
CROP_DIR.mkdir(parents=True, exist_ok=True)


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1)))
        prev = curr
    return prev[-1]


def clean_alnum(s: str) -> str:
    return "".join(ch for ch in str(s or "").upper() if ch.isalnum())


def _imread_unicode(p: Path) -> np.ndarray | None:
    if not p.exists():
        return None
    return cv2.imdecode(np.frombuffer(p.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)


def extract_plate_from_image(img_path: Path, models) -> np.ndarray | None:
    img = _imread_unicode(img_path)
    if img is None:
        return None
    rc = models.plate_detector.predict(source=img, imgsz=640, conf=0.20, verbose=False)[0]
    if not len(rc.boxes):
        return None
    best = max(rc.boxes, key=lambda b: float(b.conf[0]))
    x1, y1, x2, y2 = [int(v) for v in best.xyxy[0].tolist()]
    return img[max(0, y1):min(img.shape[0], y2), max(0, x1):min(img.shape[1], x2)]


def build_benchmark_samples() -> list[dict]:
    models = traffic_app.load_models()
    samples: list[dict] = []

    def add_sample(sid: str, group: str, gt: str, crop: np.ndarray | None, src_desc: str):
        if crop is None or crop.size == 0:
            return
        p = CROP_DIR / f"{sid}_{crop.shape[1]}x{crop.shape[0]}.jpg"
        ok, buf = cv2.imencode(".jpg", crop)
        if ok:
            p.write_bytes(buf.tobytes())
        samples.append({"id": sid, "group": group, "gt": gt, "wh": [int(crop.shape[1]), int(crop.shape[0])], "crop": crop, "path": str(p), "src": src_desc})

    # Group 1: Clear static plates
    c_20ak = extract_plate_from_image(BASE_DIR / "uploads" / "cf8be19d807e41c0ae53178b13a7f269_1793755610151_213613169602811173_g3002204174352851322_207de69e781dea6925660b0c40fecc76.jpg", models)
    add_sample("G1_20AK", "Group1_ClearStatic", "20AK-025.57", c_20ak, "uploads/20-AK 025.57")
    c_20b1 = extract_plate_from_image(BASE_DIR / "uploads" / "20182c6906574207ba600d442e3b2a33_1793755681747_213613169602811173_g3002204174352851322_2c57caaeb0d373e9d41277448b4be08c.jpg", models)
    add_sample("G1_20B1", "Group1_ClearStatic", "20B1-267.35", c_20b1, "uploads/20-B1 267.35")

    # Group 2: Medium / tilted / compressed plates
    p_59k2 = BASE_DIR / "reports" / "task32b_ocr_closure" / "plate_crops" / "21c58a5a1fd5410985043322_r0_f8_51x42_orig.jpg"
    if p_59k2.exists():
        add_sample("G2_59K2", "Group2_Medium", "59K2-894.26", _imread_unicode(p_59k2), "giao_thong_nga_tu f8 51x42")
    if c_20ak is not None:
        # Mild 6-deg tilt + slight Gaussian noise to represent real medium-quality angled plate
        h, w = c_20ak.shape[:2]
        M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), 6.0, 1.0)
        tilted = cv2.warpAffine(c_20ak, M, (w, h), borderMode=cv2.BORDER_REPLICATE)
        tilted_small = cv2.resize(tilted, (96, 72), interpolation=cv2.INTER_AREA)
        add_sample("G2_20AK_tilt96", "Group2_Medium", "20AK-025.57", tilted_small, "20AK 6deg tilt 96x72")

    # Group 3: Low-res CCTV official video crops + 61K-102.75
    for sid, rel, gt in [
        ("G3_398_f105", "reports/task32_completion/ocr_scan/398_rank0_f105_49x38.jpg", "78A-129.68"),
        ("G3_410_f75", "reports/task32_completion/ocr_scan/410_rank3_f75_52x31.jpg", "78A-194.90"),
        ("G3_428_f3", "reports/task32_completion/ocr_scan/428_rank0_f3_50x29.jpg", "78A-193.28"),
    ]:
        p = BASE_DIR / rel
        if p.exists():
            add_sample(sid, "Group3_LowResCCTV", gt, _imread_unicode(p), rel)
    diag_matches = sorted((BASE_DIR / "uploads").glob("*94a446f7e031dcb1c8336c4dc3c19c40.jpg"))
    if diag_matches:
        c_61k = extract_plate_from_image(diag_matches[0], models)
        add_sample("G3_61K", "Group3_LowResCCTV", "61K-102.75", c_61k, "61K-102.75 41x21")

    return samples


def run_tesseract_single(img: np.ndarray) -> tuple[str, str, str]:
    """Run Tesseract PSM 6/7/11 with dict-off and validate against VN plate format."""
    best_raw = "UNKNOWN"
    for psm in (6, 7, 11):
        cfg = f"--oem 3 --psm {psm} -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-. -c load_system_dawg=0 -c load_freq_dawg=0"
        raw = pytesseract.image_to_string(img, config=cfg).strip().replace("\n", " ")
        if raw:
            best_raw = raw
        norm = traffic_app._normalize_ocr_text(raw)
        if norm and traffic_app._is_valid_plate_format(norm):
            return raw, norm, "format_valid"
    return best_raw, "UNKNOWN", "unverified"


def make_methods():
    def _gray(im):
        return cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im.copy()

    def _pad(im, px=16):
        return cv2.copyMakeBorder(im, px, px, px, px, cv2.BORDER_CONSTANT, value=(255, 255, 255) if im.ndim == 3 else 255)

    def _clahe(g):
        return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g)

    def _unsharp(g):
        blur = cv2.GaussianBlur(g, (0, 0), 1.2)
        return cv2.addWeighted(g, 1.8, blur, -0.8, 0)

    def _resize(im, scale, interp):
        h, w = im.shape[:2]
        return cv2.resize(im, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=interp)

    return [
        ("A_raw", lambda im: im),
        ("B_trim_pad", lambda im: _pad(traffic_app._trim_dark_plate_border(_gray(im)), 16)),
        ("C1_bicubic_2x", lambda im: _pad(_resize(_gray(im), 2.0, cv2.INTER_CUBIC), 12)),
        ("C2_bicubic_3x", lambda im: _pad(_resize(_gray(im), 3.0, cv2.INTER_CUBIC), 12)),
        ("C3_lanczos_3x", lambda im: _pad(_resize(_gray(im), 3.0, cv2.INTER_LANCZOS4), 12)),
        ("C4_lanczos_4x", lambda im: _pad(_resize(_gray(im), 4.0, cv2.INTER_LANCZOS4), 12)),
        ("D_gray_clahe", lambda im: _pad(_clahe(_gray(im)), 12)),
        ("E1_bilateral", lambda im: _pad(cv2.bilateralFilter(_gray(im), 5, 50, 50), 12)),
        ("E2_nlm_denoise", lambda im: _pad(cv2.fastNlMeansDenoising(_gray(im), None, 10, 7, 21), 12)),
        ("F_unsharp", lambda im: _pad(_unsharp(_gray(im)), 12)),
        ("G1_otsu", lambda im: _pad(cv2.threshold(_gray(im), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1], 12)),
        ("G2_adaptive", lambda im: _pad(cv2.adaptiveThreshold(_gray(im), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 15, 6), 12)),
        ("H_deskew", lambda im: _pad(_gray(traffic_app._deskew_plate_crop(im)[0]), 12)),
        ("I1_lanczos3x_clahe", lambda im: _pad(_clahe(_resize(_gray(im), 3.0, cv2.INTER_LANCZOS4)), 12)),
        ("I2_lanczos3x_bilat_sharp", lambda im: _pad(_unsharp(cv2.bilateralFilter(_resize(_gray(im), 3.0, cv2.INTER_LANCZOS4), 5, 45, 45)), 12)),
        ("I3_deskew_lanczos3x_clahe", lambda im: _pad(_clahe(_resize(_gray(traffic_app._deskew_plate_crop(im)[0]), 3.0, cv2.INTER_LANCZOS4)), 12)),
    ]


def main() -> None:
    samples = build_benchmark_samples()
    print(f"Loaded {len(samples)} real plate samples:")
    for s in samples:
        print(f"  {s['id']} ({s['group']}): GT={s['gt']} size={s['wh']} src={s['src']}")

    results = []
    for name, fn in make_methods():
        t0 = time.perf_counter()
        exact = 0
        false_acc = 0
        unknown = 0
        total_chars = 0
        matched_chars = 0
        per_sample = []
        for s in samples:
            proc = fn(s["crop"])
            raw, norm, status = run_tesseract_single(proc)
            gt_c = clean_alnum(s["gt"])
            pred_c = clean_alnum(norm) if norm != "UNKNOWN" else ""
            total_chars += len(gt_c)
            if pred_c:
                dist = levenshtein(gt_c, pred_c)
                matched_chars += max(0, len(gt_c) - dist)
            is_exact = (norm == s["gt"])
            if is_exact:
                exact += 1
            elif norm == "UNKNOWN":
                unknown += 1
            else:
                false_acc += 1
            per_sample.append({"id": s["id"], "group": s["group"], "gt": s["gt"], "pred": norm, "raw": raw, "exact": is_exact})
        avg_ms = round((time.perf_counter() - t0) * 1000.0 / max(1, len(samples)), 1)
        row = {
            "method": name,
            "n": len(samples),
            "exact": exact,
            "exact_pct": round(100.0 * exact / max(1, len(samples)), 1),
            "char_acc_pct": round(100.0 * matched_chars / max(1, total_chars), 1),
            "false_accept": false_acc,
            "far_pct": round(100.0 * false_acc / max(1, len(samples)), 1),
            "unknown": unknown,
            "unknown_pct": round(100.0 * unknown / max(1, len(samples)), 1),
            "avg_ms": avg_ms,
            "per_sample": per_sample,
        }
        results.append(row)
        print(f"  {name:26s}: exact={exact}/{len(samples)} ({row['exact_pct']}%) char={row['char_acc_pct']}% FAR={row['far_pct']}% UNK={row['unknown_pct']}% avg={avg_ms}ms")

    # Also benchmark current production app.py:ocr_plate_details()
    t0 = time.perf_counter()
    exact = false_acc = unknown = total_chars = matched_chars = 0
    per_sample = []
    for s in samples:
        d = traffic_app.ocr_plate_details(s["crop"])
        norm = d.get("normalized_ocr") or "UNKNOWN"
        raw = d.get("raw_ocr") or "UNKNOWN"
        gt_c = clean_alnum(s["gt"])
        pred_c = clean_alnum(norm) if norm != "UNKNOWN" else ""
        total_chars += len(gt_c)
        if pred_c:
            matched_chars += max(0, len(gt_c) - levenshtein(gt_c, pred_c))
        is_exact = (norm == s["gt"])
        if is_exact:
            exact += 1
        elif norm == "UNKNOWN":
            unknown += 1
        else:
            false_acc += 1
        per_sample.append({"id": s["id"], "group": s["group"], "gt": s["gt"], "pred": norm, "raw": raw, "exact": is_exact})
    avg_ms = round((time.perf_counter() - t0) * 1000.0 / max(1, len(samples)), 1)
    prod_row = {
        "method": "I4_current_prod_pipeline",
        "n": len(samples),
        "exact": exact,
        "exact_pct": round(100.0 * exact / max(1, len(samples)), 1),
        "char_acc_pct": round(100.0 * matched_chars / max(1, total_chars), 1),
        "false_accept": false_acc,
        "far_pct": round(100.0 * false_acc / max(1, len(samples)), 1),
        "unknown": unknown,
        "unknown_pct": round(100.0 * unknown / max(1, len(samples)), 1),
        "avg_ms": avg_ms,
        "per_sample": per_sample,
    }
    results.append(prod_row)
    print(f"  {'I4_current_prod_pipeline':26s}: exact={exact}/{len(samples)} ({prod_row['exact_pct']}%) char={prod_row['char_acc_pct']}% FAR={prod_row['far_pct']}% UNK={prod_row['unknown_pct']}% avg={avg_ms}ms")

    out_json = OUT_DIR / "ocr_preprocessing_benchmark.json"
    out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"WROTE {out_json}")


if __name__ == "__main__":
    main()
