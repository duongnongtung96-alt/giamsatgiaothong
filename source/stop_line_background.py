"""Stop-line candidates from the temporal-median road background (Task 14F).

YOLO-D alone is weak on the supplied footage (confidence 0.01-0.4, many far-away false lines).  A
vehicle-free *temporal median* of the sampled frames removes moving traffic, so the painted stop bar
(a bright, thin, long, solid, nearly horizontal structure in the lower road area) can be isolated
with a vertical top-hat + long horizontal opening.  Zebra crossings are rejected by solidity
(fill ratio along the bar) and by the fact that their stripes are separated by dark gaps.

This module only produces CANDIDATES.  They are promoted to a validated stop-line elsewhere, and only
together with trajectory / direction / signal evidence.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np


def estimate_stop_line_candidates(
    median_gray: np.ndarray,
    *,
    min_y_ratio: float = 0.30,
    max_candidates: int = 6,
    road_roi: tuple[int, ...] | list[int] | None = None,
) -> list[dict[str, Any]]:
    if median_gray is None or median_gray.ndim != 2:
        return []
    h, w = median_gray.shape
    if h < 120 or w < 160:
        return []
    blur = cv2.GaussianBlur(median_gray, (5, 5), 0)
    k = max(9, int(round(h * 0.07)) | 1)
    tophat = cv2.morphologyEx(blur, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (1, k)))
    # Ignore everything above the minimum road depth and the very border rows.
    y0 = int(h * min_y_ratio)
    region = tophat.copy()
    region[:y0, :] = 0
    region[:, :2] = 0
    region[:, -2:] = 0
    road_mask: np.ndarray | None = None
    if road_roi is not None and len(road_roi) >= 6:
        pts = np.asarray(list(zip(road_roi[::2], road_roi[1::2])), dtype=np.int32)
        road_mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(road_mask, [pts], 255)
        road_mask[:y0, :] = 0
        region = cv2.bitwise_and(region, region, mask=road_mask)
        vals = region[road_mask > 0]
        thr = max(10.0, float(np.percentile(vals, 88.0))) if vals.size > 0 else 28.0
    else:
        vals = region[y0:, :]
        thr = max(28.0, float(np.percentile(vals, 97.0)))
    mask = (region >= thr).astype(np.uint8) * 255
    close_w = max(5, int(w * 0.012))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (close_w, 3)))
    open_w = max(15, int(w * (0.12 if road_mask is not None else 0.10)))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (open_w, 1)))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out: list[dict[str, Any]] = []
    min_solidity = 0.85 if road_mask is not None else 0.80
    for idx in range(1, n):
        _x, _y, bw, bh, _area = stats[idx]
        if bw < w * (0.12 if road_mask is not None else 0.10) or bh > h * 0.10 or bw < 5 * max(1, bh):
            continue
        ys, xs = np.where(labels == idx)
        # Solidity along the bar: fraction of columns inside [x, x+bw) that contain the structure.
        columns = np.unique(xs)
        solidity = len(columns) / float(max(1, bw))
        if solidity < min_solidity:
            continue  # broken stripes => zebra crossing / dashed marking
        vx, vy, x0, y0f = cv2.fitLine(np.column_stack([xs, ys]).astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01).ravel()
        if abs(vx) < 1e-6:
            continue
        slope = vy / vx
        if abs(slope) > 0.22:  # more than ~12 degrees from horizontal
            continue
        xa, xb = float(xs.min()), float(xs.max())
        ya = float(y0f + slope * (xa - x0))
        yb = float(y0f + slope * (xb - x0))
        contrast = float(np.mean(tophat[ys, xs]))
        score = (bw / w) * min(1.0, contrast / 60.0) * solidity
        out.append({
            "endpoints": [int(round(xa)), int(round(ya)), int(round(xb)), int(round(yb))],
            "length_px": float(bw),
            "thickness_px": float(bh),
            "solidity": round(float(solidity), 3),
            "contrast": round(contrast, 1),
            "score": round(float(score), 4),
            "source": "background_paint",
        })
    out.sort(key=lambda c: c["score"], reverse=True)
    return out[:max_candidates]
