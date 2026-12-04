"""Three-layer vehicle filtering and tracking: Detection Filter, ByteTrack, Tracking Filter."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
import math
from typing import Any, Sequence

import numpy as np

from source.detection_types import Detection


VALID_DIRECTIONS = {"up", "down", "left", "right"}
VEHICLE_CLASSES = {"car", "motorcycle", "motorbike", "truck", "bus"}
_OPPOSITE_DIRECTION = {"up": "down", "down": "up", "left": "right", "right": "left"}
DEFAULT_MIN_BOX_OVERLAP_RATIO = 0.30
DEFAULT_MIN_BOTTOM_OVERLAP_RATIO = 0.05
DEFAULT_STRONG_OVERLAP_RATIO = 0.50


@dataclass(frozen=True, slots=True)
class RoiEvaluation:
    """Unified ROI polygon + bounding box membership evaluation used by Layer 1 and Layer 2."""

    center_in: bool
    bottom_center_in: bool
    overlap_ratio: float
    accepted: bool
    rejection_reason: str | None = None


def _is_finite_number(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _point_on_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float, eps: float = 1e-6) -> bool:
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if abs(cross) > eps * max(1.0, math.hypot(bx - ax, by - ay)):
        return False
    return (
        min(ax, bx) - eps <= px <= max(ax, bx) + eps
        and min(ay, by) - eps <= py <= max(ay, by) + eps
    )


def point_in_roi(lane_roi: tuple[int, ...] | list[int] | None, x: float, y: float) -> bool:
    """Return whether a source-frame point is inside or on the boundary of a rectangle or polygon."""
    if not lane_roi or len(lane_roi) < 4 or not (_is_finite_number(x) and _is_finite_number(y)):
        return False
    fx, fy = float(x), float(y)
    if len(lane_roi) == 4:
        x1, y1, x2, y2 = (float(v) for v in lane_roi)
        return x1 <= fx <= x2 and y1 <= fy <= y2
    if len(lane_roi) < 6 or len(lane_roi) % 2:
        return False
    points = [(float(lane_roi[i]), float(lane_roi[i + 1])) for i in range(0, len(lane_roi), 2)]
    inside = False
    previous = points[-1]
    for current in points:
        if _point_on_segment(fx, fy, previous[0], previous[1], current[0], current[1]):
            return True
        if (current[1] > fy) != (previous[1] > fy):
            crossing_x = (previous[0] - current[0]) * (fy - current[1]) / (previous[1] - current[1]) + current[0]
            if fx < crossing_x:
                inside = not inside
        previous = current
    return inside


def _roi_bounds(roi: tuple[int, ...] | list[int]) -> tuple[float, float, float, float]:
    if len(roi) == 4:
        return float(roi[0]), float(roi[1]), float(roi[2]), float(roi[3])
    xs = [float(v) for v in roi[::2]]
    ys = [float(v) for v in roi[1::2]]
    return min(xs), min(ys), max(xs), max(ys)


def _polygon_area(points: Sequence[tuple[float, float]]) -> float:
    if len(points) < 3:
        return 0.0
    total = 0.0
    count = len(points)
    for index in range(count):
        x1, y1 = points[index]
        x2, y2 = points[(index + 1) % count]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


def _is_valid_roi(roi: tuple[int, ...] | list[int] | None) -> bool:
    if not roi or len(roi) < 4:
        return False
    if not all(_is_finite_number(v) for v in roi):
        return False
    if len(roi) == 4:
        return bool(float(roi[0]) < float(roi[2]) and float(roi[1]) < float(roi[3]))
    if len(roi) < 6 or len(roi) % 2 != 0:
        return False
    points = [(float(roi[i]), float(roi[i + 1])) for i in range(0, len(roi), 2)]
    return len(set(points)) >= 3 and _polygon_area(points) > 1e-6


def _clip_polygon_halfplane(
    polygon: list[tuple[float, float]],
    inside_fn: Any,
    intersect_fn: Any,
) -> list[tuple[float, float]]:
    if not polygon:
        return []
    output: list[tuple[float, float]] = []
    prev = polygon[-1]
    prev_in = inside_fn(prev)
    for curr in polygon:
        curr_in = inside_fn(curr)
        if curr_in:
            if not prev_in:
                output.append(intersect_fn(prev, curr))
            output.append(curr)
        elif prev_in:
            output.append(intersect_fn(prev, curr))
        prev = curr
        prev_in = curr_in
    return output


def _clip_polygon_to_bbox(
    polygon: Sequence[tuple[float, float]],
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> list[tuple[float, float]]:
    """Exact Sutherland-Hodgman clipping of an arbitrary polygon against an axis-aligned bbox."""
    pts = list(polygon)

    def _ix_x(a: tuple[float, float], b: tuple[float, float], edge_x: float) -> tuple[float, float]:
        dx = b[0] - a[0]
        if abs(dx) < 1e-12:
            return (edge_x, a[1])
        t = (edge_x - a[0]) / dx
        return (edge_x, a[1] + t * (b[1] - a[1]))

    def _ix_y(a: tuple[float, float], b: tuple[float, float], edge_y: float) -> tuple[float, float]:
        dy = b[1] - a[1]
        if abs(dy) < 1e-12:
            return (a[0], edge_y)
        t = (edge_y - a[1]) / dy
        return (a[0] + t * (b[0] - a[0]), edge_y)

    pts = _clip_polygon_halfplane(pts, lambda p: p[0] >= x1, lambda a, b: _ix_x(a, b, x1))
    pts = _clip_polygon_halfplane(pts, lambda p: p[0] <= x2, lambda a, b: _ix_x(a, b, x2))
    pts = _clip_polygon_halfplane(pts, lambda p: p[1] >= y1, lambda a, b: _ix_y(a, b, y1))
    pts = _clip_polygon_halfplane(pts, lambda p: p[1] <= y2, lambda a, b: _ix_y(a, b, y2))
    return pts


def bbox_roi_overlap_ratio(bbox: tuple[float, float, float, float], roi: tuple[int, ...] | list[int]) -> float:
    """Compute exact geometric intersection area / bounding-box area for a rect or polygon ROI."""
    if not bbox or len(bbox) != 4 or not all(_is_finite_number(v) for v in bbox):
        return 0.0
    if not _is_valid_roi(roi):
        return 0.0
    x1, y1, x2, y2 = (float(v) for v in bbox)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    bbox_area = (x2 - x1) * (y2 - y1)
    if bbox_area <= 1e-12:
        return 0.0
    rx1, ry1, rx2, ry2 = _roi_bounds(roi)
    if x2 <= rx1 or x1 >= rx2 or y2 <= ry1 or y1 >= ry2:
        return 0.0
    if len(roi) == 4:
        ix1, iy1 = max(x1, rx1), max(y1, ry1)
        ix2, iy2 = min(x2, rx2), min(y2, ry2)
        inter_area = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    else:
        poly = [(float(roi[i]), float(roi[i + 1])) for i in range(0, len(roi), 2)]
        clipped = _clip_polygon_to_bbox(poly, x1, y1, x2, y2)
        inter_area = _polygon_area(clipped)
    ratio = inter_area / bbox_area
    if not math.isfinite(ratio):
        return 0.0
    return max(0.0, min(1.0, ratio))


def evaluate_bbox_in_roi(
    bbox: tuple[float, float, float, float] | Sequence[float] | None,
    roi: tuple[int, ...] | list[int] | None,
    *,
    min_overlap_ratio: float = DEFAULT_MIN_BOX_OVERLAP_RATIO,
    min_bottom_overlap_ratio: float = DEFAULT_MIN_BOTTOM_OVERLAP_RATIO,
    strong_overlap_ratio: float = DEFAULT_STRONG_OVERLAP_RATIO,
) -> RoiEvaluation:
    """Unified ROI polygon + bounding box membership evaluator shared by Layer 1 and Layer 2.

    Acceptance rules (preserving Layer 1's 0.30 overlap threshold without accepting low-overlap center hits):
    1. Road-contact bottom-center inside ROI with genuine overlap (>= 0.05): ACCEPTED.
    2. Bbox center inside ROI with sufficient polygon overlap (>= min_overlap_ratio, default 0.30): ACCEPTED.
       (Handles edge vehicles whose bottom-center slightly crosses the ROI border, e.g. y2=575 vs ROI y=571.)
    3. Substantial bbox overlap (>= strong_overlap_ratio, default 0.50) even when bottom-center is clipped: ACCEPTED.
    4. Center inside ROI with low overlap (< 0.30) or adjacent-lane box with minor spill: REJECTED.
    """
    if bbox is None or len(bbox) != 4 or not all(_is_finite_number(v) for v in bbox):
        return RoiEvaluation(False, False, 0.0, False, "invalid_bbox")
    x1, y1, x2, y2 = (float(v) for v in bbox)
    if x2 <= x1 or y2 <= y1:
        return RoiEvaluation(False, False, 0.0, False, "invalid_bbox")
    if not _is_valid_roi(roi):
        return RoiEvaluation(False, False, 0.0, False, "invalid_roi")
    assert roi is not None

    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    bx = cx
    by = y2
    center_in = point_in_roi(roi, cx, cy)
    bottom_center_in = point_in_roi(roi, bx, by)
    overlap_ratio = bbox_roi_overlap_ratio((x1, y1, x2, y2), roi)

    if bottom_center_in and overlap_ratio >= min_bottom_overlap_ratio:
        return RoiEvaluation(center_in, bottom_center_in, overlap_ratio, True, None)
    if center_in and overlap_ratio >= min_overlap_ratio:
        return RoiEvaluation(center_in, bottom_center_in, overlap_ratio, True, None)
    if overlap_ratio >= strong_overlap_ratio:
        return RoiEvaluation(center_in, bottom_center_in, overlap_ratio, True, None)
    # Wide foreground vehicles (e.g. SUVs/MPVs straddling a corridor boundary near the frame bottom)
    # may have one inner wheel contact point strictly inside the lane with >= 35% body overlap
    # before their bottom-center crosses the left/right polygon edge.
    bw = x2 - x1
    if bw >= 180.0 and overlap_ratio >= max(0.32, min_overlap_ratio):
        if point_in_roi(roi, x1 + 0.25 * bw, by) or point_in_roi(roi, x1 + 0.75 * bw, by):
            return RoiEvaluation(center_in, bottom_center_in, overlap_ratio, True, None)

    if overlap_ratio <= 0.0:
        reason = "no_overlap"
    elif center_in:
        reason = "low_overlap_center_only"
    elif bottom_center_in:
        reason = "low_overlap_bottom_only"
    else:
        reason = "low_overlap_outside_bottom"
    return RoiEvaluation(center_in, bottom_center_in, overlap_ratio, False, reason)


def _bbox_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


@dataclass(frozen=True, slots=True)
class DetectionFilterResult:
    """Result of Layer 1 (pre-ByteTrack) detection filtering."""

    kept: list[Detection]
    rejected: list[dict[str, Any]]
    counts: dict[str, int]
    warning: str | None = None


class DetectionFilter:
    """Layer 1: Filter vehicle detections BEFORE ByteTrack using polygon ROI and perspective depth.

    Never uses hardcoded pixel coordinates; all perspective and size checks are
    expressed relative to source frame dimensions and corridor depth.
    """

    def __init__(
        self,
        *,
        lane_roi: tuple[int, ...] | None = None,
        corridor_rois: Sequence[tuple[int, ...]] = (),
        detection_roi: tuple[int, int, int, int] | None = None,
        road_y_min_ratio: float | None = None,
        min_box_overlap_ratio: float = 0.30,
        dedup_iou_threshold: float = 0.78,
        enable_perspective_filter: bool = True,
    ) -> None:
        valid_corridors: list[tuple[int, ...]] = []
        for roi in corridor_rois:
            if _is_valid_roi(roi):
                valid_corridors.append(tuple(int(v) for v in roi))
        if _is_valid_roi(lane_roi):
            lane_tuple = tuple(int(v) for v in lane_roi)  # type: ignore[arg-type]
            if lane_tuple not in valid_corridors:
                valid_corridors.insert(0, lane_tuple)
        self.corridor_rois: tuple[tuple[int, ...], ...] = tuple(valid_corridors)
        self.detection_roi: tuple[int, int, int, int] | None = (
            tuple(int(v) for v in detection_roi) if _is_valid_roi(detection_roi) else None  # type: ignore[assignment]
        )
        self.road_y_min_ratio: float | None = (
            max(0.0, min(0.85, float(road_y_min_ratio))) if road_y_min_ratio is not None else None
        )
        self.min_box_overlap_ratio = float(min_box_overlap_ratio)
        self.dedup_iou_threshold = float(dedup_iou_threshold)
        self.enable_perspective_filter = bool(enable_perspective_filter)

    @property
    def has_spatial_roi(self) -> bool:
        return bool(self.corridor_rois or self.detection_roi is not None)

    @property
    def warning(self) -> str | None:
        if not self.has_spatial_roi:
            return "Chưa có polygon/ROI làn đủ tin cậy; chỉ áp dụng lọc phối cảnh mặt đường, không bật giám sát vi phạm toàn khung hình."
        return None

    def _matches_corridor(self, bbox: tuple[float, float, float, float]) -> int | None:
        best_idx: int | None = None
        best_rank: tuple[bool, float] = (False, -1.0)
        for idx, roi in enumerate(self.corridor_rois):
            evaluation = evaluate_bbox_in_roi(bbox, roi, min_overlap_ratio=self.min_box_overlap_ratio)
            if evaluation.accepted:
                rank = (evaluation.bottom_center_in, evaluation.overlap_ratio)
                if rank > best_rank:
                    best_rank = rank
                    best_idx = idx
        return best_idx

    def _perspective_rejection_reason(
        self,
        bbox: tuple[float, float, float, float],
        width: int,
        height: int,
        *,
        inside_corridor: bool,
    ) -> str | None:
        x1, y1, x2, y2 = bbox
        box_w = x2 - x1
        box_h = y2 - y1
        if box_w <= 1.0 or box_h <= 1.0:
            return "degenerate_box"
        rel_w = box_w / max(1.0, float(width))
        rel_h = box_h / max(1.0, float(height))
        rel_area = rel_w * rel_h
        aspect = box_w / max(1.0, box_h)
        if rel_area > 0.72:
            return "oversized_box"
        if (aspect > 7.5 or aspect < 0.12) and rel_area < 0.02:
            return "extreme_aspect_noise"
        if not self.enable_perspective_filter:
            return None
        by_norm = y2 / max(1.0, float(height))
        if self.road_y_min_ratio is not None and by_norm < self.road_y_min_ratio:
            return "above_road_surface"
        # Tiny background noise at any depth.
        if rel_h < 0.025 and rel_area < 0.0008:
            return "far_background_perspective"
        # Perspective depth gate: keep valid small distant vehicles inside a confirmed corridor
        # (down to rel_h >= 0.030 / rel_area >= 0.0010) while still filtering distant background clutter outside.
        if inside_corridor:
            if by_norm < 0.40 and (rel_h < 0.030 and rel_area < 0.0010):
                return "far_background_perspective"
        else:
            if by_norm < 0.40 and (rel_h < 0.055 and rel_area < 0.0032):
                return "far_background_perspective"
            if by_norm < 0.45 and rel_area < 0.0022:
                return "far_background_perspective"
        return None

    def filter(self, detections: Sequence[Detection], frame_shape: tuple[int, ...]) -> DetectionFilterResult:
        height, width = int(frame_shape[0]), int(frame_shape[1])
        kept_candidates: list[Detection] = []
        rejected: list[dict[str, Any]] = []
        counts: dict[str, int] = {}

        for det in detections:
            if det.class_name not in VEHICLE_CLASSES:
                kept_candidates.append(det)
                continue

            bx = (det.bbox[0] + det.bbox[2]) / 2.0
            by = det.bbox[3]
            reason: str | None = None
            inside_corridor = False

            if self.corridor_rois:
                corridor_idx = self._matches_corridor(det.bbox)
                if corridor_idx is None:
                    reason = "outside_corridor_roi"
                else:
                    inside_corridor = True
            elif self.detection_roi is not None:
                evaluation = evaluate_bbox_in_roi(det.bbox, self.detection_roi, min_overlap_ratio=self.min_box_overlap_ratio)
                if not evaluation.accepted:
                    reason = "outside_detection_roi"

            if reason is None:
                reason = self._perspective_rejection_reason(
                    det.bbox, width, height, inside_corridor=inside_corridor
                )

            if reason is not None:
                counts[reason] = counts.get(reason, 0) + 1
                rejected.append({
                    "class_name": det.class_name,
                    "confidence": round(float(det.confidence), 4),
                    "bbox": [round(float(v), 2) for v in det.bbox],
                    "reason": reason,
                })
                continue
            kept_candidates.append(det)

        # Deduplicate heavily overlapping duplicate vehicle boxes before ByteTrack.
        non_vehicles = [d for d in kept_candidates if d.class_name not in VEHICLE_CLASSES]
        vehicles = sorted(
            (d for d in kept_candidates if d.class_name in VEHICLE_CLASSES),
            key=lambda item: float(item.confidence),
            reverse=True,
        )
        deduped_vehicles: list[Detection] = []
        for det in vehicles:
            if any(_bbox_iou(det.bbox, existing.bbox) >= self.dedup_iou_threshold for existing in deduped_vehicles):
                counts["duplicate_overlap"] = counts.get("duplicate_overlap", 0) + 1
                rejected.append({
                    "class_name": det.class_name,
                    "confidence": round(float(det.confidence), 4),
                    "bbox": [round(float(v), 2) for v in det.bbox],
                    "reason": "duplicate_overlap",
                })
                continue
            deduped_vehicles.append(det)

        return DetectionFilterResult(
            kept=non_vehicles + deduped_vehicles,
            rejected=rejected,
            counts=counts,
            warning=self.warning,
        )


class _FilteredByteTrackInput:
    """Minimal NumPy adapter matching Ultralytics BYTETracker.update() contract."""

    __slots__ = ("xywh", "conf", "cls")

    def __init__(self, xywh: np.ndarray, conf: np.ndarray, cls: np.ndarray) -> None:
        self.xywh = xywh
        self.conf = conf
        self.cls = cls

    def __len__(self) -> int:
        return int(len(self.conf))

    def __getitem__(self, mask: Any) -> "_FilteredByteTrackInput":
        return _FilteredByteTrackInput(self.xywh[mask], self.conf[mask], self.cls[mask])


class PreTrackByteTracker:
    """Persistent Ultralytics BYTETracker instance fed ONLY with post-DetectionFilter vehicles.

    Preserves confidence, class_id, raw_class_name, source-frame xyxy boxes,
    track IDs, lost-track lifecycle (track_buffer=30), and explicit reset()
    between independent videos/cameras.
    """

    def __init__(self, *, frame_rate: float = 30.0, tracker_yaml: str = "bytetrack.yaml") -> None:
        from ultralytics.trackers.byte_tracker import BYTETracker
        from ultralytics.utils import IterableSimpleNamespace, YAML
        from ultralytics.utils.checks import check_yaml

        cfg_data = YAML.load(check_yaml(tracker_yaml))
        self._args = IterableSimpleNamespace(**cfg_data)
        self._frame_rate = max(1, round(float(frame_rate or 30.0)))
        self._tracker = BYTETracker(self._args)

    def reset(self) -> None:
        self._tracker.reset()

    def update(self, detections: Sequence[Detection], frame: np.ndarray | None = None) -> list[Detection]:
        vehicles = [d for d in detections if d.class_name in VEHICLE_CLASSES]
        others = [d for d in detections if d.class_name not in VEHICLE_CLASSES]

        if vehicles:
            xywh = np.array(
                [
                    [
                        (d.bbox[0] + d.bbox[2]) / 2.0,
                        (d.bbox[1] + d.bbox[3]) / 2.0,
                        max(1.0, d.bbox[2] - d.bbox[0]),
                        max(1.0, d.bbox[3] - d.bbox[1]),
                    ]
                    for d in vehicles
                ],
                dtype=np.float32,
            )
            conf = np.array([float(d.confidence) for d in vehicles], dtype=np.float32)
            cls = np.array([float(d.class_id) for d in vehicles], dtype=np.float32)
        else:
            xywh = np.empty((0, 4), dtype=np.float32)
            conf = np.empty((0,), dtype=np.float32)
            cls = np.empty((0,), dtype=np.float32)

        tracker_input = _FilteredByteTrackInput(xywh, conf, cls)
        tracks = self._tracker.update(tracker_input, frame)
        tracked_vehicles: list[Detection] = []
        if tracks is not None and len(tracks) > 0:
            for row in tracks:
                det_idx = int(row[7])
                track_id = int(row[4])
                if not (0 <= det_idx < len(vehicles)) or track_id <= 0:
                    continue
                base = vehicles[det_idx]
                tracked_vehicles.append(replace(base, track_id=track_id))
        return tracked_vehicles + others


@dataclass(frozen=True, slots=True)
class ZoneDecision:
    configured: bool
    inside_lane: bool
    direction: str | None
    allowed: bool
    status: str
    should_forget: bool = False
    roi_evaluation: RoiEvaluation | None = None
    corridor_index: int | None = None

    @property
    def display_eligible(self) -> bool:
        """Whether this tracked vehicle is eligible to be drawn on standard output video."""
        if self.status in {"outside_lane", "opposite_direction", "cross_traffic"}:
            return False
        if self.configured:
            return self.inside_lane
        return True


class VehicleZoneFilter:
    """Layer 2: Tracking Filter classifying tracked movement against one or more same-direction lane ROIs.

    Uses the exact same ``evaluate_bbox_in_roi`` membership contract as Layer 1
    (``DetectionFilter``), eliminating edge-case disagreement between layers.
    Supports either a single ``lane_roi`` or multiple adjacent same-direction
    ``corridor_rois`` in source-frame pixels. Never merges opposing directions.
    """

    def __init__(
        self,
        lane_roi: tuple[int, ...] | None,
        allowed_direction: str | None,
        *,
        corridor_rois: Sequence[tuple[int, ...]] | None = None,
        tracking_direction: str | None = None,
        max_gap_frames: int = 30,
        min_evidence_observations: int = 2,
        min_box_overlap_ratio: float = DEFAULT_MIN_BOX_OVERLAP_RATIO,
        edge_grace_frames: int = 3,
    ) -> None:
        direction = (allowed_direction or "").strip().lower()
        track_dir = (tracking_direction or "").strip().lower()
        valid_corridors: list[tuple[int, ...]] = []
        if corridor_rois:
            for roi in corridor_rois:
                if _is_valid_roi(roi):
                    valid_corridors.append(tuple(int(v) for v in roi))
        if _is_valid_roi(lane_roi):
            lane_tuple = tuple(int(v) for v in lane_roi)  # type: ignore[arg-type]
            if lane_tuple not in valid_corridors:
                valid_corridors.insert(0, lane_tuple)

        self.corridor_rois: tuple[tuple[int, ...], ...] = tuple(valid_corridors)
        self.lane_roi: tuple[int, ...] | None = self.corridor_rois[0] if self.corridor_rois else None
        self.allowed_direction: str | None = direction if direction in VALID_DIRECTIONS else None
        self.tracking_direction: str | None = (
            self.allowed_direction
            if self.allowed_direction is not None
            else (track_dir if track_dir in VALID_DIRECTIONS else None)
        )
        self.max_gap_frames = max(1, int(max_gap_frames))
        self.min_evidence_observations = max(2, int(min_evidence_observations))
        self.min_box_overlap_ratio = float(min_box_overlap_ratio)
        self.edge_grace_frames = max(0, int(edge_grace_frames))
        self._points: dict[int, deque[tuple[int, float, float]]] = {}
        self._confirmed_direction: dict[int, str] = {}
        self._outside_streak: dict[int, int] = {}

    @property
    def configured(self) -> bool:
        return self.lane_roi is not None and self.allowed_direction is not None

    def forget(self, track_id: int) -> None:
        self._points.pop(track_id, None)
        self._confirmed_direction.pop(track_id, None)
        self._outside_streak.pop(track_id, None)

    def inherit_track(self, old_track_id: int, new_track_id: int) -> bool:
        """Carry forward valid trajectory & direction state after verified journey re-association."""
        if old_track_id == new_track_id:
            return False
        old_points = self._points.get(old_track_id)
        old_dir = self._confirmed_direction.get(old_track_id)
        if not old_points and old_dir is None:
            return False
        new_points = self._points.get(new_track_id)
        merged: list[tuple[int, float, float]] = []
        if old_points:
            merged.extend(old_points)
        if new_points:
            for item in new_points:
                if not merged or item[0] > merged[-1][0]:
                    merged.append(item)
        if merged:
            self._points[new_track_id] = deque(merged[-8:], maxlen=8)
        if old_dir is not None and new_track_id not in self._confirmed_direction:
            self._confirmed_direction[new_track_id] = old_dir
        self._outside_streak.pop(new_track_id, None)
        return True

    def _match_corridor(self, bbox: tuple[float, float, float, float]) -> tuple[int | None, tuple[int, ...] | None, RoiEvaluation | None]:
        best_idx: int | None = None
        best_roi: tuple[int, ...] | None = None
        best_eval: RoiEvaluation | None = None
        best_rank: tuple[bool, float] = (False, -1.0)
        last_rejected: RoiEvaluation | None = None
        for idx, roi in enumerate(self.corridor_rois):
            evaluation = evaluate_bbox_in_roi(bbox, roi, min_overlap_ratio=self.min_box_overlap_ratio)
            if evaluation.accepted:
                rank = (evaluation.bottom_center_in, evaluation.overlap_ratio)
                if rank > best_rank:
                    best_rank = rank
                    best_idx = idx
                    best_roi = roi
                    best_eval = evaluation
            else:
                if last_rejected is None or evaluation.overlap_ratio > last_rejected.overlap_ratio:
                    last_rejected = evaluation
        return best_idx, best_roi, (best_eval if best_roi is not None else last_rejected)

    def _handle_outside_lane(
        self,
        track_id: int | None,
        configured: bool,
        roi_eval: RoiEvaluation | None,
    ) -> ZoneDecision:
        should_forget = True
        if track_id is not None and track_id > 0:
            if track_id in self._points or track_id in self._confirmed_direction:
                streak = self._outside_streak.get(track_id, 0) + 1
                self._outside_streak[track_id] = streak
                should_forget = streak > self.edge_grace_frames
                if should_forget:
                    self.forget(track_id)
            else:
                self._outside_streak.pop(track_id, None)
                should_forget = True
        return ZoneDecision(
            configured,
            False,
            None,
            False,
            "outside_lane",
            should_forget=should_forget,
            roi_evaluation=roi_eval,
        )

    def prune_stale(self, frame_index: int) -> int:
        stale = [
            track_id
            for track_id, points in self._points.items()
            if frame_index - points[-1][0] > self.max_gap_frames
        ]
        for track_id in stale:
            self.forget(track_id)
        return len(stale)

    def _classify_movement(self, observed: str, expected: str) -> tuple[bool, str]:
        if observed == expected:
            return True, "allowed_direction"
        if _OPPOSITE_DIRECTION.get(expected) == observed:
            return False, "opposite_direction"
        return False, "cross_traffic"

    def _infer_direction(
        self,
        track_id: int,
        bx: float,
        by: float,
        frame_index: int,
        ref_width: float,
        ref_height: float,
    ) -> str | None:
        history = self._points.get(track_id)
        if history and frame_index - history[-1][0] > self.max_gap_frames:
            self.forget(track_id)
            history = None
        if history is None:
            history = deque(maxlen=8)
            self._points[track_id] = history
        entry = (int(frame_index), bx, by)
        if history and history[-1][0] == entry[0]:
            history[-1] = entry
        else:
            history.append(entry)
        if len(history) < self.min_evidence_observations:
            return None

        _, start_x, start_y = history[0]
        dx, dy = bx - start_x, by - start_y
        min_dx = max(2.0, ref_width * 0.02)
        min_dy = max(2.0, ref_height * 0.02)
        if abs(dx) < min_dx and abs(dy) < min_dy:
            return self._confirmed_direction.get(track_id)
        expected_dir = self.allowed_direction or self.tracking_direction
        # Guard against misclassifying a perspective-angled approaching vehicle (moving strongly
        # in the expected corridor direction with diagonal camera drift) as perpendicular cross_traffic.
        if expected_dir in {"up", "down"}:
            aligned_vertical = (expected_dir == "up" and dy <= -min_dy) or (expected_dir == "down" and dy >= min_dy)
            if aligned_vertical and abs(dx) < 1.75 * abs(dy):
                direction = expected_dir
                self._confirmed_direction[track_id] = direction
                return direction
        elif expected_dir in {"left", "right"}:
            aligned_horizontal = (expected_dir == "left" and dx <= -min_dx) or (expected_dir == "right" and dx >= min_dx)
            if aligned_horizontal and abs(dy) < 1.75 * abs(dx):
                direction = expected_dir
                self._confirmed_direction[track_id] = direction
                return direction

        if abs(dx) >= 1.25 * abs(dy) and abs(dx) >= min_dx:
            direction = "right" if dx > 0 else "left"
        elif abs(dy) >= 1.25 * abs(dx) and abs(dy) >= min_dy:
            direction = "down" if dy > 0 else "up"
        elif abs(dx) >= abs(dy) and abs(dx) >= min_dx:
            direction = "right" if dx > 0 else "left"
        elif abs(dy) >= min_dy:
            direction = "down" if dy > 0 else "up"
        else:
            return self._confirmed_direction.get(track_id)
        self._confirmed_direction[track_id] = direction
        return direction

    def update(
        self,
        track_id: int | None,
        bbox: tuple[float, float, float, float],
        frame_index: int,
    ) -> ZoneDecision:
        bx = (bbox[0] + bbox[2]) / 2.0
        by = bbox[3]

        # When official lane/direction calibration is absent, ViolationEngine stays
        # strictly blocked (configured=False), but if an observed tracking_direction
        # is available we still classify cross-traffic / opposite-direction tracks
        # so they are filtered out from standard display.
        if not self.configured:
            matched_idx = None
            matched_roi = None
            roi_eval = None
            if self.corridor_rois:
                matched_idx, matched_roi, roi_eval = self._match_corridor(bbox)
                if matched_roi is None:
                    return self._handle_outside_lane(track_id, False, roi_eval)
                if track_id is not None:
                    self._outside_streak.pop(track_id, None)
            if self.tracking_direction is not None and track_id is not None and track_id > 0:
                if self.corridor_rois:
                    xs = [coord for roi in self.corridor_rois for coord in roi[::2]]
                    ys = [coord for roi in self.corridor_rois for coord in roi[1::2]]
                    ref_w, ref_h = max(10.0, float(max(xs) - min(xs))), max(10.0, float(max(ys) - min(ys)))
                else:
                    ref_w, ref_h = max(20.0, (bbox[2] - bbox[0]) * 4.0), max(20.0, (bbox[3] - bbox[1]) * 4.0)
                observed = self._infer_direction(track_id, bx, by, frame_index, ref_w, ref_h)
                if observed is not None:
                    _, status = self._classify_movement(observed, self.tracking_direction)
                    if status in {"opposite_direction", "cross_traffic"}:
                        return ZoneDecision(False, bool(self.corridor_rois), observed, False, status, should_forget=True, roi_evaluation=roi_eval, corridor_index=matched_idx)
                    return ZoneDecision(False, bool(self.corridor_rois), observed, False, "needs_lane_and_direction_calibration", roi_evaluation=roi_eval, corridor_index=matched_idx)
            return ZoneDecision(False, False, None, False, "needs_lane_and_direction_calibration", roi_evaluation=roi_eval, corridor_index=matched_idx)

        assert self.allowed_direction is not None
        matched_idx, matched_roi, roi_eval = self._match_corridor(bbox)
        if matched_roi is None:
            return self._handle_outside_lane(track_id, True, roi_eval)
        if track_id is None or track_id <= 0:
            return ZoneDecision(True, True, None, False, "missing_track_id", roi_evaluation=roi_eval, corridor_index=matched_idx)
        self._outside_streak.pop(track_id, None)

        rx1, ry1, rx2, ry2 = _roi_bounds(matched_roi)
        ref_width, ref_height = max(1.0, rx2 - rx1), max(1.0, ry2 - ry1)
        direction = self._infer_direction(track_id, bx, by, frame_index, ref_width, ref_height)
        if direction is None:
            return ZoneDecision(True, True, None, False, "direction_pending", roi_evaluation=roi_eval, corridor_index=matched_idx)
        allowed, status = self._classify_movement(direction, self.allowed_direction)
        return ZoneDecision(
            True,
            True,
            direction,
            allowed,
            status,
            should_forget=(status in {"opposite_direction", "cross_traffic"}),
            roi_evaluation=roi_eval,
            corridor_index=matched_idx,
        )
