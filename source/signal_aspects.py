"""Shared multi-aspect traffic signal analysis, NMS, and road-sign FP filtering.

Single source of truth used by both AutoGeometry (`source/media_analysis.py`)
and live/offline video inference (`app.py`). Zero video-specific hardcoding.
"""

from __future__ import annotations

from typing import Any, Sequence

import cv2
import numpy as np


def _canonical_signal_color(class_name: str) -> str:
    low = str(class_name or "").strip().lower()
    if "red" in low:
        return "red"
    if "yellow" in low or "amber" in low:
        return "yellow"
    if "green" in low:
        return "green"
    return "unknown"


def classify_green_arrow_direction(green_patch: np.ndarray | None) -> tuple[str, str]:
    """Classify whether a lit green lamp zone is a circular lamp or a directional arrow.

    Returns `(aspect_type, direction)`:
      - `aspect_type`: `'arrow' | 'circular' | 'unknown'`
      - `direction`: `'right' | 'left' | 'straight' | 'unknown'`
    Never guesses direction when morphology is ambiguous.
    """
    if green_patch is None or green_patch.size == 0:
        return "unknown", "unknown"
    hsv = cv2.cvtColor(green_patch, cv2.COLOR_BGR2HSV)
    v_ch = hsv[:, :, 2]
    s_ch = hsv[:, :, 1]
    h_ch = hsv[:, :, 0]
    # Isolate bright white arrow core inside green/cyan halo so circular glow does not mask arrow shape.
    core = ((v_ch >= 225) & (s_ch <= 85)).astype(np.uint8) * 255
    if int(np.count_nonzero(core)) < 25:
        core = ((v_ch >= 200) & ((s_ch <= 120) | ((h_ch >= 40) & (h_ch <= 110)))).astype(np.uint8) * 255
    contours, _ = cv2.findContours(core, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return "unknown", "unknown"
    largest = max(contours, key=cv2.contourArea)
    area = float(cv2.contourArea(largest))
    if area < 25.0:
        return "unknown", "unknown"
    hull_area = float(cv2.contourArea(cv2.convexHull(largest)))
    solidity = area / max(1.0, hull_area)
    x, y, bw, bh = cv2.boundingRect(largest)
    if bw < 6 or bh < 6:
        return "unknown", "unknown"
    if solidity >= 0.90:
        return "circular", "unknown"
    # Directional arrow has lower solidity (< 0.90) and asymmetric vertical span between left and right halves.
    sub = core[y:y + bh, x:x + bw]
    left_half = sub[:, : bw // 2]
    right_half = sub[:, bw // 2 :]
    left_rows = np.where(left_half.sum(axis=1) > 0)[0]
    right_rows = np.where(right_half.sum(axis=1) > 0)[0]
    left_span = float(left_rows[-1] - left_rows[0] + 1) if len(left_rows) >= 2 else 0.0
    right_span = float(right_rows[-1] - right_rows[0] + 1) if len(right_rows) >= 2 else 0.0
    if right_span > left_span * 1.25 and right_span >= bh * 0.70:
        return "arrow", "right"
    if left_span > right_span * 1.25 and left_span >= bh * 0.70:
        return "arrow", "left"
    return "arrow", "unknown"


def _red_zone_energy(patch: np.ndarray) -> float:
    if patch is None or patch.size == 0:
        return 0.0
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    h_c = hsv[:, :, 0].astype(np.int32)
    s_c = hsv[:, :, 1].astype(np.float32)
    v_c = hsv[:, :, 2].astype(np.float32)
    r_c = patch[:, :, 2].astype(np.float32)
    g_c = patch[:, :, 1].astype(np.float32)
    halo = ((h_c <= 15) | (h_c >= 158)) & (s_c >= 65.0) & (v_c >= 120.0) & (r_c >= 150.0) & ((r_c - g_c) >= 35.0)
    hot_core = (v_c >= 230.0) & (r_c >= 220.0)
    area = float(max(1, patch.shape[0] * patch.shape[1]))
    halo_ratio = float(np.count_nonzero(halo)) / area
    core_ratio = float(np.count_nonzero(hot_core)) / area
    if halo_ratio >= 0.06 and (halo_ratio + core_ratio) >= 0.10:
        return halo_ratio + 0.5 * core_ratio
    return halo_ratio


def _green_zone_energy(patch: np.ndarray) -> float:
    if patch is None or patch.size == 0:
        return 0.0
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    h_c = hsv[:, :, 0].astype(np.int32)
    s_c = hsv[:, :, 1].astype(np.float32)
    v_c = hsv[:, :, 2].astype(np.float32)
    r_c = patch[:, :, 2].astype(np.float32)
    g_c = patch[:, :, 1].astype(np.float32)
    lit = (h_c >= 42) & (h_c <= 108) & (s_c >= 60.0) & (v_c >= 135.0) & (g_c >= 140.0) & ((g_c - r_c) >= 25.0)
    area = float(max(1, patch.shape[0] * patch.shape[1]))
    return float(np.count_nonzero(lit)) / area


def _evaluate_housing_box(
    frame: np.ndarray,
    box_xyxy: tuple[int, int, int, int],
) -> dict[str, Any] | None:
    fh, fw = frame.shape[:2]
    x1, y1, x2, y2 = (
        max(0, min(fw, int(box_xyxy[0]))),
        max(0, min(fh, int(box_xyxy[1]))),
        max(0, min(fw, int(box_xyxy[2]))),
        max(0, min(fh, int(box_xyxy[3]))),
    )
    rw, rh = x2 - x1, y2 - y1
    if rw < 12 or rh < 18 or rw > rh * 1.15:
        return None
    roi = frame[y1:y2, x1:x2]
    if roi.size == 0:
        return None
    z_h = rh // 3
    if z_h < 6:
        return None
    top_zone = roi[0:z_h, :]
    bot_zone = roi[2 * z_h:rh, :]
    red_e = _red_zone_energy(top_zone)
    green_e = _green_zone_energy(bot_zone)
    if red_e >= 0.08 and green_e >= 0.08:
        g_type, g_dir = classify_green_arrow_direction(bot_zone)
        split_y = y1 + int(round(rh * 0.48))
        lower_y = min(y2 - 2, max(split_y + 2, y1 + int(round(rh * 0.54))))
        return {
            "multi_aspect": True,
            "circular": "red",
            "right_arrow": "green" if (g_type == "arrow" and g_dir == "right") else "off",
            "left_arrow": "green" if (g_type == "arrow" and g_dir == "left") else "off",
            "arrow_direction": g_dir if g_type == "arrow" else "unknown",
            "movement_signals": {
                "straight": "red",
                "right_turn": "green" if (g_type == "arrow" and g_dir == "right") else "unknown",
            },
            "red_zone_lit": True,
            "yellow_zone_lit": False,
            "green_zone_lit": True,
            "housing_box": (x1, y1, x2, y2),
            "red_box": (x1, y1, x2, max(y1 + 4, split_y)),
            "green_arrow_box": (x1, lower_y, x2, y2),
        }
    return None


def analyze_signal_head_aspects(
    frame: np.ndarray | None,
    signal_roi: Sequence[float] | None,
    *,
    detections: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """Analyze a traffic-light ROI or housing box into independent multi-aspect states.

    Separates circular red/yellow/green lamps from directional green arrows (e.g., right-turn arrow)
    so a co-illuminated green right arrow NEVER overrides a circular RED light for straight-through traffic.
    Also handles padded `signal_roi` regions by checking matching vertical YOLO-B detection boxes
    and tight lit-lamp vertical spans inside `signal_roi`.
    """
    default_state: dict[str, Any] = {
        "multi_aspect": False,
        "circular": "unknown",
        "right_arrow": "off",
        "left_arrow": "off",
        "arrow_direction": "unknown",
        "movement_signals": {"straight": "unknown", "right_turn": "unknown"},
        "red_zone_lit": False,
        "yellow_zone_lit": False,
        "green_zone_lit": False,
        "housing_box": None,
        "red_box": None,
        "green_arrow_box": None,
    }
    if frame is None or frame.size == 0 or signal_roi is None or len(signal_roi) != 4:
        return default_state
    fh, fw = frame.shape[:2]
    x1 = max(0, min(fw, int(round(float(signal_roi[0])))))
    y1 = max(0, min(fh, int(round(float(signal_roi[1])))))
    x2 = max(0, min(fw, int(round(float(signal_roi[2])))))
    y2 = max(0, min(fh, int(round(float(signal_roi[3])))))
    if x2 - x1 < 12 or y2 - y1 < 18:
        return default_state

    # 1. If YOLO-B detections inside signal_roi are supplied, check the highest-confidence vertical housing first.
    if detections:
        matching: list[tuple[float, tuple[int, int, int, int]]] = []
        for det in detections:
            bbox = getattr(det, "bbox", None) if not isinstance(det, dict) else det.get("bbox")
            conf = float(getattr(det, "confidence", 0.0) if not isinstance(det, dict) else det.get("confidence", 0.0))
            if not bbox or len(bbox) != 4:
                continue
            dx1, dy1, dx2, dy2 = (int(round(float(v))) for v in bbox)
            cx, cy = (dx1 + dx2) * 0.5, (dy1 + dy2) * 0.5
            if x1 <= cx <= x2 and y1 <= cy <= y2 and (dy2 - dy1) >= (dx2 - dx1) * 1.15:
                matching.append((conf, (dx1, dy1, dx2, dy2)))
        matching.sort(key=lambda item: item[0], reverse=True)
        for _, mbox in matching:
            res = _evaluate_housing_box(frame, mbox)
            if res is not None:
                return res

    # 2. Check signal_roi directly.
    direct = _evaluate_housing_box(frame, (x1, y1, x2, y2))
    if direct is not None:
        return direct

    # 3. Handle padded AutoGeometry signal_roi by tightening vertically to lit red+green bands.
    patch = frame[y1:y2, x1:x2]
    if patch.size == 0:
        return default_state
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    h_c = hsv[:, :, 0].astype(np.int32)
    s_c = hsv[:, :, 1].astype(np.float32)
    v_c = hsv[:, :, 2].astype(np.float32)
    r_c = patch[:, :, 2].astype(np.float32)
    g_c = patch[:, :, 1].astype(np.float32)
    red_px = ((h_c <= 15) | (h_c >= 158)) & (s_c >= 65.0) & (v_c >= 140.0) & (r_c >= 160.0) & ((r_c - g_c) >= 40.0)
    green_px = (h_c >= 42) & (h_c <= 108) & (s_c >= 65.0) & (v_c >= 145.0) & (g_c >= 145.0) & ((g_c - r_c) >= 30.0)
    if int(np.count_nonzero(red_px)) >= 40 and int(np.count_nonzero(green_px)) >= 40:
        r_ys, r_xs = np.where(red_px)
        g_ys, g_xs = np.where(green_px)
        r_cy = float(np.median(r_ys))
        g_cy = float(np.median(g_ys))
        # Circular red sits strictly above the green arrow in a vertical head.
        if g_cy - r_cy >= 12.0:
            tx1 = x1 + max(0, int(min(np.percentile(r_xs, 5), np.percentile(g_xs, 5))) - 8)
            tx2 = x1 + min(patch.shape[1], int(max(np.percentile(r_xs, 95), np.percentile(g_xs, 95))) + 8)
            ty1 = y1 + max(0, int(np.percentile(r_ys, 5)) - 6)
            ty2 = y1 + min(patch.shape[0], int(np.percentile(g_ys, 95)) + 6)
            tight = _evaluate_housing_box(frame, (tx1, ty1, tx2, ty2))
            if tight is not None:
                return tight

    return default_state


def is_luminous_traffic_light(
    frame: np.ndarray | None,
    bbox: Sequence[float],
    class_name: str = "",
) -> bool:
    """Reject non-luminous reflective road-sign false positives while preserving real day/night lights.

    Targets two well-defined Vietnamese road-sign false positives on YOLO-B:
      1. Blue-interior prohibition signs (`Biển cấm đỗ / cấm dừng`) misclassified as `red_light`:
         high saturated blue interior (`blue_ratio >= 0.08`) with no glowing LED core (`v220 < 0.03`).
      2. Square/circular white-with-black-symbol prohibition signs (`Biển cấm rẽ`) misclassified as
         `red_light`: near-square aspect ratio (`0.75 <= h/w <= 1.35`) with matte white + dark-black
         pictogram inside the inner 50% core and negligible inner red glow.
    """
    if frame is None or frame.size == 0 or len(bbox) != 4:
        return True
    state = _canonical_signal_color(class_name)
    if state != "red":
        return True
    fh, fw = frame.shape[:2]
    x1 = max(0, min(fw - 1, int(round(float(bbox[0])))))
    y1 = max(0, min(fh - 1, int(round(float(bbox[1])))))
    x2 = max(x1 + 1, min(fw, int(round(float(bbox[2])))))
    y2 = max(y1 + 1, min(fh, int(round(float(bbox[3])))))
    bw, bh = x2 - x1, y2 - y1
    if bw < 8 or bh < 8:
        return True
    patch = frame[y1:y2, x1:x2]
    if patch.size == 0:
        return True

    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    s_ch = hsv[:, :, 1]
    v_ch = hsv[:, :, 2]
    b_ch = patch[:, :, 0].astype(np.float32)
    g_ch = patch[:, :, 1].astype(np.float32)
    r_ch = patch[:, :, 2].astype(np.float32)

    blue_dom = float(np.mean((b_ch > r_ch + 25.0) & (b_ch > g_ch + 15.0) & (s_ch >= 60)))
    bright_v220 = float(np.mean(v_ch >= 220))
    # Rule 1: Blue-filled road sign (e.g. No Parking / No Stopping) has >= 8% saturated blue and no glowing bulb.
    if blue_dom >= 0.08 and bright_v220 < 0.03:
        return False

    # Rule 2: Circular red-rimmed prohibition sign with white background and black arrow/vehicle pictogram.
    aspect = bh / float(max(1, bw))
    if 0.75 <= aspect <= 1.35 and bw >= 24 and bh >= 24:
        ix1, ix2 = int(bw * 0.22), int(bw * 0.78)
        iy1, iy2 = int(bh * 0.22), int(bh * 0.78)
        inner = patch[iy1:iy2, ix1:ix2]
        if inner.size > 0:
            ihsv = cv2.cvtColor(inner, cv2.COLOR_BGR2HSV)
            ih, is_, iv = ihsv[:, :, 0], ihsv[:, :, 1], ihsv[:, :, 2]
            ir = inner[:, :, 2].astype(np.float32)
            ig = inner[:, :, 1].astype(np.float32)
            white_ratio = float(np.mean((is_ <= 48) & (iv >= 165)))
            black_ratio = float(np.mean(iv <= 85))
            inner_red = float(np.mean(((ih <= 14) | (ih >= 160)) & (is_ >= 70) & (iv >= 140) & ((ir - ig) >= 40.0)))
            if white_ratio >= 0.25 and black_ratio >= 0.10 and inner_red < 0.08:
                return False

    return True


def _box_iou_and_ios(
    box_a: Sequence[float],
    box_b: Sequence[float],
) -> tuple[float, float]:
    ax1, ay1, ax2, ay2 = (float(v) for v in box_a)
    bx1, by1, bx2, by2 = (float(v) for v in box_b)
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0, 0.0
    area_a = max(1e-6, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1e-6, (bx2 - bx1) * (by2 - by1))
    iou = inter / max(1e-6, area_a + area_b - inter)
    ios = inter / min(area_a, area_b)
    return iou, ios


def suppress_overlapping_signal_detections(
    detections: Sequence[Any],
    *,
    iou_threshold: float = 0.35,
    ios_threshold: float = 0.60,
) -> list[Any]:
    """Class-agnostic NMS across red/yellow/green signal boxes so duplicates never stack on one housing."""
    if len(detections) <= 1:
        return list(detections)
    ranked = sorted(
        detections,
        key=lambda d: float(getattr(d, "confidence", 0.0) if not isinstance(d, dict) else d.get("confidence", 0.0)),
        reverse=True,
    )
    kept: list[Any] = []
    for cand in ranked:
        cbox = getattr(cand, "bbox", None) if not isinstance(cand, dict) else cand.get("bbox")
        if not cbox or len(cbox) != 4:
            continue
        duplicate = False
        for prev in kept:
            pbox = getattr(prev, "bbox", None) if not isinstance(prev, dict) else prev.get("bbox")
            if not pbox or len(pbox) != 4:
                continue
            iou, ios = _box_iou_and_ios(cbox, pbox)
            if iou >= iou_threshold or ios >= ios_threshold:
                duplicate = True
                break
        if not duplicate:
            kept.append(cand)
    return kept
