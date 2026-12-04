"""Convert YOLO-D segmentation masks into safe, finite stop-line geometry."""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
from typing import Any, Iterable

import cv2
import numpy as np


Point = tuple[int, int]


@dataclass(frozen=True, slots=True)
class StopLineGeometry:
    """A stop-line candidate in source-frame pixel coordinates."""

    endpoints: tuple[int, int, int, int]
    polygon: tuple[Point, ...]
    confidence: float
    source: str
    frame_width: int
    frame_height: int
    status: str = "candidate"
    frame_index: int | None = None
    support_frames: int = 1
    score: float = 0.0
    solidity: float = 1.0
    orientation_deg: float = 0.0
    temporal_consistency: float = 1.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "endpoints": list(self.endpoints),
            "polygon": [list(point) for point in self.polygon],
            "confidence": round(float(self.confidence), 4),
            "source": self.source,
            "frame_width": self.frame_width,
            "frame_height": self.frame_height,
            "status": self.status,
            "frame_index": self.frame_index,
            "support_frames": self.support_frames,
            "score": round(float(self.score), 4),
            "solidity": round(float(self.solidity), 4),
            "orientation_deg": round(float(self.orientation_deg), 2),
            "temporal_consistency": round(float(self.temporal_consistency), 4),
        }


def _polygon_from_result(result: Any, index: int, frame_shape: tuple[int, ...]) -> np.ndarray | None:
    height, width = int(frame_shape[0]), int(frame_shape[1])
    masks = getattr(result, "masks", None)
    polygons = getattr(masks, "xy", None) if masks is not None else None
    if polygons is not None and index < len(polygons):
        polygon = np.asarray(polygons[index], dtype=np.float32).reshape(-1, 2)
        if len(polygon) >= 3:
            return polygon

    data = getattr(masks, "data", None) if masks is not None else None
    if data is None:
        return None
    try:
        mask = data[index]
        if hasattr(mask, "detach"):
            mask = mask.detach().cpu().numpy()
        mask = np.asarray(mask, dtype=np.uint8)
        if mask.ndim == 3:
            mask = mask[0]
        mask = cv2.resize(mask, (width, height), interpolation=cv2.INTER_NEAREST)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contour = max(contours, key=cv2.contourArea, default=None)
        if contour is None:
            return None
        return contour.reshape(-1, 2).astype(np.float32)
    except (IndexError, TypeError, ValueError, cv2.error):
        return None


def _canonical_endpoints(points: np.ndarray) -> tuple[int, int, int, int]:
    centered = points - points.mean(axis=0)
    _, _, vh = np.linalg.svd(centered, full_matrices=False)
    axis = vh[0]
    projections = centered @ axis
    first = points[int(np.argmin(projections))]
    last = points[int(np.argmax(projections))]
    pair = (tuple(np.rint(first).astype(int)), tuple(np.rint(last).astype(int)))
    if pair[0] > pair[1]:
        pair = (pair[1], pair[0])
    return int(pair[0][0]), int(pair[0][1]), int(pair[1][0]), int(pair[1][1])


def _candidate_from_polygon(
    polygon: np.ndarray,
    confidence: float,
    frame_shape: tuple[int, ...],
    *,
    frame_index: int | None,
    source: str,
) -> StopLineGeometry | None:
    height, width = int(frame_shape[0]), int(frame_shape[1])
    polygon = np.asarray(polygon, dtype=np.float32).reshape(-1, 2)
    if len(polygon) < 3:
        return None
    polygon[:, 0] = np.clip(polygon[:, 0], 0, width - 1)
    polygon[:, 1] = np.clip(polygon[:, 1], 0, height - 1)
    area = float(cv2.contourArea(polygon.astype(np.float32)))
    perimeter = float(cv2.arcLength(polygon.astype(np.float32), True))
    frame_area = float(max(1, width * height))
    if area < max(20.0, frame_area * 0.00002) or perimeter < 20.0:
        return None
    # Reject huge non-stop-line blob masks covering >20% of the frame.
    if area > frame_area * 0.20:
        return None
    hull = cv2.convexHull(polygon.astype(np.float32))
    hull_area = float(cv2.contourArea(hull)) if hull is not None and len(hull) >= 3 else area
    solidity = min(1.0, area / max(1.0, hull_area))
    if solidity < 0.30:
        return None
    rect = cv2.minAreaRect(polygon.astype(np.float32))
    rect_width, rect_height = rect[1]
    short_side = max(1.0, min(rect_width, rect_height))
    long_side = max(rect_width, rect_height)
    aspect = long_side / short_side
    if aspect < 1.35 or long_side < max(15.0, width * 0.04):
        return None
    endpoints = _canonical_endpoints(polygon)
    dx_ep = float(endpoints[2] - endpoints[0])
    dy_ep = float(endpoints[3] - endpoints[1])
    length = float(np.hypot(dx_ep, dy_ep))
    if length < max(15.0, width * 0.04):
        return None
    orientation_deg = round(math.degrees(math.atan2(dy_ep, dx_ep)), 2)
    shape_score = min(1.0, aspect / 5.0) * min(1.0, length / max(1.0, width * 0.35)) * (0.6 + 0.4 * solidity)
    score = float(confidence) * (0.65 + 0.35 * shape_score)
    ordered = tuple(tuple(int(value) for value in point) for point in np.rint(polygon).astype(int))
    return StopLineGeometry(
        endpoints=endpoints,
        polygon=ordered,
        confidence=float(confidence),
        source=source,
        frame_width=width,
        frame_height=height,
        frame_index=frame_index,
        score=score,
        solidity=solidity,
        orientation_deg=orientation_deg,
    )


def extract_stop_line_candidates(
    result: Any,
    frame_shape: tuple[int, ...],
    *,
    confidence_threshold: float = 0.25,
    frame_index: int | None = None,
    source: str = "yoloD",
) -> tuple[StopLineGeometry, ...]:
    """Extract mask polygons and derive PCA endpoint segments, never from boxes."""

    masks = getattr(result, "masks", None)
    if masks is None:
        return ()
    boxes = getattr(result, "boxes", None)
    confidences = getattr(boxes, "conf", None) if boxes is not None else None
    count = len(getattr(masks, "xy", None) or getattr(masks, "data", ()))
    candidates: list[StopLineGeometry] = []
    for index in range(count):
        try:
            confidence = float(confidences[index]) if confidences is not None else 1.0
        except (IndexError, TypeError, ValueError):
            confidence = 0.0
        if confidence < confidence_threshold:
            continue
        polygon = _polygon_from_result(result, index, frame_shape)
        if polygon is None:
            continue
        candidate = _candidate_from_polygon(
            polygon,
            confidence,
            frame_shape,
            frame_index=frame_index,
            source=source,
        )
        if candidate is not None:
            candidates.append(candidate)
    return tuple(sorted(candidates, key=lambda item: item.score, reverse=True))


def _endpoint_distance(first: StopLineGeometry, second: StopLineGeometry) -> float:
    a = np.asarray(first.endpoints, dtype=np.float32).reshape(2, 2)
    b = np.asarray(second.endpoints, dtype=np.float32).reshape(2, 2)
    direct = np.linalg.norm(a - b, axis=1).mean()
    reverse = np.linalg.norm(a - b[::-1], axis=1).mean()
    return float(min(direct, reverse))


class StopLineStabilizer:
    """Require repeated, spatially consistent masks before activation."""

    def __init__(self, *, min_support: int = 3, min_confidence: float = 0.35) -> None:
        self.min_support = max(2, int(min_support))
        self.min_confidence = float(min_confidence)
        self._track: list[StopLineGeometry] = []

    def update(self, candidates: Iterable[StopLineGeometry]) -> StopLineGeometry | None:
        ordered = tuple(candidates)
        best = max(ordered, key=lambda item: item.score, default=None)
        if best is None:
            return self.geometry
        if self._track and _endpoint_distance(self._track[-1], best) > max(20.0, 0.06 * best.frame_width):
            self._track.clear()
        self._track.append(best)
        self._track = self._track[-12:]
        return self.geometry

    @property
    def geometry(self) -> StopLineGeometry | None:
        if not self._track:
            return None
        best = max(self._track, key=lambda item: item.score)
        support = len(self._track)
        confidence = float(np.median([item.confidence for item in self._track]))
        if support >= 2:
            dists = [_endpoint_distance(a, b) for a, b in zip(self._track, self._track[1:])]
            max_tol = max(20.0, 0.06 * best.frame_width)
            temporal_consistency = max(0.0, min(1.0, 1.0 - float(np.mean(dists)) / max_tol))
        else:
            temporal_consistency = 0.5
        status = (
            "validated"
            if support >= self.min_support and confidence >= self.min_confidence and temporal_consistency >= 0.55
            else "candidate"
        )
        return replace(
            best,
            status=status,
            support_frames=support,
            confidence=confidence,
            temporal_consistency=temporal_consistency,
        )
