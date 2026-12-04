"""Unified Spatial Intelligence & Selective Detection Layer (Task 13A).

Establishes a single, explicit four-layer spatial model across upload analysis
and live-camera monitoring:
  1. Road ROI (drivable road surface region)
  2. Lane / Enforcement Corridors (direction-aware monitored corridors)
  3. Detection Support Region (broader approach/tracking support region)
  4. Confirmed Enforcement Region (authoritative violation-gating region)

Also provides:
  - CorridorEnforcementBinding: explicit corridor <-> direction <-> signal <-> stop-line linkage
  - assess_vehicle_spatial_context: perspective-aware, multi-feature selective vehicle classifier
  - draw_spatial_intelligence_overlay: full 12-layer diagnostic overlay renderer
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Any, Sequence

import cv2
import numpy as np

from source.vehicle_zones import (
    VEHICLE_CLASSES,
    evaluate_bbox_in_roi,
    point_in_roi,
)

_OPPOSITE_DIR = {"up": "down", "down": "up", "left": "right", "right": "left"}
_VALID_DIRS = {"up", "down", "left", "right"}


@dataclass(frozen=True, slots=True)
class SpatialRegion:
    """Typed, versioned spatial region with explicit provenance and confirmation state."""

    region_type: str  # road_roi | enforcement_corridor | detection_support_region | confirmed_enforcement_region
    region_id: str
    geometry: tuple[int, ...]
    source: str
    status: str
    confidence: float
    confirmation_state: str
    applicable_source_id: str
    associated_corridor_id: str | None
    timestamp: str
    config_version: int = 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "region_type": self.region_type,
            "region_id": self.region_id,
            "geometry": list(self.geometry),
            "source": self.source,
            "status": self.status,
            "confidence": round(float(self.confidence), 4),
            "confirmation_state": self.confirmation_state,
            "applicable_source_id": self.applicable_source_id,
            "associated_corridor_id": self.associated_corridor_id,
            "timestamp": self.timestamp,
            "config_version": int(self.config_version),
        }


@dataclass(frozen=True, slots=True)
class CorridorEnforcementBinding:
    """Explicit relationship binding a monitored corridor to its 4 zones, direction, signal, and stop-line."""

    corridor_id: str
    corridor_role: str
    corridor_polygon: tuple[int, ...]
    allowed_direction: str | None
    signal_cluster_id: str | None
    signal_roi: tuple[int, int, int, int] | None
    signal_status: str
    signal_association_status: str
    stop_line_id: str | None
    stop_line_endpoints: tuple[int, int, int, int] | None
    stop_line_status: str
    stop_line_association_status: str
    enforcement_ready: bool
    blocking_reasons: tuple[str, ...] = ()
    # Task 14A Four-Zone & Provenance Schema (backward-compatible defaults):
    road_roi: tuple[int, ...] | None = None
    lane_roi: tuple[int, ...] | None = None
    detection_corridor: tuple[int, ...] = ()
    stop_line_search_region: tuple[int, ...] | None = None
    post_line_violation_region: tuple[int, ...] | None = None
    warning_region: tuple[int, ...] | None = None
    association_status: str = "unlinked"
    geometry_status: str = "candidate"
    confidence: float = 0.0
    source: str = "auto_geometry"
    evidence_frames: tuple[int, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        det_corr = list(self.detection_corridor) if self.detection_corridor else list(self.corridor_polygon)
        lane_poly = list(self.lane_roi) if self.lane_roi is not None else list(self.corridor_polygon)
        sl_seg = list(self.stop_line_endpoints) if self.stop_line_endpoints is not None else None
        return {
            "corridor_id": self.corridor_id,
            "corridor_role": self.corridor_role,
            "corridor_polygon": list(self.corridor_polygon),
            "road_roi": list(self.road_roi) if self.road_roi is not None else None,
            "lane_roi": lane_poly,
            "detection_corridor": det_corr,
            "allowed_direction": self.allowed_direction,
            "signal_cluster_id": self.signal_cluster_id,
            "signal_roi": list(self.signal_roi) if self.signal_roi is not None else None,
            "signal_status": self.signal_status,
            "signal_association_status": self.signal_association_status,
            "stop_line_id": self.stop_line_id,
            "stop_line_endpoints": sl_seg,
            "stop_line_segment": sl_seg,
            "stop_line_status": self.stop_line_status,
            "stop_line_association_status": self.stop_line_association_status,
            "stop_line_search_region": (
                list(self.stop_line_search_region) if self.stop_line_search_region is not None else None
            ),
            "post_line_violation_region": (
                list(self.post_line_violation_region) if self.post_line_violation_region is not None else None
            ),
            "warning_region": list(self.warning_region) if self.warning_region is not None else None,
            "association_status": self.association_status,
            "geometry_status": self.geometry_status,
            "confidence": round(float(self.confidence), 4),
            "source": self.source,
            "evidence_frames": list(self.evidence_frames),
            "enforcement_ready": self.enforcement_ready,
            "blocking_reasons": list(self.blocking_reasons),
        }


@dataclass(frozen=True, slots=True)
class UnifiedSpatialModel:
    """Four-layer spatial intelligence model shared across upload analysis and live monitoring."""

    applicable_source_id: str
    frame_width: int
    frame_height: int
    decision_state: str
    geometry_confirmed: bool
    road_roi: SpatialRegion | None
    enforcement_corridors: tuple[SpatialRegion, ...]
    detection_support_region: SpatialRegion | None
    confirmed_enforcement_region: SpatialRegion | None
    corridor_bindings: tuple[CorridorEnforcementBinding, ...]
    timestamp: str
    config_version: int = 1
    road_topology: str = "unknown"
    candidate_stop_line: tuple[int, int, int, int] | None = None
    candidate_post_line_region: tuple[int, ...] | None = None

    @property
    def has_enforcement_ready_corridor(self) -> bool:
        return any(binding.enforcement_ready for binding in self.corridor_bindings)

    def binding_for_corridor(self, corridor_id: str | None) -> CorridorEnforcementBinding | None:
        if not corridor_id:
            return None
        for binding in self.corridor_bindings:
            if binding.corridor_id == corridor_id:
                return binding
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "applicable_source_id": self.applicable_source_id,
            "frame_width": self.frame_width,
            "frame_height": self.frame_height,
            "decision_state": self.decision_state,
            "geometry_confirmed": self.geometry_confirmed,
            "has_enforcement_ready_corridor": self.has_enforcement_ready_corridor,
            "road_roi": self.road_roi.as_dict() if self.road_roi is not None else None,
            "enforcement_corridors": [region.as_dict() for region in self.enforcement_corridors],
            "detection_support_region": (
                self.detection_support_region.as_dict() if self.detection_support_region is not None else None
            ),
            "confirmed_enforcement_region": (
                self.confirmed_enforcement_region.as_dict() if self.confirmed_enforcement_region is not None else None
            ),
            "corridor_bindings": [binding.as_dict() for binding in self.corridor_bindings],
            "road_topology": self.road_topology,
            "candidate_stop_line": list(self.candidate_stop_line) if self.candidate_stop_line is not None else None,
            "candidate_post_line_region": list(self.candidate_post_line_region) if self.candidate_post_line_region is not None else None,
            "timestamp": self.timestamp,
            "config_version": self.config_version,
        }


@dataclass(frozen=True, slots=True)
class VehicleSpatialAssessment:
    """Rich selective-detection assessment with explicit 5-tier runtime eligibility (Task 13B)."""

    track_id: int | None
    class_name: str
    bbox: tuple[float, float, float, float]
    contact_point: tuple[float, float]
    box_area_ratio: float
    aspect_ratio: float
    road_overlap_ratio: float
    corridor_overlap_ratio: float
    support_overlap_ratio: float
    perspective_scale_status: str
    direction_relation: str
    observed_direction: str | None
    associated_corridor_id: str | None
    object_category: str
    keep_for_tracking: bool
    eligible_for_violation: bool
    reason: str
    # Explicit 5-tier eligibility hierarchy (Task 13B Section 3 A-E):
    # A: raw_detection (always True for assessed YOLO-A vehicle box)
    # B: spatially_eligible (road/monitoring-relevant, excludes noise & off-road/sidewalk)
    # C: tracking_eligible (allowed into corridor TrackLedger & CropBuffer)
    # D: enforcement_eligible (confirmed corridor + aligned direction + stable multi-frame track)
    # E: violation_eligible (enforcement_eligible + corridor signal & stop-line unambiguously linked)
    spatially_eligible: bool = True
    tracking_eligible: bool = True
    enforcement_eligible: bool = False
    violation_eligible: bool = False
    bound_signal_cluster_id: str | None = None
    bound_stop_line_id: str | None = None
    in_post_line_violation_region: bool = False
    in_warning_region: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "class_name": self.class_name,
            "bbox": [round(float(v), 2) for v in self.bbox],
            "contact_point": [round(float(self.contact_point[0]), 2), round(float(self.contact_point[1]), 2)],
            "box_area_ratio": round(float(self.box_area_ratio), 5),
            "aspect_ratio": round(float(self.aspect_ratio), 3),
            "road_overlap_ratio": round(float(self.road_overlap_ratio), 3),
            "corridor_overlap_ratio": round(float(self.corridor_overlap_ratio), 3),
            "support_overlap_ratio": round(float(self.support_overlap_ratio), 3),
            "perspective_scale_status": self.perspective_scale_status,
            "direction_relation": self.direction_relation,
            "observed_direction": self.observed_direction,
            "associated_corridor_id": self.associated_corridor_id,
            "object_category": self.object_category,
            "keep_for_tracking": self.keep_for_tracking,
            "eligible_for_violation": self.eligible_for_violation,
            "spatially_eligible": self.spatially_eligible,
            "tracking_eligible": self.tracking_eligible,
            "enforcement_eligible": self.enforcement_eligible,
            "violation_eligible": self.violation_eligible,
            "bound_signal_cluster_id": self.bound_signal_cluster_id,
            "bound_stop_line_id": self.bound_stop_line_id,
            "in_post_line_violation_region": self.in_post_line_violation_region,
            "in_warning_region": self.in_warning_region,
            "reason": self.reason,
        }


def _expand_rect_from_geometry(
    geometry: Sequence[int] | None,
    width: int,
    height: int,
    *,
    pad_ratio_x: float = 0.08,
    pad_ratio_y: float = 0.08,
) -> tuple[int, int, int, int] | None:
    if not geometry or len(geometry) < 4:
        return None
    if len(geometry) == 4:
        x1, y1, x2, y2 = (int(v) for v in geometry)
    else:
        xs = [int(v) for v in geometry[::2]]
        ys = [int(v) for v in geometry[1::2]]
        x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
    if x2 <= x1 or y2 <= y1:
        return None
    px = max(8, round((x2 - x1) * pad_ratio_x))
    py = max(8, round((y2 - y1) * pad_ratio_y))
    return (
        max(0, x1 - px),
        max(0, y1 - py),
        min(width, x2 + px),
        min(height, y2 + py),
    )


def _polygon_bounds_px(poly: Sequence[int]) -> tuple[int, int, int, int]:
    if len(poly) == 4:
        return int(poly[0]), int(poly[1]), int(poly[2]), int(poly[3])
    xs = [int(v) for v in poly[::2]]
    ys = [int(v) for v in poly[1::2]]
    return min(xs), min(ys), max(xs), max(ys)


def _normalize_poly_pts(poly: Sequence[int]) -> list[tuple[float, float]]:
    if len(poly) == 4:
        x1, y1, x2, y2 = (float(v) for v in poly)
        return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    return [(float(x), float(y)) for x, y in zip(poly[::2], poly[1::2])]


def _poly_x_span_at_y(poly: Sequence[int], y: float) -> tuple[float, float]:
    pts = _normalize_poly_pts(poly)
    xs_at_y: list[float] = []
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if (y1 <= y <= y2) or (y2 <= y <= y1):
            if abs(y2 - y1) < 1e-6:
                xs_at_y.extend([x1, x2])
            else:
                t = (y - y1) / (y2 - y1)
                xs_at_y.append(x1 + t * (x2 - x1))
    if xs_at_y:
        return min(xs_at_y), max(xs_at_y)
    bx1, _by1, bx2, _by2 = _polygon_bounds_px(poly)
    return float(bx1), float(bx2)


def _poly_y_span_at_x(poly: Sequence[int], x: float) -> tuple[float, float]:
    pts = _normalize_poly_pts(poly)
    ys_at_x: list[float] = []
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if (x1 <= x <= x2) or (x2 <= x <= x1):
            if abs(x2 - x1) < 1e-6:
                ys_at_x.extend([y1, y2])
            else:
                t = (x - x1) / (x2 - x1)
                ys_at_x.append(y1 + t * (y2 - y1))
    if ys_at_x:
        return min(ys_at_x), max(ys_at_x)
    _bx1, by1, _bx2, by2 = _polygon_bounds_px(poly)
    return float(by1), float(by2)


def compute_stop_line_search_region(
    corridor_polygon: Sequence[int] | None,
    direction: str | None,
    width: int,
    height: int,
) -> tuple[int, ...] | None:
    """Zone 2: Corridor-bounded stop-line search polygon (never full-frame or opposing lane)."""
    if not corridor_polygon or len(corridor_polygon) < 4:
        return None
    cx1, cy1, cx2, cy2 = _polygon_bounds_px(corridor_polygon)
    cw, ch = max(1, cx2 - cx1), max(1, cy2 - cy1)
    if cw < 12 or ch < 12:
        return None
    d = str(direction or "up").lower()
    if d in {"left", "right"}:
        if d == "left":
            xa = max(0, min(width, int(round(cx1 + 0.16 * cw))))
            xb = max(xa + 4, min(width, int(round(cx2 - 0.04 * cw))))
        else:
            xa = max(0, min(width, int(round(cx1 + 0.04 * cw))))
            xb = max(xa + 4, min(width, int(round(cx2 - 0.16 * cw))))
        ya_top, ya_bot = _poly_y_span_at_x(corridor_polygon, xa)
        yb_top, yb_bot = _poly_y_span_at_x(corridor_polygon, xb)
        return (
            int(xa), int(max(0, min(height, round(ya_top)))),
            int(xb), int(max(0, min(height, round(yb_top)))),
            int(xb), int(max(0, min(height, round(yb_bot)))),
            int(xa), int(max(0, min(height, round(ya_bot)))),
        )
    # Default vertical corridor (up / down)
    if d == "down":
        ya = max(0, min(height, int(round(cy1 + 0.05 * ch))))
        yb = max(ya + 4, min(height, int(round(cy2 - 0.14 * ch))))
    else:
        ya = max(0, min(height, int(round(cy1 + 0.16 * ch))))
        yb = max(ya + 4, min(height, int(round(cy2 - 0.03 * ch))))
    xa_l, xa_r = _poly_x_span_at_y(corridor_polygon, ya)
    xb_l, xb_r = _poly_x_span_at_y(corridor_polygon, yb)
    return (
        int(max(0, min(width, round(xa_l)))), int(ya),
        int(max(0, min(width, round(xa_r)))), int(ya),
        int(max(0, min(width, round(xb_r)))), int(yb),
        int(max(0, min(width, round(xb_l)))), int(yb),
    )


def compute_post_line_violation_region(
    stop_line_endpoints: Sequence[int] | None,
    corridor_polygon: Sequence[int] | None,
    direction: str | None,
    width: int,
    height: int,
) -> tuple[int, ...] | None:
    """Zone 3: Small perspective-scaled polygon immediately behind stop-line along allowed_direction.

    Strictly clipped laterally to the corridor width so it never enters an opposing lane
    or covers the entire intersection. Entering this zone alone NEVER triggers a violation.
    """
    if not stop_line_endpoints or len(stop_line_endpoints) != 4:
        return None
    if not corridor_polygon or len(corridor_polygon) < 4:
        return None
    d = str(direction or "").lower()
    if d not in _VALID_DIRS:
        return None
    sx1, sy1, sx2, sy2 = (float(v) for v in stop_line_endpoints)
    cx1, cy1, cx2, cy2 = _polygon_bounds_px(corridor_polygon)
    cw, ch = max(1.0, float(cx2 - cx1)), max(1.0, float(cy2 - cy1))

    if d in {"up", "down"}:
        # Order endpoints left -> right
        if sx1 > sx2:
            sx1, sy1, sx2, sy2 = sx2, sy2, sx1, sy1
        y_mid = (sy1 + sy2) / 2.0
        cl, cr = _poly_x_span_at_y(corridor_polygon, y_mid)
        # Perspective-aware corridor clipping (small 2% edge tolerance so Zone 3 is never too narrow nor bleeding)
        pad_x = max(2.0, (cr - cl) * 0.02)
        ax1 = max(cl - pad_x, sx1)
        ax2 = min(cr + pad_x, sx2)
        if ax2 - ax1 < 12.0:
            ax1, ax2 = cl, cr
        # Interpolate y along stop-line at ax1, ax2
        seg_dx = sx2 - sx1
        if abs(seg_dx) > 1e-6:
            ay1 = sy1 + ((ax1 - sx1) / seg_dx) * (sy2 - sy1)
            ay2 = sy1 + ((ax2 - sx1) / seg_dx) * (sy2 - sy1)
        else:
            ay1 = ay2 = y_mid
        depth = max(22.0, min(0.20 * ch, 0.22 * float(min(width, height))))
        sign = -1.0 if d == "up" else 1.0
        by1 = max(0.0, min(float(height), ay1 + sign * depth))
        by2 = max(0.0, min(float(height), ay2 + sign * depth))
        # Taper far edge strictly inside corridor polygon at the far y
        bl, br = _poly_x_span_at_y(corridor_polygon, (by1 + by2) / 2.0)
        bx1 = max(bl - pad_x, min(br + pad_x, ax1))
        bx2 = max(bl - pad_x, min(br + pad_x, ax2))
        if bx2 - bx1 < 10.0:
            bx1, bx2 = bl, br
        pts = [
            (ax1, ay1),
            (ax2, ay2),
            (bx2, by2),
            (bx1, by1),
        ]
    else:
        # Order endpoints top -> bottom
        if sy1 > sy2:
            sx1, sy1, sx2, sy2 = sx2, sy2, sx1, sy1
        x_mid = (sx1 + sx2) / 2.0
        ct, cb = _poly_y_span_at_x(corridor_polygon, x_mid)
        pad_y = max(2.0, (cb - ct) * 0.02)
        ay1 = max(ct - pad_y, sy1)
        ay2 = min(cb + pad_y, sy2)
        if ay2 - ay1 < 12.0:
            ay1, ay2 = ct, cb
        seg_dy = sy2 - sy1
        if abs(seg_dy) > 1e-6:
            ax1 = sx1 + ((ay1 - sy1) / seg_dy) * (sx2 - sx1)
            ax2 = sx1 + ((ay2 - sy1) / seg_dy) * (sx2 - sx1)
        else:
            ax1 = ax2 = x_mid
        depth = max(18.0, min(0.18 * cw, 0.20 * float(min(width, height))))
        sign = -1.0 if d == "left" else 1.0
        bx1 = max(0.0, min(float(width), ax1 + sign * depth))
        bx2 = max(0.0, min(float(width), ax2 + sign * depth))
        bt, bb = _poly_y_span_at_x(corridor_polygon, (bx1 + bx2) / 2.0)
        by1 = max(bt - pad_y, min(bb + pad_y, ay1))
        by2 = max(bt - pad_y, min(bb + pad_y, ay2))
        if by2 - by1 < 10.0:
            by1, by2 = bt, bb
        pts = [
            (ax1, ay1),
            (bx1, by1),
            (bx2, by2),
            (ax2, ay2),
        ]

    flat: list[int] = []
    for px, py in pts:
        flat.append(max(0, min(width, int(round(px)))))
        flat.append(max(0, min(height, int(round(py)))))
    # Verify non-degenerate polygon area
    area2 = abs(
        sum(
            flat[2 * i] * flat[2 * ((i + 1) % 4) + 1] - flat[2 * ((i + 1) % 4)] * flat[2 * i + 1]
            for i in range(4)
        )
    )
    return tuple(flat) if area2 >= 64 else None


def compute_warning_region(
    post_line_violation_region: Sequence[int] | None,
    corridor_polygon: Sequence[int] | None,
    direction: str | None,
    width: int,
    height: int,
) -> tuple[int, ...] | None:
    """Zone 4: Post-crossing follow-up warning/tracking region behind Zone 3 (never triggers violation)."""
    if not post_line_violation_region or len(post_line_violation_region) != 8:
        return None
    if not corridor_polygon or len(corridor_polygon) < 4:
        return None
    d = str(direction or "").lower()
    if d not in _VALID_DIRS:
        return None
    cx1, cy1, cx2, cy2 = _polygon_bounds_px(corridor_polygon)
    cw, ch = max(1.0, float(cx2 - cx1)), max(1.0, float(cy2 - cy1))
    vx = [float(v) for v in post_line_violation_region[::2]]
    vy = [float(v) for v in post_line_violation_region[1::2]]

    if d in {"up", "down"}:
        # Far edge of Zone 3 is pts[3]=(vx[3], vy[3]) and pts[2]=(vx[2], vy[2])
        ax1, ay1 = vx[3], vy[3]
        ax2, ay2 = vx[2], vy[2]
        depth = max(20.0, min(0.20 * ch, 0.22 * float(min(width, height))))
        sign = -1.0 if d == "up" else 1.0
        by1 = max(0.0, min(float(height), ay1 + sign * depth))
        by2 = max(0.0, min(float(height), ay2 + sign * depth))
        bl, br = _poly_x_span_at_y(corridor_polygon, (by1 + by2) / 2.0)
        bx1 = max(bl, min(br, ax1))
        bx2 = max(bl, min(br, ax2))
        if bx2 - bx1 < 10.0:
            bx1, bx2 = bl, br
        pts = [(ax1, ay1), (ax2, ay2), (bx2, by2), (bx1, by1)]
    else:
        # Far edge of Zone 3 is pts[1]=(vx[1], vy[1]) and pts[2]=(vx[2], vy[2])
        ax1, ay1 = vx[1], vy[1]
        ax2, ay2 = vx[2], vy[2]
        depth = max(20.0, min(0.20 * cw, 0.22 * float(min(width, height))))
        sign = -1.0 if d == "left" else 1.0
        bx1 = max(0.0, min(float(width), ax1 + sign * depth))
        bx2 = max(0.0, min(float(width), ax2 + sign * depth))
        bt, bb = _poly_y_span_at_x(corridor_polygon, (bx1 + bx2) / 2.0)
        by1 = max(bt, min(bb, ay1))
        by2 = max(bt, min(bb, ay2))
        if by2 - by1 < 10.0:
            by1, by2 = bt, bb
        pts = [(ax1, ay1), (bx1, by1), (bx2, by2), (ax2, ay2)]

    flat: list[int] = []
    for px, py in pts:
        flat.append(max(0, min(width, int(round(px)))))
        flat.append(max(0, min(height, int(round(py)))))
    area2 = abs(
        sum(
            flat[2 * i] * flat[2 * ((i + 1) % 4) + 1] - flat[2 * ((i + 1) % 4)] * flat[2 * i + 1]
            for i in range(4)
        )
    )
    return tuple(flat) if area2 >= 64 else None


def _stopline_overlap_with_corridor_px(
    endpoints_px: Sequence[int],
    corridor_poly_px: Sequence[int],
    direction: str | None,
) -> tuple[float, bool]:
    if len(endpoints_px) != 4 or len(corridor_poly_px) < 4:
        return 0.0, False
    sx1, sy1, sx2, sy2 = (float(v) for v in endpoints_px)
    cx1, cy1, cx2, cy2 = _polygon_bounds_px(corridor_poly_px)
    c_w = max(1.0, float(cx2 - cx1))
    c_h = max(1.0, float(cy2 - cy1))
    if direction in {"left", "right"}:
        ov = max(0.0, min(max(sy1, sy2), float(cy2)) - max(min(sy1, sy2), float(cy1))) / c_h
        mid_x = (sx1 + sx2) / 2.0
        in_span = (cx1 - c_w * 0.08) <= mid_x <= (cx2 + c_w * 0.08)
    else:
        ov = max(0.0, min(max(sx1, sx2), float(cx2)) - max(min(sx1, sx2), float(cx1))) / c_w
        mid_y = (sy1 + sy2) / 2.0
        in_span = (cy1 - c_h * 0.08) <= mid_y <= (cy2 + c_h * 0.08)
    return min(1.0, ov), in_span


def build_spatial_model_from_upload_context(
    context: Any,
    *,
    config_version: int = 1,
) -> UnifiedSpatialModel:
    """Build the unified 4-layer spatial model and corridor enforcement bindings for an upload context."""
    now_iso = context.confirmed_at or datetime.now(timezone.utc).isoformat()
    width, height = int(context.width), int(context.height)
    gate = context.decision_gate
    source_id = str(context.source_path or "upload")
    source_kind = str(context.geometry_source or "auto_geometry")
    statuses = dict(context.geometry_status or {})
    confs = dict(context.geometry_confidence or {})

    # Layer B1: Perspective Road ROI (distinct from raw vehicle_detection_roi envelope;
    # strips pillarbox bars, excludes sidewalks/shopfronts and far-horizon clutter).
    active_box = getattr(context, "active_content_bbox", None)
    if active_box and len(active_box) == 4 and int(active_box[2]) > int(active_box[0]) + 32:
        ax1, ay1, ax2, ay2 = (int(v) for v in active_box)
    else:
        ax1, ay1, ax2, ay2 = 0, 0, width, height
    active_w = max(1, ax2 - ax1)

    road_roi: SpatialRegion | None = None
    road_y_top = (
        max(0, min(height - 1, round(float(context.road_y_min_ratio) * height)))
        if context.road_y_min_ratio is not None
        else (int(context.vehicle_detection_roi[1]) if context.vehicle_detection_roi else None)
    )
    if gate.geometry_confirmed and context.lane_roi is not None and len(context.lane_roi) >= 6:
        lx1, ly1, lx2, ly2 = _polygon_bounds_px(context.lane_roi)
        pad_x = max(12, int(round(active_w * 0.06)))
        pad_top = max(8, int(round(height * 0.04)))
        rx1, rx2 = max(ax1, lx1 - pad_x), min(ax2, lx2 + pad_x)
        ry1, ry2 = max(0, ly1 - pad_top), min(height, max(ly2, height))
        road_poly = (rx1, ry1, rx2, ry1, rx2, ry2, rx1, ry2)
        road_roi = SpatialRegion(
            region_type="road_roi",
            region_id="road_roi_01",
            geometry=road_poly,
            source=source_kind,
            status="estimated",
            confidence=float(confs.get("lane_roi", 1.0)),
            confirmation_state=gate.decision_state,
            applicable_source_id=source_id,
            associated_corridor_id=None,
            timestamp=now_iso,
            config_version=config_version,
        )
    elif road_y_top is not None and road_y_top < height - 4:
        # Unconfirmed perspective road trapezoid: excludes far-horizon background (y < 0.36*H on CCTV)
        # and left/right sidewalks/shopfront parking margins while keeping the full approaching roadway.
        if height >= 420:
            ry1 = max(road_y_top, int(round(height * 0.36)))
            top_left_x = ax1 + int(round(active_w * 0.16))
            top_right_x = ax2 - int(round(active_w * 0.14))
            bot_left_x = ax1 + int(round(active_w * 0.04))
            bot_right_x = ax2 - int(round(active_w * 0.04))
        else:
            ry1 = road_y_top
            top_left_x, top_right_x = ax1, ax2
            bot_left_x, bot_right_x = ax1, ax2
        ry2 = height
        if top_right_x <= top_left_x + 20:
            top_left_x, top_right_x = ax1, ax2
        road_poly = (top_left_x, ry1, top_right_x, ry1, bot_right_x, ry2, bot_left_x, ry2)
        road_roi = SpatialRegion(
            region_type="road_roi",
            region_id="road_roi_01",
            geometry=road_poly,
            source=source_kind,
            status="candidate",
            confidence=float(confs.get("vehicle_detection_roi", 0.0)),
            confirmation_state=gate.decision_state,
            applicable_source_id=source_id,
            associated_corridor_id=None,
            timestamp=now_iso,
            config_version=config_version,
        )

    # Layer B2: Enforcement Corridors (all non-noise directional corridors, or primary confirmed lane_roi).
    enforcement_corridors: list[SpatialRegion] = []
    corridor_entries: list[dict[str, Any]] = []
    for corr in (context.corridor_directions or ()):
        role = str(corr.get("corridor_role") or "secondary")
        poly_px = corr.get("polygon_px") or corr.get("spatial_region")
        if role == "noise_or_insufficient" or not poly_px or len(poly_px) < 6:
            continue
        cid = str(corr.get("corridor_id") or f"corridor_{len(enforcement_corridors) + 1:02d}")
        c_poly = tuple(int(v) for v in poly_px)
        c_status = (
            "confirmed"
            if gate.decision_state == "ADMIN_CONFIRMED" and bool(corr.get("is_primary_corridor"))
            else str(corr.get("status") or "candidate")
        )
        enforcement_corridors.append(
            SpatialRegion(
                region_type="enforcement_corridor",
                region_id=cid,
                geometry=c_poly,
                source=source_kind,
                status=c_status,
                confidence=float(corr.get("lane_confidence") or corr.get("confidence") or 0.0),
                confirmation_state=gate.decision_state,
                applicable_source_id=source_id,
                associated_corridor_id=cid,
                timestamp=now_iso,
                config_version=config_version,
            )
        )
        corridor_entries.append({
            "corridor_id": cid,
            "corridor_role": role,
            "polygon_px": c_poly,
            "direction": corr.get("direction"),
            "status": c_status,
            "is_primary": bool(corr.get("is_primary_corridor")),
        })

    if not corridor_entries and context.lane_roi is not None and len(context.lane_roi) >= 6:
        primary_poly = tuple(int(v) for v in context.lane_roi)
        primary_id = f"corridor_{context.allowed_direction or 'primary'}_01"
        c_status = str(statuses.get("lane_roi", "candidate"))
        enforcement_corridors.append(
            SpatialRegion(
                region_type="enforcement_corridor",
                region_id=primary_id,
                geometry=primary_poly,
                source=source_kind,
                status=c_status,
                confidence=float(confs.get("lane_roi", 0.0)),
                confirmation_state=gate.decision_state,
                applicable_source_id=source_id,
                associated_corridor_id=primary_id,
                timestamp=now_iso,
                config_version=config_version,
            )
        )
        corridor_entries.append({
            "corridor_id": primary_id,
            "corridor_role": "primary",
            "polygon_px": primary_poly,
            "direction": context.allowed_direction,
            "status": c_status,
            "is_primary": True,
        })

    # Layer B3: Detection Support Region (broader than Enforcement Corridor to retain approaching/edge vehicles).
    support_rect: tuple[int, int, int, int] | None = None
    if context.vehicle_detection_roi is not None:
        support_rect = _expand_rect_from_geometry(
            context.vehicle_detection_roi, width, height, pad_ratio_x=0.05, pad_ratio_y=0.05
        )
    elif enforcement_corridors:
        all_xs = [coord for reg in enforcement_corridors for coord in reg.geometry[::2]]
        all_ys = [coord for reg in enforcement_corridors for coord in reg.geometry[1::2]]
        support_rect = _expand_rect_from_geometry(
            (min(all_xs), min(all_ys), max(all_xs), max(all_ys)),
            width,
            height,
            pad_ratio_x=0.12,
            pad_ratio_y=0.12,
        )
    detection_support_region = (
        SpatialRegion(
            region_type="detection_support_region",
            region_id="detection_support_01",
            geometry=support_rect,
            source=source_kind,
            status=str(statuses.get("vehicle_detection_roi", "candidate")),
            confidence=float(confs.get("vehicle_detection_roi", 0.0)),
            confirmation_state=gate.decision_state,
            applicable_source_id=source_id,
            associated_corridor_id=enforcement_corridors[0].region_id if enforcement_corridors else None,
            timestamp=now_iso,
            config_version=config_version,
        )
        if support_rect is not None
        else None
    )

    # Layer B4: Confirmed Enforcement Region (STRICTLY None unless geometry is confirmed!).
    confirmed_enforcement_region: SpatialRegion | None = None
    if gate.geometry_confirmed and gate.lane_roi_enforced and context.lane_roi is not None:
        confirmed_enforcement_region = SpatialRegion(
            region_type="confirmed_enforcement_region",
            region_id="confirmed_enforcement_01",
            geometry=tuple(int(v) for v in context.lane_roi),
            source=source_kind,
            status="confirmed" if gate.decision_state == "ADMIN_CONFIRMED" else "validated",
            confidence=float(confs.get("lane_roi", 1.0)),
            confirmation_state=gate.decision_state,
            applicable_source_id=source_id,
            associated_corridor_id=corridor_entries[0]["corridor_id"] if corridor_entries else None,
            timestamp=now_iso,
            config_version=config_version,
        )

    # Hạng mục F: Explicit Corridor Enforcement Bindings (corridor <-> direction <-> signal <-> stop-line).
    valid_signal_clusters = [
        s for s in (context.signal_clusters or ())
        if str(s.get("geometry_status") or s.get("status") or "") != "rejected"
    ]
    sl_diag = list((context.geometry_candidates or {}).get("stop_line") or ())
    bindings: list[CorridorEnforcementBinding] = []

    for entry in corridor_entries:
        cid = entry["corridor_id"]
        c_role = entry["corridor_role"]
        c_poly = entry["polygon_px"]
        c_dir = entry["direction"]
        is_primary = bool(entry["is_primary"])
        block_reasons: list[str] = []

        # Signal association for THIS corridor (never cross-assign opposing corridors).
        sig_id: str | None = None
        sig_roi_px: tuple[int, int, int, int] | None = None
        sig_status = "unknown"
        sig_assoc_status = "unlinked_no_signal"

        linked_sigs = [s for s in valid_signal_clusters if cid in (s.get("associated_corridor_ids") or [])]
        if linked_sigs:
            chosen = linked_sigs[0]
            sig_id = str(chosen.get("signal_cluster_id") or chosen.get("signal_id"))
            raw_roi = chosen.get("roi_px")
            sig_roi_px = tuple(int(v) for v in raw_roi) if raw_roi and len(raw_roi) == 4 else None
            sig_status = str(chosen.get("geometry_status") or chosen.get("status") or "candidate")
            sig_assoc_status = str(chosen.get("corridor_association_status") or "linked")
        elif is_primary and gate.geometry_confirmed and gate.signal_roi_confirmed and context.signal_roi is not None:
            sig_id = "signal_confirmed_01"
            sig_roi_px = tuple(int(v) for v in context.signal_roi)
            sig_status = str(statuses.get("signal_roi", "confirmed"))
            sig_assoc_status = "linked"
        elif valid_signal_clusters:
            # Valid signals exist, but none cleanly linked to this corridor -> check if ambiguous or misaligned.
            any_ambig = any(s.get("corridor_association_status") == "ambiguous" for s in valid_signal_clusters)
            sig_assoc_status = "ambiguous" if any_ambig else "unlinked_misaligned"

        # Stop-line association for THIS corridor (never assign crosswalk or another branch's line).
        sl_id: str | None = None
        sl_ep: tuple[int, int, int, int] | None = None
        sl_status = "unknown"
        sl_assoc_status = "unlinked_no_stopline"

        if is_primary and gate.geometry_confirmed and gate.stop_line_ready and context.stop_line is not None:
            matched_sl_id = next(
                (str(item.get("stop_line_id")) for item in sl_diag if item.get("stop_line_id") and item.get("geometry_status") in {"validated", "confirmed"}),
                "stopline_confirmed_01",
            )
            sl_id = matched_sl_id
            sl_ep = tuple(int(v) for v in context.stop_line)
            sl_status = str(statuses.get("stop_line", "confirmed"))
            sl_assoc_status = "linked"
        else:
            best_sl = None
            best_ov = 0.0
            for item in sl_diag:
                if item.get("line_classification") == "crosswalk" or item.get("line_type") == "pedestrian_crossing":
                    continue
                if item.get("geometry_status") == "rejected":
                    continue
                ep = item.get("endpoints_px")
                if not ep or len(ep) != 4:
                    continue
                ov, in_span = _stopline_overlap_with_corridor_px(ep, c_poly, c_dir)
                if in_span and ov >= 0.25 and ov > best_ov:
                    best_ov = ov
                    best_sl = item
            if best_sl is not None:
                sl_id = str(best_sl.get("stop_line_id") or "stopline_01")
                sl_ep = tuple(int(v) for v in best_sl["endpoints_px"])
                sl_status = str(best_sl.get("geometry_status") or "candidate")
                sl_assoc_status = "linked" if best_ov >= 0.50 else "partial_overlap"

        if not gate.geometry_confirmed:
            block_reasons.append("geometry_not_confirmed")
        if not is_primary and gate.decision_state == "ADMIN_CONFIRMED":
            block_reasons.append("non_primary_corridor_not_admin_confirmed")
        if c_dir not in _VALID_DIRS:
            block_reasons.append("invalid_corridor_direction")
        if sig_assoc_status != "linked" or sig_status not in {"confirmed", "validated"} or sig_roi_px is None:
            block_reasons.append(f"signal_{sig_assoc_status}")
        if sl_assoc_status != "linked" or sl_status not in {"confirmed", "validated"} or sl_ep is None:
            block_reasons.append(f"stopline_{sl_assoc_status}")

        enforcement_ready = bool(
            not block_reasons
            and gate.is_violation_ready
            and (is_primary or c_role == "primary")
        )
        c_dir_clean = c_dir if c_dir in _VALID_DIRS else None
        sl_search_reg = compute_stop_line_search_region(c_poly, c_dir_clean, width, height)
        post_line_reg = (
            compute_post_line_violation_region(sl_ep, c_poly, c_dir_clean, width, height)
            if sl_ep is not None and c_dir_clean is not None
            else None
        )
        warn_reg = (
            compute_warning_region(post_line_reg, c_poly, c_dir_clean, width, height)
            if post_line_reg is not None and c_dir_clean is not None
            else None
        )
        if sig_assoc_status == "linked" and sl_assoc_status == "linked":
            assoc_status = "linked"
        elif "ambiguous" in {sig_assoc_status, sl_assoc_status}:
            assoc_status = "ambiguous"
        elif sig_assoc_status == "linked" or sl_assoc_status == "linked":
            assoc_status = "partial"
        else:
            assoc_status = "unlinked"
        c_conf = float(confs.get("lane_roi", 0.0)) if is_primary else 0.0
        for reg in enforcement_corridors:
            if reg.region_id == cid:
                c_conf = reg.confidence
                break
        ev_frames = tuple(int(f) for f in (getattr(context, "evidence_frames", None) or ()))
        bindings.append(
            CorridorEnforcementBinding(
                corridor_id=cid,
                corridor_role=c_role,
                corridor_polygon=c_poly,
                allowed_direction=c_dir_clean,
                signal_cluster_id=sig_id,
                signal_roi=sig_roi_px,
                signal_status=sig_status,
                signal_association_status=sig_assoc_status,
                stop_line_id=sl_id,
                stop_line_endpoints=sl_ep,
                stop_line_status=sl_status,
                stop_line_association_status=sl_assoc_status,
                enforcement_ready=enforcement_ready,
                blocking_reasons=tuple(dict.fromkeys(block_reasons)),
                road_roi=road_roi.geometry if road_roi is not None else None,
                lane_roi=c_poly,
                detection_corridor=c_poly,
                stop_line_search_region=sl_search_reg,
                post_line_violation_region=post_line_reg,
                warning_region=warn_reg,
                association_status=assoc_status,
                geometry_status=entry["status"],
                confidence=c_conf,
                source=source_kind,
                evidence_frames=ev_frames,
            )
        )

    cand_sl: tuple[int, int, int, int] | None = None
    cand_z3: tuple[int, ...] | None = None
    if not gate.geometry_confirmed:
        if context.stop_line_candidates:
            cand_sl = tuple(int(v) for v in context.stop_line_candidates[0])
        elif bindings and bindings[0].stop_line_endpoints is not None:
            cand_sl = bindings[0].stop_line_endpoints
        if cand_sl is not None:
            ref_poly = (
                bindings[0].corridor_polygon
                if bindings
                else (road_roi.geometry if road_roi is not None else (0, 0, width, 0, width, height, 0, height))
            )
            ref_dir = (
                bindings[0].allowed_direction
                if bindings and bindings[0].allowed_direction
                else (context.allowed_direction or "up")
            )
            cand_z3 = compute_post_line_violation_region(cand_sl, ref_poly, ref_dir, width, height)

    road_topology = str(getattr(context, "road_topology", "unknown") or "unknown")
    return UnifiedSpatialModel(
        applicable_source_id=source_id,
        frame_width=width,
        frame_height=height,
        decision_state=gate.decision_state,
        geometry_confirmed=gate.geometry_confirmed,
        road_roi=road_roi,
        enforcement_corridors=tuple(enforcement_corridors),
        detection_support_region=detection_support_region,
        confirmed_enforcement_region=confirmed_enforcement_region,
        corridor_bindings=tuple(bindings),
        timestamp=now_iso,
        config_version=config_version,
        road_topology=road_topology,
        candidate_stop_line=cand_sl,
        candidate_post_line_region=cand_z3,
    )


def build_spatial_model_from_camera_zone(
    camera_id: str,
    zone: dict[str, Any] | None,
    width: int,
    height: int,
    *,
    scaled_stop_line: Any | None = None,
    scaled_signal_roi: tuple[int, int, int, int] | None = None,
    scaled_lane_roi: tuple[int, ...] | None = None,
    scaled_detection_roi: tuple[int, int, int, int] | None = None,
) -> UnifiedSpatialModel:
    """Build the unified 4-layer spatial model for an Admin-configured Live Camera."""
    z = dict(zone or {})
    now_iso = str(z.get("updated_at") or datetime.now(timezone.utc).isoformat())
    cfg_version = int(z.get("config_version") or 1)
    direction = str(z.get("allowed_direction") or z.get("direction") or "").strip().lower() or None
    if direction not in _VALID_DIRS:
        direction = None
    stop_enabled = bool(scaled_stop_line is not None and getattr(scaled_stop_line, "enabled", False))
    fully_confirmed = bool(
        stop_enabled
        and scaled_signal_roi is not None
        and scaled_lane_roi is not None
        and direction in _VALID_DIRS
    )
    decision_state = "ADMIN_CONFIRMED" if fully_confirmed else "NEEDS_CONFIRMATION"

    road_geom = scaled_detection_roi or _expand_rect_from_geometry(scaled_lane_roi, width, height, pad_ratio_x=0.10, pad_ratio_y=0.10)
    road_roi = (
        SpatialRegion(
            region_type="road_roi",
            region_id=f"{camera_id}_road_roi",
            geometry=tuple(int(v) for v in road_geom),
            source="camera_zone_config",
            status="confirmed" if fully_confirmed else "candidate",
            confidence=1.0 if fully_confirmed else 0.0,
            confirmation_state=decision_state,
            applicable_source_id=camera_id,
            associated_corridor_id=None,
            timestamp=now_iso,
            config_version=cfg_version,
        )
        if road_geom is not None
        else None
    )

    cid = f"{camera_id}_corridor_01"
    corridors: tuple[SpatialRegion, ...] = ()
    bindings: tuple[CorridorEnforcementBinding, ...] = ()
    confirmed_region: SpatialRegion | None = None

    if scaled_lane_roi is not None and len(scaled_lane_roi) >= 4:
        if len(scaled_lane_roi) == 4:
            lx1, ly1, lx2, ly2 = (int(v) for v in scaled_lane_roi)
            c_poly = (lx1, ly1, lx2, ly1, lx2, ly2, lx1, ly2)
        else:
            c_poly = tuple(int(v) for v in scaled_lane_roi)
        corridors = (
            SpatialRegion(
                region_type="enforcement_corridor",
                region_id=cid,
                geometry=c_poly,
                source="camera_zone_config",
                status="confirmed" if fully_confirmed else "candidate",
                confidence=1.0 if fully_confirmed else 0.0,
                confirmation_state=decision_state,
                applicable_source_id=camera_id,
                associated_corridor_id=cid,
                timestamp=now_iso,
                config_version=cfg_version,
            ),
        )
        sl_ep: tuple[int, int, int, int] | None = None
        if scaled_stop_line is not None and stop_enabled:
            sl_y1 = int(scaled_stop_line.stop_line_y1 if scaled_stop_line.stop_line_y1 is not None else scaled_stop_line.y_for_height(height))
            sl_y2 = int(scaled_stop_line.stop_line_y2 if scaled_stop_line.stop_line_y2 is not None else scaled_stop_line.y_for_height(height))
            sl_ep = (int(scaled_stop_line.stop_line_x1), sl_y1, int(scaled_stop_line.stop_line_x2), sl_y2)
        block_reasons = [] if fully_confirmed else ["camera_zone_not_fully_confirmed"]
        cam_sl_search = compute_stop_line_search_region(c_poly, direction, width, height)
        cam_post_line = (
            compute_post_line_violation_region(sl_ep, c_poly, direction, width, height)
            if sl_ep is not None and direction is not None
            else None
        )
        cam_warn_reg = (
            compute_warning_region(cam_post_line, c_poly, direction, width, height)
            if cam_post_line is not None and direction is not None
            else None
        )
        cam_assoc = "linked" if fully_confirmed else ("partial" if (sl_ep is not None or scaled_signal_roi is not None) else "unlinked")
        bindings = (
            CorridorEnforcementBinding(
                corridor_id=cid,
                corridor_role="primary",
                corridor_polygon=c_poly,
                allowed_direction=direction,
                signal_cluster_id=f"{camera_id}_signal_01" if scaled_signal_roi is not None else None,
                signal_roi=tuple(int(v) for v in scaled_signal_roi) if scaled_signal_roi is not None else None,
                signal_status="confirmed" if (fully_confirmed and scaled_signal_roi is not None) else "unknown",
                signal_association_status="linked" if (fully_confirmed and scaled_signal_roi is not None) else "unlinked_no_signal",
                stop_line_id=f"{camera_id}_stopline_01" if sl_ep is not None else None,
                stop_line_endpoints=sl_ep,
                stop_line_status="confirmed" if sl_ep is not None else "unknown",
                stop_line_association_status="linked" if sl_ep is not None else "unlinked_no_stopline",
                enforcement_ready=fully_confirmed,
                blocking_reasons=tuple(block_reasons),
                road_roi=road_roi.geometry if road_roi is not None else None,
                lane_roi=c_poly,
                detection_corridor=c_poly,
                stop_line_search_region=cam_sl_search,
                post_line_violation_region=cam_post_line,
                warning_region=cam_warn_reg,
                association_status=cam_assoc,
                geometry_status="confirmed" if fully_confirmed else "candidate",
                confidence=1.0 if fully_confirmed else 0.0,
                source="camera_zone_config",
                evidence_frames=(),
            ),
        )
        if fully_confirmed:
            confirmed_region = SpatialRegion(
                region_type="confirmed_enforcement_region",
                region_id=f"{camera_id}_confirmed_01",
                geometry=c_poly,
                source="camera_zone_config",
                status="confirmed",
                confidence=1.0,
                confirmation_state="ADMIN_CONFIRMED",
                applicable_source_id=camera_id,
                associated_corridor_id=cid,
                timestamp=now_iso,
                config_version=cfg_version,
            )

    support_rect = _expand_rect_from_geometry(
        scaled_detection_roi or scaled_lane_roi, width, height, pad_ratio_x=0.06, pad_ratio_y=0.06
    )
    support_region = (
        SpatialRegion(
            region_type="detection_support_region",
            region_id=f"{camera_id}_support_01",
            geometry=support_rect,
            source="camera_zone_config",
            status="confirmed" if fully_confirmed else "candidate",
            confidence=1.0 if fully_confirmed else 0.0,
            confirmation_state=decision_state,
            applicable_source_id=camera_id,
            associated_corridor_id=cid if corridors else None,
            timestamp=now_iso,
            config_version=cfg_version,
        )
        if support_rect is not None
        else None
    )

    return UnifiedSpatialModel(
        applicable_source_id=camera_id,
        frame_width=width,
        frame_height=height,
        decision_state=decision_state,
        geometry_confirmed=fully_confirmed,
        road_roi=road_roi,
        enforcement_corridors=corridors,
        detection_support_region=support_region,
        confirmed_enforcement_region=confirmed_region,
        corridor_bindings=bindings,
        road_topology=str(z.get("road_topology") or "unknown"),
        timestamp=now_iso,
        config_version=cfg_version,
    )


def assess_vehicle_spatial_context(
    bbox: tuple[float, float, float, float] | Sequence[float],
    frame_shape: tuple[int, ...],
    spatial_model: UnifiedSpatialModel,
    *,
    class_name: str = "car",
    track_id: int | None = None,
    observed_direction: str | None = None,
    seen_frames: int = 1,
    outside_grace_active: bool = False,
) -> VehicleSpatialAssessment:
    """Evaluate a vehicle detection/track against the 4-layer spatial model & perspective scale.

    Distinguishes all 10 operational vehicle categories without relying on YOLO confidence alone
    and without dropping valid vehicles on unconfirmed uploads.
    """
    height, width = max(1, int(frame_shape[0])), max(1, int(frame_shape[1]))
    x1, y1, x2, y2 = (float(v) for v in bbox)
    bw = max(0.0, x2 - x1)
    bh = max(0.0, y2 - y1)
    contact_point = ((x1 + x2) / 2.0, y2)
    rel_w = bw / width
    rel_h = bh / height
    box_area_ratio = rel_w * rel_h
    aspect_ratio = (bw / bh) if bh > 1e-6 else 0.0

    # Perspective-aware size & aspect ratio check (resolution-independent).
    by_norm = max(0.0, min(1.0, y2 / height))
    expected_min_h = 0.015 + 0.045 * max(0.0, by_norm - 0.15)
    if bw <= 1.0 or bh <= 1.0:
        scale_status = "too_small_noise"
    elif box_area_ratio > 0.72:
        scale_status = "oversized_noise"
    elif (aspect_ratio > 6.5 or aspect_ratio < 0.14) and box_area_ratio < 0.03:
        scale_status = "extreme_aspect_noise"
    elif rel_h < 0.014 or box_area_ratio < 0.00020:
        scale_status = "too_small_noise"
    elif by_norm < 0.45 and rel_h < 0.075:
        scale_status = "distant_valid" if rel_h >= expected_min_h * 0.75 else "too_small_noise"
    elif rel_h < expected_min_h * 0.45 and by_norm > 0.65:
        scale_status = "too_small_noise"
    else:
        scale_status = "normal"

    # Evaluate overlap against Road ROI, Detection Support Region, and Enforcement Corridors.
    road_eval = (
        evaluate_bbox_in_roi((x1, y1, x2, y2), spatial_model.road_roi.geometry)
        if spatial_model.road_roi is not None
        else None
    )
    support_eval = (
        evaluate_bbox_in_roi((x1, y1, x2, y2), spatial_model.detection_support_region.geometry)
        if spatial_model.detection_support_region is not None
        else None
    )
    road_overlap = road_eval.overlap_ratio if road_eval is not None else 1.0
    support_overlap = support_eval.overlap_ratio if support_eval is not None else 1.0

    best_binding: CorridorEnforcementBinding | None = None
    best_corr_eval = None
    best_rank = (-1, False, -1.0)
    for binding in spatial_model.corridor_bindings:
        ev = evaluate_bbox_in_roi((x1, y1, x2, y2), binding.corridor_polygon)
        if ev.accepted:
            dir_bonus = 1 if (observed_direction and binding.allowed_direction == observed_direction) else 0
            role_bonus = 1 if binding.corridor_role == "primary" else 0
            rank = (dir_bonus * 2 + role_bonus, ev.bottom_center_in, ev.overlap_ratio)
            if rank > best_rank:
                best_rank = rank
                best_binding = binding
                best_corr_eval = ev
        elif best_corr_eval is None or ev.overlap_ratio > best_corr_eval.overlap_ratio:
            best_corr_eval = ev

    corridor_overlap = best_corr_eval.overlap_ratio if best_corr_eval is not None else 0.0
    in_corridor = best_binding is not None
    edge_of_corridor = bool(
        in_corridor
        and best_corr_eval is not None
        and (not best_corr_eval.bottom_center_in or best_corr_eval.overlap_ratio < 0.60)
    )

    # Direction relation relative to primary/matched corridor.
    ref_binding = best_binding or (spatial_model.corridor_bindings[0] if spatial_model.corridor_bindings else None)
    expected_dir = ref_binding.allowed_direction if ref_binding is not None else None
    if observed_direction in _VALID_DIRS and expected_dir in _VALID_DIRS:
        if observed_direction == expected_dir:
            dir_relation = "same_direction"
        elif _OPPOSITE_DIR.get(expected_dir) == observed_direction:
            dir_relation = "opposite_direction"
        else:
            dir_relation = "cross_traffic"
    else:
        dir_relation = "pending_unknown"

    # Classify into the 10 explicit operational categories.
    if scale_status in {"too_small_noise", "oversized_noise", "extreme_aspect_noise"}:
        category = "noise_box"
        reason = scale_status
    elif track_id is not None and seen_frames <= 1 and not in_corridor and road_overlap < 0.25:
        category = "unstable_detection"
        reason = "single_frame_off_corridor_detection"
    elif spatial_model.road_roi is not None and road_eval is not None and not road_eval.accepted and not in_corridor:
        category = "off_road_or_sidewalk"
        reason = "outside_road_roi"
    elif not in_corridor and height >= 420 and by_norm < 0.38 and rel_h < 0.11:
        # Far-background vehicles beyond the foreground approach monitoring depth (not inside any
        # monitored corridor) are excluded from normal display & TrackLedger (TC04).
        category = "off_road_or_sidewalk"
        reason = "distant_beyond_monitoring_scope"
    elif outside_grace_active and not in_corridor:
        category = "occluded_grace"
        reason = "temporary_occlusion_or_boundary_grace"
    elif not in_corridor and spatial_model.corridor_bindings:
        if dir_relation == "opposite_direction":
            category = "opposing_lane"
            reason = "outside_corridor_opposing_direction"
        elif dir_relation == "cross_traffic":
            category = "cross_traffic"
            reason = "outside_corridor_cross_traffic"
        else:
            category = "off_road_or_sidewalk" if road_overlap < 0.20 else "corridor_pending"
            reason = "outside_corridor_support_retained" if category == "corridor_pending" else "outside_monitored_road_corridor"
    elif dir_relation == "opposite_direction":
        category = "opposing_lane"
        reason = "opposite_direction_in_corridor"
    elif dir_relation == "cross_traffic":
        category = "cross_traffic"
        reason = "cross_traffic_in_corridor"
    elif dir_relation == "pending_unknown":
        category = "distant_valid" if scale_status == "distant_valid" else "corridor_pending"
        reason = "direction_pending_multi_frame_evidence"
    elif scale_status == "distant_valid":
        category = "distant_valid"
        reason = "distant_vehicle_valid_by_perspective"
    elif edge_of_corridor:
        category = "corridor_edge_valid"
        reason = "valid_corridor_edge_vehicle"
    else:
        category = "corridor_aligned"
        reason = "aligned_in_monitored_corridor"

    # 5-Tier Eligibility Hierarchy (Task 13B Section 3 A-E):
    # Tier B: Spatially eligible (relevant to road/monitoring area; excludes noise, off-road/sidewalk, unstable off-road)
    spatially_eligible = category not in {"noise_box", "off_road_or_sidewalk", "unstable_detection"}

    # Tier C: Tracking eligible (allowed into corridor TrackLedger & CropBuffer;
    # excludes noise, off-road/sidewalk, opposing_lane, and cross_traffic from primary corridor ledger,
    # while ALWAYS preserving corridor_aligned, corridor_edge_valid, distant_valid, corridor_pending, occluded_grace!)
    tracking_eligible = bool(
        spatially_eligible
        and category not in {"opposing_lane", "cross_traffic"}
    )

    # Display/public-analysis keep flag: exclude noise & off-road/sidewalk/far-beyond-scope boxes
    # even on unconfirmed uploads, while preserving valid road vehicles (including stopped vehicles
    # waiting in lane). Confirmed enforcement mode strictly requires tracking_eligible.
    if category in {"noise_box", "off_road_or_sidewalk", "unstable_detection"}:
        keep_for_tracking = False
    elif not spatial_model.geometry_confirmed:
        keep_for_tracking = spatially_eligible
    else:
        keep_for_tracking = tracking_eligible

    # Tier D: Enforcement eligible (confirmed region + corridor aligned + same direction + stable multi-frame track)
    enforcement_eligible = bool(
        spatial_model.geometry_confirmed
        and spatial_model.confirmed_enforcement_region is not None
        and best_binding is not None
        and best_binding.corridor_role == "primary"
        and category in {"corridor_aligned", "corridor_edge_valid", "distant_valid"}
        and dir_relation == "same_direction"
        and (track_id is not None and track_id > 0)
        and seen_frames >= 2
    )

    # Tier E: Violation eligible (enforcement_eligible + bound corridor has linked signal & stop-line & enforcement_ready)
    violation_eligible = bool(
        enforcement_eligible
        and best_binding is not None
        and best_binding.enforcement_ready
        and best_binding.signal_association_status == "linked"
        and best_binding.stop_line_association_status == "linked"
    )
    eligible_for_violation = violation_eligible

    # Diagnostic Zone 3 & Zone 4 membership (never creates a violation on its own!).
    in_post_line_viol = bool(
        best_binding is not None
        and best_binding.post_line_violation_region is not None
        and point_in_roi(best_binding.post_line_violation_region, contact_point[0], contact_point[1])
    )
    in_warn_zone = bool(
        best_binding is not None
        and best_binding.warning_region is not None
        and point_in_roi(best_binding.warning_region, contact_point[0], contact_point[1])
    )

    return VehicleSpatialAssessment(
        track_id=track_id,
        class_name=class_name,
        bbox=(x1, y1, x2, y2),
        contact_point=contact_point,
        box_area_ratio=box_area_ratio,
        aspect_ratio=aspect_ratio,
        road_overlap_ratio=road_overlap,
        corridor_overlap_ratio=corridor_overlap,
        support_overlap_ratio=support_overlap,
        perspective_scale_status=scale_status,
        direction_relation=dir_relation,
        observed_direction=observed_direction,
        associated_corridor_id=best_binding.corridor_id if best_binding is not None else None,
        object_category=category,
        keep_for_tracking=keep_for_tracking,
        eligible_for_violation=eligible_for_violation,
        reason=reason,
        spatially_eligible=spatially_eligible,
        tracking_eligible=tracking_eligible,
        enforcement_eligible=enforcement_eligible,
        violation_eligible=violation_eligible,
        bound_signal_cluster_id=best_binding.signal_cluster_id if best_binding is not None else None,
        bound_stop_line_id=best_binding.stop_line_id if best_binding is not None else None,
        in_post_line_violation_region=in_post_line_viol,
        in_warning_region=in_warn_zone,
    )


def draw_spatial_intelligence_overlay(
    frame: np.ndarray,
    spatial_model: UnifiedSpatialModel,
    assessments: Sequence[VehicleSpatialAssessment],
    *,
    context: Any | None = None,
    frame_index: int = 0,
) -> np.ndarray:
    """Render the full Task 13A 12-layer spatial intelligence diagnostic overlay."""
    annotated = frame.copy()
    h, w = annotated.shape[:2]

    # 1. Road ROI (teal-blue outline)
    if spatial_model.road_roi is not None and len(spatial_model.road_roi.geometry) >= 6:
        pts = np.asarray(
            list(zip(spatial_model.road_roi.geometry[::2], spatial_model.road_roi.geometry[1::2])),
            dtype=np.int32,
        )
        cv2.polylines(annotated, [pts], True, (180, 180, 60), 1, cv2.LINE_AA)
        cv2.putText(
            annotated,
            f"ROAD ROI [{spatial_model.road_roi.status}]",
            (max(8, int(pts[:, 0].min()) + 4), max(46, int(pts[:, 1].min()) + 14)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.42,
            (180, 180, 60),
            1,
            cv2.LINE_AA,
        )

    # 2. Detection Support Region (gold box)
    if spatial_model.detection_support_region is not None and len(spatial_model.detection_support_region.geometry) == 4:
        sx1, sy1, sx2, sy2 = spatial_model.detection_support_region.geometry
        cv2.rectangle(annotated, (sx1, sy1), (sx2, sy2), (0, 215, 255), 1)
        cv2.putText(
            annotated,
            f"DETECTION SUPPORT [{spatial_model.detection_support_region.status}]",
            (max(8, sx1 + 4), max(60, sy1 + 14)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.40,
            (0, 215, 255),
            1,
            cv2.LINE_AA,
        )

    # 3. Lane / Enforcement Corridors + Zones 2, 3, 4 (Stop-line Search, Post-line Violation, Warning)
    role_colors = {
        "primary": (255, 255, 0),
        "crossing": (80, 255, 80),
        "secondary": (0, 180, 255),
    }
    overlay_tint = annotated.copy()
    tinted = False
    for binding in spatial_model.corridor_bindings:
        # Zone 2: Bounded Stop-line Search Region (sky blue thin polygon)
        if binding.stop_line_search_region and len(binding.stop_line_search_region) >= 6:
            s_pts = np.asarray(
                list(zip(binding.stop_line_search_region[::2], binding.stop_line_search_region[1::2])),
                dtype=np.int32,
            )
            cv2.polylines(annotated, [s_pts], True, (255, 190, 90), 1, cv2.LINE_AA)
            cv2.putText(
                annotated,
                f"Z2:SL_SEARCH ({binding.corridor_id})",
                (max(6, int(s_pts[:, 0].min()) + 3), max(54, int(s_pts[:, 1].max()) - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.33,
                (255, 190, 90),
                1,
                cv2.LINE_AA,
            )
        # Zone 4: Warning Region (translucent amber behind Zone 3, never triggers violation)
        if binding.warning_region and len(binding.warning_region) >= 6:
            w_pts = np.asarray(
                list(zip(binding.warning_region[::2], binding.warning_region[1::2])),
                dtype=np.int32,
            )
            cv2.fillPoly(overlay_tint, [w_pts], (0, 165, 255))
            tinted = True
            cv2.polylines(annotated, [w_pts], True, (0, 165, 255), 1, cv2.LINE_AA)
            cv2.putText(
                annotated,
                f"Z4:WARN ({binding.corridor_id})",
                (max(6, int(w_pts[:, 0].min()) + 3), max(52, int(w_pts[:, 1].min()) + 12)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.33,
                (0, 165, 255),
                1,
                cv2.LINE_AA,
            )
        # Zone 3: Small Post-line Violation Region (translucent crimson directly behind stop-line)
        if binding.post_line_violation_region and len(binding.post_line_violation_region) >= 6:
            v_pts = np.asarray(
                list(zip(binding.post_line_violation_region[::2], binding.post_line_violation_region[1::2])),
                dtype=np.int32,
            )
            cv2.fillPoly(overlay_tint, [v_pts], (0, 0, 230))
            tinted = True
            cv2.polylines(annotated, [v_pts], True, (0, 0, 255), 2, cv2.LINE_AA)
            cv2.putText(
                annotated,
                f"Z3:VIOL_ZONE ({binding.corridor_id})",
                (max(6, int(v_pts[:, 0].min()) + 3), max(48, int(v_pts[:, 1].min()) + 12)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.34,
                (60, 60, 255),
                1,
                cv2.LINE_AA,
            )
        # Zone 1: Detection Corridor / Lane ROI
        pts = np.asarray(
            list(zip(binding.corridor_polygon[::2], binding.corridor_polygon[1::2])),
            dtype=np.int32,
        )
        color = role_colors.get(binding.corridor_role, (220, 220, 100))
        thick = 2 if binding.corridor_role == "primary" else 1
        cv2.polylines(annotated, [pts], True, color, thick, cv2.LINE_AA)
        lx, ly = max(6, int(pts[:, 0].min()) + 4), max(74, int(pts[:, 1].min()) + 16)
        cv2.putText(
            annotated,
            f"Z1:{binding.corridor_id} ({binding.corridor_role}, dir={binding.allowed_direction}, assoc={binding.association_status}, ready={binding.enforcement_ready})",
            (lx, ly),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.36,
            color,
            1,
            cv2.LINE_AA,
        )
    if tinted:
        cv2.addWeighted(overlay_tint, 0.22, annotated, 0.78, 0.0, annotated)

    # 4. Confirmed Enforcement Region (double green border when confirmed)
    if spatial_model.confirmed_enforcement_region is not None and len(spatial_model.confirmed_enforcement_region.geometry) >= 6:
        pts = np.asarray(
            list(zip(spatial_model.confirmed_enforcement_region.geometry[::2], spatial_model.confirmed_enforcement_region.geometry[1::2])),
            dtype=np.int32,
        )
        cv2.polylines(annotated, [pts], True, (0, 255, 80), 3, cv2.LINE_AA)

    # 5. Signal ROI & Stop-lines & Crosswalk from context (when available)
    if context is not None:
        for sig in (getattr(context, "signal_clusters", None) or ()):
            roi_px = sig.get("roi_px")
            if not roi_px or len(roi_px) != 4:
                continue
            st = str(sig.get("geometry_status") or sig.get("status") or "unknown")
            sc = (0, 220, 0) if st in {"validated", "confirmed"} else ((0, 165, 255) if st in {"estimated", "candidate"} else (110, 110, 180))
            cv2.rectangle(annotated, (int(roi_px[0]), int(roi_px[1])), (int(roi_px[2]), int(roi_px[3])), sc, 2 if st != "rejected" else 1)
            cv2.putText(
                annotated,
                f"{sig.get('signal_cluster_id', 'sig')} [{st}] {sig.get('corridor_association_status', '')}",
                (max(6, min(w - 220, int(roi_px[0]))), max(42, int(roi_px[1]) - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                sc,
                1,
                cv2.LINE_AA,
            )
        for cr in (getattr(context, "pedestrian_crossing_clusters", None) or ()):
            poly = cr.get("polygon") or []
            if len(poly) == 4:
                cv2.rectangle(
                    annotated,
                    (int(poly[0] * w), int(poly[1] * h)),
                    (int(poly[2] * w), int(poly[3] * h)),
                    (180, 80, 255),
                    1,
                )
        for sl in ((getattr(context, "geometry_candidates", None) or {}).get("stop_line") or ())[:4]:
            ep = sl.get("endpoints_px")
            if not ep or len(ep) != 4:
                continue
            sl_st = str(sl.get("geometry_status") or "candidate")
            sl_col = (0, 0, 255) if sl_st == "validated" else ((255, 0, 255) if sl_st == "candidate" else (110, 110, 180))
            cv2.line(annotated, (int(ep[0]), int(ep[1])), (int(ep[2]), int(ep[3])), sl_col, 2 if sl_st != "rejected" else 1, cv2.LINE_AA)
            cv2.putText(
                annotated,
                f"{sl.get('stop_line_id', 'sl')} [{sl_st}]",
                (max(6, int(min(ep[0], ep[2]))), max(42, int(min(ep[1], ep[3])) - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                sl_col,
                1,
                cv2.LINE_AA,
            )

    # 6. Vehicle Boxes, Contact Points, Track ID, Direction, Corridor & Keep/Reject Reason
    cat_colors = {
        "corridor_aligned": (0, 235, 90),
        "corridor_edge_valid": (80, 235, 160),
        "distant_valid": (120, 255, 200),
        "corridor_pending": (0, 225, 255),
        "occluded_grace": (200, 200, 80),
        "opposing_lane": (0, 60, 255),
        "cross_traffic": (0, 140, 255),
        "off_road_or_sidewalk": (140, 140, 140),
        "noise_box": (90, 90, 190),
        "unstable_detection": (160, 130, 190),
    }
    for a in assessments:
        x1, y1, x2, y2 = (int(round(v)) for v in a.bbox)
        cx, cy = int(round(a.contact_point[0])), int(round(a.contact_point[1]))
        col = cat_colors.get(a.object_category, (200, 200, 200))
        thick = 2 if a.tracking_eligible else 1
        cv2.rectangle(annotated, (x1, y1), (x2, y2), col, thick)
        cv2.circle(annotated, (cx, cy), 3, col, -1, cv2.LINE_AA)
        tid_s = f"ID:{a.track_id}" if a.track_id is not None else "ID:-"
        dir_s = a.observed_direction or "?"
        t_flag = "Y" if a.tracking_eligible else "N"
        e_flag = "Y" if a.enforcement_eligible else "N"
        tag = f"{tid_s} {a.object_category} T:{t_flag} E:{e_flag} d={dir_s}"
        cv2.putText(
            annotated,
            tag,
            (max(4, x1), max(38, y1 - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.34,
            col,
            1,
            cv2.LINE_AA,
        )

    # Top HUD bar showing real 5-tier runtime stage counts
    sp_n = sum(1 for a in assessments if a.spatially_eligible)
    tr_n = sum(1 for a in assessments if a.tracking_eligible)
    enf_n = sum(1 for a in assessments if a.enforcement_eligible)
    viol_n = sum(1 for a in assessments if a.violation_eligible)
    hud = (
        f"f={frame_index} {spatial_model.decision_state} "
        f"raw={len(assessments)} spatial={sp_n} track={tr_n} enf={enf_n} viol_in={viol_n}"
    )
    cv2.rectangle(annotated, (6, 6), (min(w - 6, 980), 30), (0, 0, 0), -1)
    cv2.putText(annotated, hud, (12, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (255, 255, 255), 1, cv2.LINE_AA)
    return annotated
