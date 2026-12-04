"""Per-upload geometry estimates, intentionally isolated from camera zones."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np

from source.stop_line_geometry import StopLineStabilizer, extract_stop_line_candidates
from source.stop_line_background import estimate_stop_line_candidates
from source.signal_aspects import analyze_signal_head_aspects, is_luminous_traffic_light


def overlapping_tile_windows(width: int, height: int, *, overlap: float = 0.2) -> tuple[tuple[int, int, int, int], ...]:
    """Return four overlapping crop windows that cover a source frame."""
    if width <= 0 or height <= 0:
        raise ValueError("Frame dimensions must be positive")
    if not 0 <= overlap < 0.5:
        raise ValueError("Tile overlap must be in [0, 0.5)")
    tile_width = min(width, math.ceil(width / (2.0 - overlap)))
    tile_height = min(height, math.ceil(height / (2.0 - overlap)))
    xs = (0, max(0, width - tile_width))
    ys = (0, max(0, height - tile_height))
    return tuple((x, y, x + tile_width, y + tile_height) for y in ys for x in xs)


def map_tile_box_to_frame(
    box: tuple[float, float, float, float],
    tile: tuple[int, int, int, int],
    *,
    model_input_size: tuple[int, int] | None = None,
) -> tuple[float, float, float, float]:
    """Map a tile-relative xyxy box to original frame coordinates."""
    tx1, ty1, tx2, ty2 = tile
    input_width, input_height = model_input_size or (tx2 - tx1, ty2 - ty1)
    if input_width <= 0 or input_height <= 0 or tx2 <= tx1 or ty2 <= ty1:
        raise ValueError("Tile and model input dimensions must be positive")
    scale_x = (tx2 - tx1) / input_width
    scale_y = (ty2 - ty1) / input_height
    return (tx1 + box[0] * scale_x, ty1 + box[1] * scale_y,
            tx1 + box[2] * scale_x, ty1 + box[3] * scale_y)


def _xyxy_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - intersection
    return intersection / union if union else 0.0


def class_aware_nms(detections: Iterable[dict[str, Any]], *, iou_threshold: float = 0.5) -> list[dict[str, Any]]:
    """Suppress overlapping same-class boxes, keeping original metadata."""
    if not 0 <= iou_threshold <= 1:
        raise ValueError("IoU threshold must be in [0, 1]")
    ordered = sorted(detections, key=lambda item: float(item["confidence"]), reverse=True)
    kept: list[dict[str, Any]] = []
    for candidate in ordered:
        if not any(
            int(candidate["class_id"]) == int(existing["class_id"])
            and _xyxy_iou(tuple(candidate["bbox"]), tuple(existing["bbox"])) > iou_threshold
            for existing in kept
        ):
            kept.append(candidate)
    return kept


@dataclass(frozen=True, slots=True)
class GeometryDecision:
    """Single-source-of-truth decision contract bridging AutoGeometry to runtime execution.

    Separates per-component estimation/validation statuses from overall confirmation
    state, signal ROI confirmation, detection ROI enforcement, stop-line readiness,
    and ViolationEngine eligibility.
    """

    decision_state: str
    geometry_confirmed: bool
    confirmation_source: str
    is_violation_ready: bool
    signal_roi_confirmed: bool
    detection_roi_enforced: bool
    lane_roi_enforced: bool
    stop_line_ready: bool
    direction_ready: bool
    component_statuses: dict[str, str]
    blocking_reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision_state": self.decision_state,
            "geometry_confirmed": self.geometry_confirmed,
            "confirmation_source": self.confirmation_source,
            "is_violation_ready": self.is_violation_ready,
            "signal_roi_confirmed": self.signal_roi_confirmed,
            "detection_roi_enforced": self.detection_roi_enforced,
            "lane_roi_enforced": self.lane_roi_enforced,
            "stop_line_ready": self.stop_line_ready,
            "direction_ready": self.direction_ready,
            "component_statuses": dict(self.component_statuses),
            "blocking_reasons": list(self.blocking_reasons),
        }


def _vector_direction_label(vector: tuple[int, int, int, int] | list[int] | None) -> str | None:
    if not vector or len(vector) != 4:
        return None
    dx = float(vector[2]) - float(vector[0])
    dy = float(vector[3]) - float(vector[1])
    if math.hypot(dx, dy) < 5.0:
        return None
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "down" if dy > 0 else "up"


def _stop_line_conflicts_with_direction(
    stop_line: tuple[int, int, int, int] | list[int] | None,
    direction: str | None,
) -> bool:
    if not stop_line or len(stop_line) != 4 or direction not in {"up", "down", "left", "right"}:
        return False
    dx = float(stop_line[2]) - float(stop_line[0])
    dy = float(stop_line[3]) - float(stop_line[1])
    length = math.hypot(dx, dy)
    if length < 5.0:
        return True
    travel = {
        "right": (1.0, 0.0),
        "left": (-1.0, 0.0),
        "down": (0.0, 1.0),
        "up": (0.0, -1.0),
    }[direction]
    normal = (-dy / length, dx / length)
    return abs(travel[0] * normal[0] + travel[1] * normal[1]) < 0.10


def evaluate_geometry_decision(context: "MediaAnalysisContext") -> GeometryDecision:
    """Evaluate the authoritative geometry decision gate for an upload MediaAnalysisContext.

    Fail-closed invariants:
    - A single validated component (e.g., validated signal_roi or validated lane_roi) NEVER
      confirms overall geometry or activates ViolationEngine.
    - Unconfirmed vehicle_detection_roi / lane_roi are NEVER enforced as hard detection filters.
    - Ambiguous signals, opposing direction conflicts, missing auto-geometry direction vectors,
      inconsistent direction vectors, or parallel/crosswalk stop lines force fail-closed.
    """
    required = ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")
    confidence = dict(context.geometry_confidence or {})
    statuses = {key: str((context.geometry_status or {}).get(key, "unknown")) for key in required}
    is_admin_approved = context.status in {"confirmed_by_admin", "confirmed_by_user"}
    all_required_passed = all(
        statuses.get(key) in {"confirmed", "validated"} and float(confidence.get(key, 0.0)) >= 0.85
        for key in required
    )

    blocking: list[str] = []

    # Check concrete geometry conflicts that block violation readiness even if statuses look high.
    if context.allowed_direction is not None and context.allowed_direction not in {"up", "down", "left", "right"}:
        blocking.append("invalid_allowed_direction")

    if context.direction_vector is not None:
        vec_dir = _vector_direction_label(context.direction_vector)
        if vec_dir is None:
            blocking.append("degenerate_direction_vector")
        elif context.allowed_direction in {"up", "down", "left", "right"} and vec_dir != context.allowed_direction:
            blocking.append("direction_vector_conflict")
    elif not is_admin_approved and statuses.get("allowed_direction") == "validated":
        # AutoGeometry must provide a valid direction_vector whenever allowed_direction is auto-validated.
        blocking.append("missing_direction_vector")

    if context.stop_line is not None and context.allowed_direction in {"up", "down", "left", "right"}:
        if _stop_line_conflicts_with_direction(context.stop_line, context.allowed_direction):
            blocking.append("stop_line_parallel_or_degenerate")

    if not is_admin_approved:
        sig_breakdown = (context.confidence_breakdown or {}).get("signal_roi") or {}
        if sig_breakdown.get("ambiguous_competing_clusters"):
            blocking.append("ambiguous_signal_clusters")
        if context.signal_clusters:
            top_valid_sig = next(
                (s for s in context.signal_clusters if s.get("geometry_status") != "rejected"),
                None,
            )
            if top_valid_sig is not None and top_valid_sig.get("corridor_association_status") == "ambiguous":
                blocking.append("ambiguous_signal_corridor_association")
        if context.corridor_directions and context.allowed_direction in {"up", "down", "left", "right"}:
            opposite = {"up": "down", "down": "up", "left": "right", "right": "left"}[context.allowed_direction]
            # Block if an opposing corridor claims equal/stronger validated primary support in same space
            # or if primary corridor contradicts allowed_direction.
            primary_corrs = [c for c in context.corridor_directions if c.get("is_primary_corridor")]
            if primary_corrs and primary_corrs[0].get("direction") != context.allowed_direction:
                blocking.append("direction_conflict")
            if any(
                c.get("direction") == opposite
                and c.get("status") == "validated"
                and int(c.get("opposing_tracks_in_corridor") or 0) > 0
                for c in context.corridor_directions
            ):
                blocking.append("direction_conflict")
        sl_cands = (context.geometry_candidates or {}).get("stop_line") or ()
        if sl_cands and statuses.get("stop_line") == "validated":
            top_sl = sl_cands[0]
            if top_sl.get("ambiguous") or top_sl.get("line_type") == "pedestrian_crossing":
                blocking.append("stop_line_ambiguous_or_crosswalk")

    has_conflict = bool(blocking)

    # Determine overall decision_state.
    if is_admin_approved:
        if all_required_passed and not has_conflict:
            decision_state = "ADMIN_CONFIRMED"
        else:
            decision_state = "NEEDS_CONFIRMATION"
    elif all_required_passed and not has_conflict:
        decision_state = "AUTO_CONFIRMED"
    elif (
        any(statuses.get(key) in {"confirmed", "validated", "estimated", "candidate"} for key in required)
        or bool(context.stop_line_candidates)
    ):
        decision_state = "NEEDS_CONFIRMATION"
    else:
        decision_state = "INSUFFICIENT_DATA"

    geometry_confirmed = decision_state in {"AUTO_CONFIRMED", "ADMIN_CONFIRMED"}
    confirmation_source = (
        "admin_upload_confirmation"
        if decision_state == "ADMIN_CONFIRMED"
        else ("auto_geometry" if decision_state == "AUTO_CONFIRMED" else "unconfirmed")
    )

    if not geometry_confirmed:
        blocking.append("geometry_not_confirmed")
    if context.vehicle_detection_roi is None or statuses.get("vehicle_detection_roi") not in {"confirmed", "validated"}:
        blocking.append("missing_or_unvalidated_vehicle_detection_roi")
    if context.signal_roi is None or statuses.get("signal_roi") not in {"confirmed", "validated"}:
        blocking.append("missing_or_unvalidated_signal_roi")
    if context.lane_roi is None or statuses.get("lane_roi") not in {"confirmed", "validated"}:
        blocking.append("missing_or_unvalidated_lane_roi")
    if context.stop_line is None or statuses.get("stop_line") not in {"confirmed", "validated"}:
        blocking.append("missing_or_unvalidated_stop_line")
    if context.allowed_direction not in {"up", "down", "left", "right"} or statuses.get("allowed_direction") not in {"confirmed", "validated"}:
        blocking.append("missing_or_unvalidated_direction")

    signal_roi_confirmed = bool(
        geometry_confirmed
        and context.signal_roi is not None
        and statuses.get("signal_roi") in {"confirmed", "validated"}
        and "ambiguous_signal_clusters" not in blocking
        and "ambiguous_signal_corridor_association" not in blocking
    )
    detection_roi_enforced = bool(
        geometry_confirmed
        and context.vehicle_detection_roi is not None
        and statuses.get("vehicle_detection_roi") in {"confirmed", "validated"}
    )
    lane_roi_enforced = bool(
        geometry_confirmed
        and context.lane_roi is not None
        and statuses.get("lane_roi") in {"confirmed", "validated"}
    )
    stop_line_ready = bool(
        geometry_confirmed
        and context.stop_line is not None
        and statuses.get("stop_line") in {"confirmed", "validated"}
        and "stop_line_parallel_or_degenerate" not in blocking
        and "stop_line_ambiguous_or_crosswalk" not in blocking
    )
    direction_ready = bool(
        geometry_confirmed
        and context.allowed_direction in {"up", "down", "left", "right"}
        and statuses.get("allowed_direction") in {"confirmed", "validated"}
        and "missing_direction_vector" not in blocking
        and "degenerate_direction_vector" not in blocking
        and "direction_vector_conflict" not in blocking
        and "direction_conflict" not in blocking
    )
    is_violation_ready = bool(
        geometry_confirmed
        and signal_roi_confirmed
        and detection_roi_enforced
        and lane_roi_enforced
        and stop_line_ready
        and direction_ready
        and not has_conflict
    )

    # Deduplicate blocking reasons while preserving deterministic order.
    dedup_blocking = tuple(dict.fromkeys(blocking))
    return GeometryDecision(
        decision_state=decision_state,
        geometry_confirmed=geometry_confirmed,
        confirmation_source=confirmation_source,
        is_violation_ready=is_violation_ready,
        signal_roi_confirmed=signal_roi_confirmed,
        detection_roi_enforced=detection_roi_enforced,
        lane_roi_enforced=lane_roi_enforced,
        stop_line_ready=stop_line_ready,
        direction_ready=direction_ready,
        component_statuses=statuses,
        blocking_reasons=dedup_blocking,
    )


@dataclass(slots=True)
class MediaAnalysisContext:
    source_path: str
    width: int
    height: int
    fps: float
    frame_count: int
    vehicle_detection_roi: tuple[int, int, int, int] | None = None
    lane_roi: tuple[int, ...] | None = None
    signal_roi: tuple[int, int, int, int] | None = None
    stop_line: tuple[int, int, int, int] | None = None
    stop_line_geometry: dict[str, Any] | None = None
    stop_line_mask_count: int = 0
    allowed_direction: str | None = None
    status: str = "incomplete"
    limitations: tuple[str, ...] = ()
    sampled_frames: int = 0
    vehicle_samples: int = 0
    signal_samples: int = 0
    geometry_confidence: dict[str, float] | None = None
    geometry_status: dict[str, str] | None = None
    stop_line_candidates: tuple[tuple[int, int, int, int], ...] = ()
    signal_candidates: tuple[tuple[int, int, int, int], ...] = ()
    direction_vector: tuple[int, int, int, int] | None = None
    geometry_candidates: dict[str, tuple[dict[str, Any], ...]] | None = None
    confidence_breakdown: dict[str, dict[str, float]] | None = None
    evidence_frames: tuple[int, ...] = ()
    geometry_methods: dict[str, str] | None = None
    vehicle_trajectories: tuple[dict[str, Any], ...] = ()
    approaches: tuple[dict[str, Any], ...] = ()
    pedestrian_crossing_clusters: tuple[dict[str, Any], ...] = ()
    target_corridors: tuple[dict[str, Any], ...] = ()
    corridor_directions: tuple[dict[str, Any], ...] = ()
    signal_clusters: tuple[dict[str, Any], ...] = ()
    road_y_min_ratio: float | None = None
    road_topology: str = "unknown"
    active_content_bbox: tuple[int, int, int, int] | None = None
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    geometry_source: str = "auto_geometry"

    @property
    def road_roi(self) -> tuple[int, int, int, int] | None:
        """Return the vehicle-supported detection envelope, not a road polygon."""
        return self.vehicle_detection_roi

    @property
    def decision_gate(self) -> GeometryDecision:
        """Authoritative decision gate separating component status from runtime eligibility."""
        return evaluate_geometry_decision(self)

    @property
    def decision_state(self) -> str:
        return self.decision_gate.decision_state

    @property
    def is_violation_ready(self) -> bool:
        """Single source of truth gating StopLineConfig.enabled, ViolationEngine, and persistence."""
        return self.decision_gate.is_violation_ready

    def as_dict(self) -> dict[str, Any]:
        value = asdict(self)
        for key in ("vehicle_detection_roi", "lane_roi", "signal_roi", "stop_line"):
            if value[key] is not None:
                value[key] = list(value[key])
        value["limitations"] = list(self.limitations)
        value["geometry_confidence"] = dict(self.geometry_confidence or {})
        value["geometry_status"] = dict(self.geometry_status or {})
        value["stop_line_candidates"] = [list(line) for line in self.stop_line_candidates]
        value["signal_candidates"] = [list(region) for region in self.signal_candidates]
        if value["direction_vector"] is not None:
            value["direction_vector"] = list(value["direction_vector"])
        value["road_roi"] = list(self.road_roi) if self.road_roi is not None else None
        statuses = self.geometry_status or {}
        # The current field is an object-detection envelope. It must never be
        # promoted to a validated road polygon without independent road-boundary
        # evidence.
        value["road_roi_status"] = "candidate" if self.road_roi is not None else "unknown"
        value["roi_definitions"] = {
            "road_roi": "coarse vehicle-activity bounding envelope (candidate only; not a lane polygon)",
            "lane_roi": "perspective road-surface polygon derived from continuous multi-frame trajectory footpoints",
            "vehicle_detection_roi": "detection filter region enforced ONLY when decision_state is AUTO_CONFIRMED or ADMIN_CONFIRMED",
        }
        value["evidence_frames"] = list(self.evidence_frames)
        value["geometry_methods"] = dict(self.geometry_methods or {})
        value["vehicle_trajectories"] = [dict(item) for item in self.vehicle_trajectories]
        value["approaches"] = [dict(item) for item in self.approaches]
        value["pedestrian_crossing_clusters"] = [dict(item) for item in self.pedestrian_crossing_clusters]
        value["target_corridors"] = [dict(item) for item in self.target_corridors]
        value["corridor_directions"] = [dict(item) for item in self.corridor_directions]
        value["signal_clusters"] = [dict(item) for item in self.signal_clusters]
        value["road_y_min_ratio"] = round(float(self.road_y_min_ratio), 4) if self.road_y_min_ratio is not None else None
        value["road_topology"] = str(self.road_topology or "unknown")
        value["active_content_bbox"] = list(self.active_content_bbox) if self.active_content_bbox is not None else None
        value["geometry_candidates"] = {
            key: [dict(candidate) for candidate in candidates]
            for key, candidates in (self.geometry_candidates or {}).items()
        }
        if value["stop_line_geometry"] is not None:
            value["stop_line_geometry"] = dict(value["stop_line_geometry"])
        value["confidence_breakdown"] = {
            key: dict(components)
            for key, components in (self.confidence_breakdown or {}).items()
        }
        gate = self.decision_gate
        value["decision_state"] = gate.decision_state
        value["is_violation_ready"] = gate.is_violation_ready
        value["geometry_decision"] = gate.as_dict()
        from source.spatial_intelligence import build_spatial_model_from_upload_context
        value["spatial_model"] = build_spatial_model_from_upload_context(self).as_dict()
        value["confirmed_by"] = self.confirmed_by
        value["confirmed_at"] = self.confirmed_at
        value["geometry_source"] = self.geometry_source
        value["confirmation_metadata"] = {
            "decision_state": gate.decision_state,
            "geometry_source": self.geometry_source,
            "confirmed_by": self.confirmed_by,
            "confirmed_at": self.confirmed_at,
        }
        return value


def _normalize_line(
    line_px: tuple[float, float, float, float] | list[float],
    width: int,
    height: int,
) -> tuple[float, float, float, float]:
    """Convert a source-frame pixel line [x1, y1, x2, y2] into normalized [0, 1] space."""
    if width <= 0 or height <= 0:
        raise ValueError("Frame dimensions must be positive")
    return (
        max(0.0, min(1.0, float(line_px[0]) / width)),
        max(0.0, min(1.0, float(line_px[1]) / height)),
        max(0.0, min(1.0, float(line_px[2]) / width)),
        max(0.0, min(1.0, float(line_px[3]) / height)),
    )


def _denormalize_line(
    line_norm: tuple[float, float, float, float] | list[float],
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    """Convert a normalized [0, 1] line into source-frame pixel coordinates."""
    if width <= 0 or height <= 0:
        raise ValueError("Frame dimensions must be positive")
    return (
        max(0, min(width, round(float(line_norm[0]) * width))),
        max(0, min(height, round(float(line_norm[1]) * height))),
        max(0, min(width, round(float(line_norm[2]) * width))),
        max(0, min(height, round(float(line_norm[3]) * height))),
    )


def _normalize_polygon(polygon_px: tuple[float, ...] | list[float], width: int, height: int) -> tuple[float, ...]:
    """Convert a flat pixel polygon [x1, y1, ...] into normalized [0, 1] space."""
    if width <= 0 or height <= 0:
        raise ValueError("Frame dimensions must be positive")
    return tuple(
        max(0.0, min(1.0, float(value) / (width if index % 2 == 0 else height)))
        for index, value in enumerate(polygon_px)
    )


def _denormalize_polygon(polygon_norm: tuple[float, ...] | list[float], width: int, height: int) -> tuple[int, ...]:
    """Convert a flat normalized [0, 1] polygon into source-frame pixel coordinates."""
    if width <= 0 or height <= 0:
        raise ValueError("Frame dimensions must be positive")
    return tuple(
        max(0, min(width if index % 2 == 0 else height, round(float(value) * (width if index % 2 == 0 else height))))
        for index, value in enumerate(polygon_norm)
    )


def compute_signal_lane_association(
    signal_box_norm: tuple[float, float, float, float] | list[float],
    lane_polygon_norm: tuple[float, ...] | list[float],
    direction: str | None,
) -> float:
    """Compute resolution-independent signal-to-lane association strictly in normalized [0, 1] space."""
    if len(signal_box_norm) != 4 or len(lane_polygon_norm) < 4 or len(lane_polygon_norm) % 2:
        return 0.0
    if any(value < -1e-6 or value > 1.0 + 1e-6 for value in signal_box_norm):
        raise ValueError("signal_box_norm must be in normalized [0, 1] coordinates")
    if any(value < -1e-6 or value > 1.0 + 1e-6 for value in lane_polygon_norm):
        raise ValueError("lane_polygon_norm must be in normalized [0, 1] coordinates")

    if direction in {"up", "down"}:
        signal_center_x = (float(signal_box_norm[0]) + float(signal_box_norm[2])) / 2.0
        lane_xs = [float(value) for value in lane_polygon_norm[::2]]
        lane_center_x = (min(lane_xs) + max(lane_xs)) / 2.0
        return min(1.0, max(0.0, 1.0 - abs(signal_center_x - lane_center_x) / 0.35))
    if direction in {"left", "right"}:
        signal_center_y = (float(signal_box_norm[1]) + float(signal_box_norm[3])) / 2.0
        lane_ys = [float(value) for value in lane_polygon_norm[1::2]]
        lane_center_y = (min(lane_ys) + max(lane_ys)) / 2.0
        return min(1.0, max(0.0, 1.0 - abs(signal_center_y - lane_center_y) / 0.35))
    return 0.0


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2.0


def _vehicle_family_compatible(cls_a: str, cls_b: str) -> bool:
    if cls_a == cls_b:
        return True
    four_wheel = {"car", "truck", "bus"}
    two_wheel = {"motorcycle", "motorbike"}
    return (cls_a in four_wheel and cls_b in four_wheel) or (cls_a in two_wheel and cls_b in two_wheel)


def _associate_vehicle_samples(frames: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Associate nearby compatible-class detections across sampled frames (tolerates 1 missed sample)."""
    tracks: list[dict[str, Any]] = []
    for sample_index, detections in enumerate(frames):
        pairs: list[tuple[float, int, int]] = []
        for track_index, track in enumerate(tracks):
            previous = track["observations"][-1]
            gap = sample_index - previous["sample_index"]
            if gap > 2:
                continue
            for detection_index, detection in enumerate(detections):
                if not _vehicle_family_compatible(detection["class_name"], track["class_name"]):
                    continue
                first, second = previous["bbox"], detection["bbox"]
                first_center = ((first[0] + first[2]) / 2.0, first[3])
                second_center = ((second[0] + second[2]) / 2.0, second[3])
                distance = math.dist(first_center, second_center)
                first_size = math.hypot(first[2] - first[0], first[3] - first[1])
                second_size = math.hypot(second[2] - second[0], second[3] - second[1])
                limit = max(0.035, (1.25 * gap) * max(first_size, second_size))
                if distance <= limit:
                    pairs.append((distance / limit, track_index, detection_index))
        used_tracks: set[int] = set()
        used_detections: set[int] = set()
        for _, track_index, detection_index in sorted(pairs):
            if track_index in used_tracks or detection_index in used_detections:
                continue
            observation = dict(detections[detection_index])
            observation["sample_index"] = sample_index
            tracks[track_index]["observations"].append(observation)
            used_tracks.add(track_index)
            used_detections.add(detection_index)
        for detection_index, detection in enumerate(detections):
            if detection_index in used_detections:
                continue
            observation = dict(detection)
            observation["sample_index"] = sample_index
            tracks.append({"class_name": detection["class_name"], "observations": [observation]})
    return tracks


def _track_footpoints(track: dict[str, Any]) -> list[tuple[float, float]]:
    return [
        ((float(obs["bbox"][0]) + float(obs["bbox"][2])) / 2.0, float(obs["bbox"][3]))
        for obs in (track.get("observations") or [])
    ]


def _track_robust_displacement(track: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """Compute jitter-reduced (dx, dy, net_dist, straightness) from multi-frame footpoints.

    Uses median of first/last 2 observations when >= 4 observations exist so
    single-frame detector jitter does not distort the direction vector.
    """
    observations = track.get("observations") or []
    if len(observations) < 3 or observations[-1]["sample_index"] - observations[0]["sample_index"] < 2:
        return None
    pts = _track_footpoints(track)
    full_dx = pts[-1][0] - pts[0][0]
    full_dy = pts[-1][1] - pts[0][1]
    full_dist = math.hypot(full_dx, full_dy)
    if full_dist < 0.035:
        return None
    path_len = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
    if path_len <= 1e-6:
        return None
    straightness = min(1.0, full_dist / path_len)
    if len(pts) >= 5:
        # Smooth start/end across two consecutive observations to damp endpoint detection jitter
        # without artificially shortening 3-4 frame tracks or biasing straightness.
        start_x = _median([pts[0][0], pts[1][0]])
        start_y = _median([pts[0][1], pts[1][1]])
        end_x = _median([pts[-2][0], pts[-1][0]])
        end_y = _median([pts[-2][1], pts[-1][1]])
        dx = end_x - start_x
        dy = end_y - start_y
        if math.hypot(dx, dy) < 0.02:
            dx, dy = full_dx, full_dy
    else:
        dx, dy = full_dx, full_dy
    return dx, dy, full_dist, straightness


def _trajectory_direction(track: dict[str, Any]) -> tuple[str, float] | None:
    disp = _track_robust_displacement(track)
    if disp is None:
        return None
    dx, dy, distance, straightness = disp
    if straightness < 0.45:
        return None
    if abs(dy) >= 1.25 * abs(dx):
        return ("down" if dy > 0 else "up", distance)
    if abs(dx) >= 1.25 * abs(dy):
        return ("right" if dx > 0 else "left", distance)
    # Perspective widescreen approach tracks moving toward/away from the vanishing point
    # exhibit strong vertical progress (|dy| >= 0.08) with high straightness even when |dy|/|dx| is 0.75..1.25.
    if straightness >= 0.70 and abs(dy) >= 0.08 and abs(dy) >= 0.75 * abs(dx):
        return ("down" if dy > 0 else "up", distance)
    return None


def _compute_direction_vector_from_tracks(
    tracks: list[dict[str, Any]],
    direction: str | None,
    width: int,
    height: int,
    *,
    min_tracks: int = 3,
    min_consistency: float = 0.70,
    min_straightness: float = 0.65,
) -> tuple[tuple[int, int, int, int] | None, tuple[float, float] | None, float]:
    """Derive a source-frame pixel direction_vector [x1, y1, x2, y2] from multi-frame tracks.

    Convention matches ``validate_confirmed_geometry`` and camera zone configs:
    directed segment in source-frame pixel coordinates ``(x1, y1, x2, y2)`` where
    ``+x`` is right and ``+y`` is down. Uses jitter-reduced multi-observation
    displacements and returns ``(None, None, 0.0)`` whenever trajectories are
    insufficient, static, zero-displacement, noisy, or inconsistent with ``direction``.
    """
    if direction not in {"up", "down", "left", "right"} or width <= 0 or height <= 0:
        return None, None, 0.0

    valid_displacements: list[tuple[float, float]] = []
    anchor_points: list[tuple[float, float]] = []
    span_x: list[float] = []
    span_y: list[float] = []

    for track in tracks:
        disp = _track_robust_displacement(track)
        if disp is None:
            continue
        dx, dy, net_dist, straightness = disp
        if straightness < min_straightness:
            continue
        track_dir = _trajectory_direction(track)
        if track_dir is None or track_dir[0] != direction:
            continue
        pts = _track_footpoints(track)
        valid_displacements.append((dx, dy))
        for px, py in pts:
            anchor_points.append((px, py))
            span_x.append(px)
            span_y.append(py)

    if len(valid_displacements) < min_tracks or not anchor_points:
        return None, None, 0.0

    sum_dx = sum(dx for dx, _ in valid_displacements)
    sum_dy = sum(dy for _, dy in valid_displacements)
    total_mag = sum(math.hypot(dx, dy) for dx, dy in valid_displacements)
    resultant = math.hypot(sum_dx, sum_dy)
    if total_mag <= 1e-6 or resultant <= 1e-6:
        return None, None, 0.0

    consistency = resultant / total_mag
    if consistency < min_consistency:
        return None, None, round(consistency, 3)

    ux, uy = sum_dx / resultant, sum_dy / resultant
    px_ux, px_uy = ux * width, uy * height
    px_mag = math.hypot(px_ux, px_uy)
    if px_mag <= 1e-6:
        return None, None, round(consistency, 3)
    unit_px_x, unit_px_y = px_ux / px_mag, px_uy / px_mag
    derived_direction = (
        ("right" if unit_px_x > 0 else "left")
        if abs(unit_px_x) >= abs(unit_px_y)
        else ("down" if unit_px_y > 0 else "up")
    )
    if derived_direction != direction:
        return None, None, round(consistency, 3)

    cx = _median([pt[0] for pt in anchor_points]) * width
    cy = _median([pt[1] for pt in anchor_points]) * height
    corridor_span_px = (
        (max(span_y) - min(span_y)) * height
        if direction in {"up", "down"}
        else (max(span_x) - min(span_x)) * width
    )
    half_len = max(16.0, min(max(width, height) * 0.18, max(24.0, corridor_span_px * 0.25)) / 2.0)
    x1 = max(0, min(width, round(cx - unit_px_x * half_len)))
    y1 = max(0, min(height, round(cy - unit_px_y * half_len)))
    x2 = max(0, min(width, round(cx + unit_px_x * half_len)))
    y2 = max(0, min(height, round(cy + unit_px_y * half_len)))

    seg_dx, seg_dy = x2 - x1, y2 - y1
    if math.hypot(seg_dx, seg_dy) < 5.0:
        return None, None, round(consistency, 3)
    seg_dir = (
        ("right" if seg_dx > 0 else "left")
        if abs(seg_dx) >= abs(seg_dy)
        else ("down" if seg_dy > 0 else "up")
    )
    if seg_dir != direction:
        return None, None, round(consistency, 3)

    return (int(x1), int(y1), int(x2), int(y2)), (round(unit_px_x, 4), round(unit_px_y, 4)), round(consistency, 3)


def _track_in_polygon_bounds(
    track: dict[str, Any],
    bounds: tuple[float, float, float, float],
    *,
    margin: float = 0.03,
) -> bool:
    lx1, ly1, lx2, ly2 = bounds
    observations = track.get("observations") or []
    if not observations:
        return False
    inside = 0
    for obs in observations:
        box = obs["bbox"]
        cx = (float(box[0]) + float(box[2])) / 2.0
        cy = float(box[3])
        if (lx1 - margin <= cx <= lx2 + margin) and (ly1 - margin <= cy <= ly2 + margin):
            inside += 1
    return inside >= max(1, (len(observations) + 1) // 2)


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0.0, min(float(len(ordered) - 1), q * (len(ordered) - 1)))
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return ordered[lo]
    frac = idx - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def _build_perspective_lane_polygon(
    cluster_tracks: list[dict[str, Any]],
    direction: str,
    vehicle_extent: float,
    *,
    road_y_min: float = 0.0,
) -> list[float]:
    """Build a perspective-tapered road-surface lane polygon from trajectory footpoints.

    Uses road-contact footpoints `(cx, y2)` rather than raw top-of-roof bounding box
    envelopes, estimating far-end and near-end widths separately so the polygon follows
    camera perspective, excludes sky/sidewalk outliers when support is rich, and never
    clips valid edge vehicles.
    """
    vertical = direction in {"up", "down"}
    footpoints: list[tuple[float, float, float]] = []  # (cx, y2, lateral_width)
    for track in cluster_tracks:
        for obs in track.get("observations") or []:
            box = obs["bbox"]
            cx = (float(box[0]) + float(box[2])) / 2.0
            y2 = float(box[3])
            lat_w = (float(box[2]) - float(box[0])) if vertical else (float(box[3]) - float(box[1]))
            footpoints.append((cx, y2, lat_w))

    if not footpoints:
        return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]

    if vertical:
        ys = [pt[1] for pt in footpoints]
        y_top_raw = min(ys)
        y_bot_raw = max(ys)
        # Keep top edge on drivable road surface (never above road_y_min when provided).
        y1 = max(road_y_min, min(y_bot_raw, y_top_raw))
        y2 = min(1.0, max(y1 + 0.05, y_bot_raw))
        span_y = max(0.05, y2 - y1)
        top_slice = [pt for pt in footpoints if pt[1] <= y1 + span_y * 0.35] or footpoints
        bot_slice = [pt for pt in footpoints if pt[1] >= y2 - span_y * 0.35] or footpoints

        def _slice_x_bounds(slice_pts: list[tuple[float, float, float]]) -> tuple[float, float]:
            xs = [pt[0] for pt in slice_pts]
            med_w = max(vehicle_extent * 0.8, _median([pt[2] for pt in slice_pts]))
            pad = max(0.025, med_w * 0.65)
            if len(xs) >= 10:
                lo = _percentile(xs, 0.05) - pad
                hi = _percentile(xs, 0.95) + pad
            else:
                lo = min(xs) - pad
                hi = max(xs) + pad
            return max(0.0, lo), min(1.0, hi)

        top_l, top_r = _slice_x_bounds(top_slice)
        bot_l, bot_r = _slice_x_bounds(bot_slice)
        return [top_l, y1, top_r, y1, bot_r, y2, bot_l, y2]

    xs = [pt[0] for pt in footpoints]
    x1 = max(0.0, min(xs))
    x2 = min(1.0, max(x1 + 0.05, max(xs)))
    span_x = max(0.05, x2 - x1)
    left_slice = [pt for pt in footpoints if pt[0] <= x1 + span_x * 0.35] or footpoints
    right_slice = [pt for pt in footpoints if pt[0] >= x2 - span_x * 0.35] or footpoints

    def _slice_y_bounds(slice_pts: list[tuple[float, float, float]]) -> tuple[float, float]:
        ys = [pt[1] for pt in slice_pts]
        med_h = max(vehicle_extent * 0.8, _median([pt[2] for pt in slice_pts]))
        pad = max(0.025, med_h * 0.65)
        if len(ys) >= 10:
            lo = _percentile(ys, 0.05) - pad
            hi = _percentile(ys, 0.95) + pad
        else:
            lo = min(ys) - pad
            hi = max(ys) + pad
        lo = max(road_y_min, lo)
        return max(0.0, lo), min(1.0, max(lo + 0.04, hi))

    left_t, left_b = _slice_y_bounds(left_slice)
    right_t, right_b = _slice_y_bounds(right_slice)
    return [x1, left_t, x2, right_t, x2, right_b, x1, left_b]


def _group_continuous_direction_tracks(
    direction: str,
    direction_tracks: list[dict[str, Any]],
) -> tuple[list[list[tuple[float, dict[str, Any]]]], float]:
    """Group same-direction multi-frame tracks into continuous spatial corridors.

    Uses single-linkage lateral continuity + angular cosine similarity so a single
    continuous multi-vehicle stream (e.g. motorbikes across adjacent lateral positions
    in Download.mp4) is NOT fragmented into overlapping sub-corridors merely because
    individual tracks start at different lateral positions, while genuinely separated
    parallel lanes (e.g. a distinct truck lane separated by an empty road gap > 0.10)
    remain distinct corridors.
    """
    vertical = direction in {"up", "down"}
    entries: list[tuple[float, float, float, tuple[float, float], dict[str, Any]]] = []
    sizes: list[float] = []

    for track in direction_tracks:
        pts = _track_footpoints(track)
        boxes = [item["bbox"] for item in track["observations"]]
        lat_vals = [pt[0] if vertical else pt[1] for pt in pts]
        lon_vals = [pt[1] if vertical else pt[0] for pt in pts]
        lat_med = _median(lat_vals)
        disp = _track_robust_displacement(track)
        if disp is not None and disp[2] > 1e-6:
            unit = (disp[0] / disp[2], disp[1] / disp[2])
        else:
            unit = (0.0, -1.0) if direction == "up" else (0.0, 1.0) if direction == "down" else (-1.0, 0.0) if direction == "left" else (1.0, 0.0)
        sizes.extend((box[2] - box[0]) if vertical else (box[3] - box[1]) for box in boxes)
        entries.append((lat_med, min(lon_vals), max(lon_vals), unit, track))

    vehicle_extent = _median(sizes)
    # Single-linkage lateral gap cap: bridges adjacent vehicles within one continuous
    # stream (including horizontal car lanes spaced by ~1.0x vehicle height and dense
    # motorbike flows) while preserving genuinely separated parallel lanes (> 0.14 gap).
    adjacent_gap_limit = min(0.14, max(0.085, vehicle_extent * 1.85))

    ordered = sorted(entries, key=lambda item: item[0])
    clusters: list[list[tuple[float, float, float, tuple[float, float], dict[str, Any]]]] = []
    for item in ordered:
        lat, lon_min, lon_max, unit, _ = item
        if not clusters:
            clusters.append([item])
            continue
        prev_cluster = clusters[-1]
        prev_lat = prev_cluster[-1][0]
        lateral_gap = lat - prev_lat
        # Compute mean unit direction of current cluster to verify angular alignment.
        c_ux = sum(e[3][0] for e in prev_cluster)
        c_uy = sum(e[3][1] for e in prev_cluster)
        c_mag = math.hypot(c_ux, c_uy) or 1.0
        cos_sim = (unit[0] * (c_ux / c_mag)) + (unit[1] * (c_uy / c_mag))
        # Preserve a genuinely separated heavy-vehicle lane (truck/bus separated by > 0.11)
        # without splitting a single mixed continuous stream where a bus rides next to motorbikes.
        prev_has_heavy = any(e[4].get("class_name") in {"truck", "bus"} for e in prev_cluster)
        curr_is_heavy = item[4].get("class_name") in {"truck", "bus"}
        heavy_boundary = (prev_has_heavy != curr_is_heavy) and lateral_gap > max(0.11, vehicle_extent * 2.0)

        if lateral_gap <= adjacent_gap_limit and cos_sim >= 0.72 and not heavy_boundary:
            prev_cluster.append(item)
        else:
            clusters.append([item])

    return [[(e[0], e[4]) for e in grp] for grp in clusters], vehicle_extent


def _build_corridors_for_direction(
    direction: str,
    direction_tracks: list[dict[str, Any]],
    all_classified_tracks: list[tuple[dict[str, Any], str, float]],
    lane_lines: list[dict[str, Any]],
    sampled_frames: int,
    width: int,
    height: int,
    *,
    road_y_min: float = 0.0,
) -> list[dict[str, Any]]:
    """Cluster multi-frame tracks of one directional family into spatial corridors.

    Distinguishes opposing-direction conflicts (weight 1.0) from narrow perpendicular
    intersection crossing zones (weight 0.15 when crossing only <= 30% of corridor length)
    so perpendicular intersection branches do not falsely invalidate a clean primary corridor,
    while chaotic overlapping multi-direction scenes (e.g. test_traffic.mp4) remain penalized.
    """
    if not direction_tracks:
        return []
    vertical = direction in {"up", "down"}
    opposite_dir = {"up": "down", "down": "up", "left": "right", "right": "left"}[direction]
    clusters, vehicle_extent = _group_continuous_direction_tracks(direction, direction_tracks)

    corridors: list[dict[str, Any]] = []
    for cluster in clusters:
        cluster_tracks = [track for _, track in cluster]
        has_large_or_long_track = any(
            track.get("class_name") in {"truck", "bus"} and len(track.get("observations") or []) >= 4
            for track in cluster_tracks
        )
        observations = [item for track in cluster_tracks for item in track["observations"]]
        polygon = _build_perspective_lane_polygon(
            cluster_tracks, direction, vehicle_extent, road_y_min=road_y_min
        )
        left, right = min(polygon[::2]), max(polygon[::2])
        top, bottom = min(polygon[1::2]), max(polygon[1::2])
        if vertical:
            supporting_lines = [
                line for line in lane_lines
                if abs(line["dx"]) <= max(0.012, abs(line["dy"]) * 0.35)
                and left - 0.08 <= line["x_center"] <= right + 0.08
            ]
        else:
            supporting_lines = [
                line for line in lane_lines
                if abs(line["dy"]) <= max(0.012, abs(line["dx"]) * 0.35)
                and top - 0.08 <= line["y_center"] <= bottom + 0.08
            ]

        bounds = (left, top, right, bottom)
        lon_span = max(0.05, (bottom - top) if vertical else (right - left))
        opposing_conflict = 0
        perpendicular_tracks: list[tuple[dict[str, Any], str]] = []
        for other_track, other_dir, _ in all_classified_tracks:
            if other_dir == direction:
                continue
            if not _track_in_polygon_bounds(other_track, bounds):
                continue
            if other_dir == opposite_dir:
                opposing_conflict += 1
            else:
                perpendicular_tracks.append((other_track, other_dir))

        # Determine whether perpendicular tracks represent a localized intersection crossing band
        # or a clean unidirectional cross-road (with zero opposing traffic), versus chaotic
        # overlapping multi-directional traffic (where opposing/bidirectional streams collide).
        perp_lon_positions: list[float] = []
        perp_dirs: set[str] = set()
        for pt_track, pt_dir in perpendicular_tracks:
            perp_dirs.add(pt_dir)
            for cx, cy in _track_footpoints(pt_track):
                perp_lon_positions.append(cy if vertical else cx)
        perp_band_ratio = (
            (max(perp_lon_positions) - min(perp_lon_positions)) / lon_span
            if len(perp_lon_positions) >= 2
            else 0.0
        )
        localized_intersection_crossing = bool(perpendicular_tracks and perp_band_ratio <= 0.30)
        unidirectional_crossing_branch = bool(
            perpendicular_tracks and opposing_conflict == 0 and len(perp_dirs) == 1
        )
        if localized_intersection_crossing:
            perp_weight = 0.15
        elif unidirectional_crossing_branch:
            perp_weight = 0.25
        else:
            perp_weight = 1.0
        effective_competing = float(opposing_conflict) + perp_weight * float(len(perpendicular_tracks))
        raw_competing = opposing_conflict + len(perpendicular_tracks)
        corridor_agreement = len(cluster_tracks) / max(1.0, len(cluster_tracks) + effective_competing)

        support_frame_count = len({int(obs["sample_index"]) for obs in observations})
        track_support = min(1.0, len(cluster_tracks) / 4.0)
        direction_consistency = len(cluster_tracks) / len(direction_tracks)
        continuity = sum(
            min(1.0, (len(track["observations"]) - 1) / 3.0) for track in cluster_tracks
        ) / len(cluster_tracks)
        boundary_support = min(
            1.0,
            len({line["sample_index"] for line in supporting_lines}) / max(1.0, sampled_frames * 0.25),
        )
        distances = [
            res[1]
            for track in cluster_tracks
            if (res := _trajectory_direction(track)) is not None
        ]
        motion = min(1.0, _median(distances) / 0.15) if distances else 0.0
        lane_score = 0.30 * track_support + 0.30 * direction_consistency + 0.25 * continuity + 0.15 * boundary_support
        dir_score = 0.35 * corridor_agreement + 0.25 * track_support + 0.20 * continuity + 0.20 * motion
        vehicle_classes = sorted({str(track.get("class_name", "unknown")) for track in cluster_tracks})

        vec_px, vec_norm, vec_consistency = _compute_direction_vector_from_tracks(
            cluster_tracks, direction, width, height
        )

        # Strict per-corridor direction status (a strong corridor never confirms a weak corridor).
        if (
            len(cluster_tracks) >= 6
            and support_frame_count >= max(4, round(sampled_frames * 0.20))
            and corridor_agreement >= 0.70
            and dir_score >= 0.75
            and vec_px is not None
        ):
            corridor_dir_status = "validated"
        elif (
            len(cluster_tracks) >= 3
            and support_frame_count >= max(3, round(sampled_frames * 0.12))
            and corridor_agreement >= 0.60
            and dir_score >= 0.55
        ):
            corridor_dir_status = "candidate"
        elif len(cluster_tracks) >= 1:
            corridor_dir_status = "pending"
        else:
            corridor_dir_status = "unknown"

        eligible_lane_candidate = bool(len(cluster_tracks) >= 3 or (len(cluster_tracks) >= 1 and has_large_or_long_track))
        spatial_anchor = round(_median([value for value, _ in cluster]), 4)
        corridors.append({
            "type": "trajectory_corridor",
            "coordinate_space": "normalized_0_1",
            "coordinates": [round(value, 5) for value in polygon],
            "direction": direction,
            "direction_label": direction,
            "track_count": len(cluster_tracks),
            "frame_count": int(support_frame_count),
            "vehicle_classes": vehicle_classes,
            "confidence": round(lane_score, 3),
            "direction_confidence": round(dir_score, 3),
            "corridor_agreement": round(corridor_agreement, 3),
            "agreement": round(corridor_agreement, 3),
            "competing_tracks_in_corridor": int(raw_competing),
            "opposing_tracks_in_corridor": int(opposing_conflict),
            "crossing_branch_tracks": int(len(perpendicular_tracks)),
            "localized_intersection_crossing": localized_intersection_crossing,
            "direction_status": corridor_dir_status,
            "direction_vector": list(vec_px) if vec_px is not None else None,
            "direction_vector_norm": list(vec_norm) if vec_norm is not None else None,
            "vector_consistency": round(vec_consistency, 3),
            "eligible_lane_candidate": eligible_lane_candidate,
            "spatial_anchor": spatial_anchor,
            "evidence": {
                "track_support": round(track_support, 3),
                "direction_consistency": round(direction_consistency, 3),
                "corridor_agreement": round(corridor_agreement, 3),
                "track_continuity": round(continuity, 3),
                "opencv_boundary_support": round(boundary_support, 3),
                "normalized_motion": round(motion, 3),
            },
        })
    corridors.sort(key=lambda item: (item["track_count"], item["confidence"], -item["spatial_anchor"]), reverse=True)
    return corridors


def _candidate_lane_geometry(
    tracks: list[dict[str, Any]],
    lane_lines: list[dict[str, Any]],
    sampled_frames: int,
    *,
    width: int = 1000,
    height: int = 1000,
    road_y_min: float = 0.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str | None, list[dict[str, Any]]]:
    classified = [
        (track, *_trajectory_direction(track))
        for track in tracks
        if _trajectory_direction(track) is not None
    ]
    counts: dict[str, list[tuple[dict[str, Any], float]]] = {}
    for track, direction, distance in classified:
        counts.setdefault(direction, []).append((track, distance))

    all_corridors: list[dict[str, Any]] = []
    corridors_by_direction: dict[str, list[dict[str, Any]]] = {}
    for direction, items in sorted(counts.items(), key=lambda item: (-len(item[1]), item[0])):
        dir_tracks = [track for track, _ in items]
        built = _build_corridors_for_direction(
            direction,
            dir_tracks,
            classified,
            lane_lines,
            sampled_frames,
            width,
            height,
            road_y_min=road_y_min,
        )
        corridors_by_direction[direction] = built
        all_corridors.extend(built)

    direction_candidates: list[dict[str, Any]] = []
    for direction, items in sorted(counts.items(), key=lambda item: (-len(item[1]), item[0])):
        track_support = min(1.0, len(items) / 4.0)
        global_share = len(items) / max(1, len(classified))
        dir_corridors = corridors_by_direction.get(direction) or []
        best_corridor = dir_corridors[0] if dir_corridors else None
        corridor_agreement = (
            float(best_corridor["corridor_agreement"])
            if best_corridor is not None
            else global_share
        )
        continuity = sum(
            min(1.0, (len(track["observations"]) - 1) / 3.0) for track, _ in items
        ) / len(items)
        motion = min(1.0, _median([distance for _, distance in items]) / 0.15)
        frame_count = len({int(obs["sample_index"]) for track, _ in items for obs in track["observations"]})
        score = 0.35 * corridor_agreement + 0.25 * track_support + 0.20 * continuity + 0.20 * motion
        direction_candidates.append({
            "direction": direction,
            "track_count": len(items),
            "primary_corridor_tracks": int(best_corridor["track_count"]) if best_corridor else 0,
            "frame_count": frame_count,
            "confidence": round(score, 3),
            "corridor_status": best_corridor["direction_status"] if best_corridor else "unknown",
            "direction_vector": best_corridor["direction_vector"] if best_corridor else None,
            "evidence": {
                "direction_agreement": round(corridor_agreement, 3),
                "corridor_agreement": round(corridor_agreement, 3),
                "global_direction_share": round(global_share, 3),
                "independent_tracks": round(track_support, 3),
                "track_continuity": round(continuity, 3),
                "normalized_motion": round(motion, 3),
            },
        })

    # Rank direction candidates deterministically by eligibility, primary corridor strength, and confidence.
    direction_candidates.sort(
        key=lambda item: (item["track_count"] >= 3, item["track_count"], item["confidence"]),
        reverse=True,
    )

    # Assign stable deterministic corridor IDs & explicit traffic roles (primary / secondary / crossing / noise).
    all_corridors.sort(
        key=lambda item: (item["track_count"], item["direction_confidence"], -item.get("spatial_anchor", 0.0)),
        reverse=True,
    )
    per_dir_rank: dict[str, int] = {}
    for corridor in all_corridors:
        cdir = corridor["direction"]
        per_dir_rank[cdir] = per_dir_rank.get(cdir, 0) + 1
        corridor["corridor_id"] = f"corridor_{cdir}_{per_dir_rank[cdir]:02d}"
        corridor["is_primary_corridor"] = False
        corridor["corridor_role"] = "noise_or_insufficient" if corridor["direction_status"] in {"pending", "unknown"} else "secondary"

    if not direction_candidates or direction_candidates[0]["track_count"] < 3:
        return [], direction_candidates, None, all_corridors
    # Reject ambiguous tie when two competing directions have nearly equal confidence AND similar volume
    # (e.g. chaotic 4-way intersection like test_traffic.mp4 where left=8, right=8).
    if (
        len(direction_candidates) > 1
        and direction_candidates[0]["confidence"] - direction_candidates[1]["confidence"] < 0.12
        and direction_candidates[0]["track_count"] < 1.5 * direction_candidates[1]["track_count"]
    ):
        return [], direction_candidates, None, all_corridors

    direction = direction_candidates[0]["direction"]
    perpendicular_dirs = {"left", "right"} if direction in {"up", "down"} else {"up", "down"}
    selected_corridors = corridors_by_direction.get(direction) or []
    lane_candidates = [
        item for item in selected_corridors if item.get("eligible_lane_candidate")
    ]
    lane_candidates.sort(key=lambda item: (item["track_count"], item["confidence"]), reverse=True)
    if lane_candidates:
        lane_candidates[0]["is_primary_corridor"] = True
        lane_candidates[0]["corridor_role"] = "primary"
    for corridor in all_corridors:
        if corridor["is_primary_corridor"]:
            continue
        if corridor["direction_status"] in {"pending", "unknown"}:
            corridor["corridor_role"] = "noise_or_insufficient"
        elif corridor["direction"] in perpendicular_dirs:
            corridor["corridor_role"] = "crossing"
        else:
            corridor["corridor_role"] = "secondary"
    return lane_candidates, direction_candidates, direction, all_corridors


def _cluster_horizontal_lines(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    clusters: list[list[dict[str, Any]]] = []
    for line in sorted(observations, key=lambda item: item["y_center"]):
        match = None
        for cluster in clusters:
            center_y = _median([item["y_center"] for item in cluster])
            left = min(item["x1"] for item in cluster)
            right = max(item["x2"] for item in cluster)
            overlap = max(0.0, min(right, line["x2"]) - max(left, line["x1"]))
            span = max(0.001, min(right - left, line["x2"] - line["x1"]))
            if abs(center_y - line["y_center"]) <= 0.025 and overlap / span >= 0.2:
                match = cluster
                break
        if match is None:
            clusters.append([line])
        else:
            match.append(line)
    result = []
    for cluster in clusters:
        ys = [float(item["y_center"]) for item in cluster]
        med_y = _median(ys)
        y_std = math.sqrt(sum((y - med_y) ** 2 for y in ys) / len(ys)) if ys else 0.0
        slopes = [float(item.get("dy", 0.0)) / max(1e-6, float(item.get("dx", 1.0))) for item in cluster]
        mean_slope = sum(slopes) / len(slopes) if slopes else 0.0
        pos_stability = max(0.0, min(1.0, 1.0 - y_std / 0.015))
        orient_stability = max(0.0, min(1.0, 1.0 - mean_slope / 0.12))
        result.append({
            "coordinates": [
                min(item["x1"] for item in cluster),
                med_y,
                max(item["x2"] for item in cluster),
                med_y,
            ],
            "support_frames": len({item["sample_index"] for item in cluster}),
            "position_stability": round(pos_stability, 3),
            "orientation_stability": round(orient_stability, 3),
        })
    return sorted(result, key=lambda item: (-item["support_frames"], item["coordinates"][1]))


def _cluster_vertical_lines(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cluster repeated near-vertical road markings into finite line candidates."""
    clusters: list[list[dict[str, Any]]] = []
    for line in sorted(observations, key=lambda item: item["x_center"]):
        match = None
        for cluster in clusters:
            center_x = _median([item["x_center"] for item in cluster])
            top = min(item["y1"] for item in cluster)
            bottom = max(item["y2"] for item in cluster)
            overlap = max(0.0, min(bottom, line["y2"]) - max(top, line["y1"]))
            span = max(0.001, min(bottom - top, line["y2"] - line["y1"]))
            if abs(center_x - line["x_center"]) <= 0.025 and overlap / span >= 0.2:
                match = cluster
                break
        if match is None:
            clusters.append([line])
        else:
            match.append(line)
    result = []
    for cluster in clusters:
        xs = [float(item["x_center"]) for item in cluster]
        med_x = _median(xs)
        x_std = math.sqrt(sum((x - med_x) ** 2 for x in xs) / len(xs)) if xs else 0.0
        slopes = [float(item.get("dx", 0.0)) / max(1e-6, float(item.get("dy", 1.0))) for item in cluster]
        mean_slope = sum(slopes) / len(slopes) if slopes else 0.0
        pos_stability = max(0.0, min(1.0, 1.0 - x_std / 0.015))
        orient_stability = max(0.0, min(1.0, 1.0 - mean_slope / 0.35))
        result.append({
            "coordinates": [
                med_x,
                min(item["y1"] for item in cluster),
                med_x,
                max(item["y2"] for item in cluster),
            ],
            "support_frames": len({item["sample_index"] for item in cluster}),
            "position_stability": round(pos_stability, 3),
            "orientation_stability": round(orient_stability, 3),
        })
    return sorted(result, key=lambda item: (-item["support_frames"], item["coordinates"][0]))


def _line_trajectory_support(
    line: list[float],
    tracks: list[dict[str, Any]],
    direction: str | None,
) -> float:
    """Measure how many independent tracks approach/cross the finite stop line."""
    travel_vectors = {
        "up": (0.0, -1.0), "down": (0.0, 1.0),
        "left": (-1.0, 0.0), "right": (1.0, 0.0),
    }
    travel = travel_vectors.get(direction or "")
    if travel is None:
        return 0.0
    x1, y1, x2, y2 = line
    line_dx, line_dy = x2 - x1, y2 - y1
    length = math.hypot(line_dx, line_dy)
    if length < 1e-6:
        return 0.0
    normal = (-line_dy / length, line_dx / length)
    alignment = travel[0] * normal[0] + travel[1] * normal[1]
    if abs(alignment) < 0.10:
        return 0.0

    def measure(point: tuple[float, float]) -> tuple[float, float]:
        raw = (point[0] - x1) * normal[0] + (point[1] - y1) * normal[1]
        distance = raw if alignment > 0 else -raw
        projection = ((point[0] - x1) * line_dx + (point[1] - y1) * line_dy) / (length * length)
        return distance, projection

    eligible = 0
    support = 0.0
    for track in tracks:
        result = _trajectory_direction(track)
        if result is None or result[0] != direction:
            continue
        eligible += 1
        points = [
            ((item["bbox"][0] + item["bbox"][2]) / 2.0, item["bbox"][3])
            for item in track["observations"]
        ]
        crossed = False
        approached = False
        for first, second in zip(points, points[1:]):
            first_distance, _ = measure(first)
            second_distance, _ = measure(second)
            if first_distance < 0.0 <= second_distance and second_distance != first_distance:
                fraction = -first_distance / (second_distance - first_distance)
                crossing = (
                    first[0] + fraction * (second[0] - first[0]),
                    first[1] + fraction * (second[1] - first[1]),
                )
                _, projection = measure(crossing)
                crossed = crossed or -1e-6 <= projection <= 1.000001
            first_projection = measure(first)[1]
            second_projection = measure(second)[1]
            if (-0.05 <= first_projection <= 1.05 or -0.05 <= second_projection <= 1.05):
                approached = approached or min(abs(first_distance), abs(second_distance)) <= 0.035
        support += 1.0 if crossed else 0.5 if approached else 0.0
    return min(1.0, support / eligible) if eligible else 0.0


def _pedestrian_crossing_clusters(
    lines: list[dict[str, Any]],
    *,
    direction: str | None,
    sampled_frames: int,
    road_y_min: float = 0.0,
) -> list[dict[str, Any]]:
    """Find repeated parallel transverse markings on the road before selecting a stop line.

    This is deliberately an evidence record, not a semantic road-marking
    classifier. A cluster is only used to exclude its members from the
    stop-line candidate set and must stay spatially bounded (never spanning the
    entire frame from rooftops to bottom curb).
    """
    if direction in {"up", "down"}:
        filtered = [item for item in lines if float(item["y_center"]) >= road_y_min]
        ordered = sorted(filtered, key=lambda item: float(item["y_center"]))
        position_key = "y_center"
    elif direction in {"left", "right"}:
        filtered = [item for item in lines if float(item["y2"]) >= road_y_min]
        ordered = sorted(filtered, key=lambda item: float(item["x_center"]))
        position_key = "x_center"
    else:
        return []

    def _span(item: dict[str, Any]) -> tuple[float, float]:
        if direction in {"up", "down"}:
            return (float(item["x1"]), float(item["x2"]))
        return (float(item["y1"]), float(item["y2"]))

    groups: list[list[dict[str, Any]]] = []
    for line in ordered:
        line_pos = float(line[position_key])
        l_start, l_end = _span(line)
        match = None
        for candidate in groups:
            first_pos = float(candidate[0][position_key])
            last_pos = float(candidate[-1][position_key])
            if line_pos - last_pos > 0.075 or line_pos - first_pos > 0.28:
                continue
            g_start = min(_span(item)[0] for item in candidate)
            g_end = max(_span(item)[1] for item in candidate)
            ov = max(0.0, min(g_end, l_end) - max(g_start, l_start))
            denom = max(0.001, min(g_end - g_start, l_end - l_start))
            if ov / denom >= 0.30:
                match = candidate
                break
        if match is None:
            groups.append([line])
        else:
            match.append(line)

    clusters: list[dict[str, Any]] = []
    for index, group in enumerate(groups, 1):
        support_frames = len({int(item["sample_index"]) for item in group})
        # Collapse sub-pixel/Canny jitter into physically distinct stripe positions (>= 0.018 apart).
        distinct_centers: list[float] = []
        for pos in sorted(float(item[position_key]) for item in group):
            if not distinct_centers or pos - distinct_centers[-1] >= 0.018:
                distinct_centers.append(pos)
        position_span = (distinct_centers[-1] - distinct_centers[0]) if distinct_centers else 0.0
        if (
            len(group) < 3
            or len(distinct_centers) < 3
            or not (0.08 <= position_span <= 0.30)
            or support_frames < max(2, round(sampled_frames * 0.12))
        ):
            continue
        if direction in {"up", "down"}:
            polygon = [
                min(float(item["x1"]) for item in group), min(float(item["y_center"]) for item in group),
                max(float(item["x2"]) for item in group), max(float(item["y_center"]) for item in group),
            ]
        else:
            polygon = [
                min(float(item["x_center"]) for item in group), min(float(item["y1"]) for item in group),
                max(float(item["x_center"]) for item in group), max(float(item["y2"]) for item in group),
            ]
        clusters.append({
            "crossing_cluster_id": f"crossing_{index}",
            "stripe_segments": [
                ([round(item["x1"], 5), round(item["y_center"], 5), round(item["x2"], 5), round(item["y_center"], 5)]
                 if direction in {"up", "down"} else
                 [round(item["x_center"], 5), round(item["y1"], 5), round(item["x_center"], 5), round(item["y2"], 5)])
                for item in group
            ],
            "polygon": [round(value, 5) for value in polygon],
            "orientation": "transverse",
            "evidence_frames": sorted({int(item["sample_index"]) for item in group}),
            "support_frames": support_frames,
            "confidence": round(min(1.0, 0.25 * len(distinct_centers) / 3.0 + 0.75 * support_frames / max(1, sampled_frames)), 3),
            "status": "candidate",
        })
    return clusters


def _build_approaches(
    tracks: list[dict[str, Any]],
    lane_candidates: list[dict[str, Any]],
    direction_candidates: list[dict[str, Any]],
    stop_lines: list[dict[str, Any]],
    signal_candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build independent approach records from observed trajectories.

    Direction is observed only.  ``permitted_direction`` remains unknown by
    design because it requires traffic-control knowledge beyond the video.
    """
    grouped: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for track_index, track in enumerate(tracks):
        movement = _trajectory_direction(track)
        if movement is None:
            continue
        direction, _ = movement
        points = [((item["bbox"][0] + item["bbox"][2]) / 2.0, item["bbox"][3]) for item in track["observations"]]
        lateral = _median([point[0] if direction in {"up", "down"} else point[1] for point in points])
        bucket = round(lateral / 0.16)
        track["_approach_track_index"] = track_index
        grouped.setdefault((direction, bucket), []).append(track)

    approaches: list[dict[str, Any]] = []
    for approach_index, ((direction, _), approach_tracks) in enumerate(sorted(grouped.items()), 1):
        if len(approach_tracks) < 2:
            continue
        points = [
            ((item["bbox"][0] + item["bbox"][2]) / 2.0, item["bbox"][3])
            for track in approach_tracks for item in track["observations"]
        ]
        entry = min(points, key=lambda point: point[1] if direction == "down" else -point[1] if direction == "up" else point[0] if direction == "right" else -point[0])
        exit_point = max(points, key=lambda point: point[1] if direction == "down" else -point[1] if direction == "up" else point[0] if direction == "right" else -point[0])
        corridor = next((candidate for candidate in lane_candidates if candidate.get("direction") == direction), None)
        relevant_lines = [candidate for candidate in stop_lines if candidate.get("sufficient_geometry_support") and not candidate.get("ambiguous")]
        stop_line = relevant_lines[0] if len(relevant_lines) == 1 else None
        associations = []
        for signal in signal_candidates:
            coords = signal.get("coordinates") or signal.get("region")
            if not coords or len(coords) != 4:
                continue
            center = ((coords[0] + coords[2]) / 2.0, (coords[1] + coords[3]) / 2.0)
            distance = math.dist(center, exit_point)
            associations.append({"signal_id": signal.get("signal_id", f"signal_{len(associations) + 1}"), "score": round(math.exp(-distance / 0.35), 3), "distance_to_downstream_end": round(distance, 5)})
        associations.sort(key=lambda item: item["score"], reverse=True)
        association = "unknown"
        signal_id = None
        if associations:
            association = "ambiguous" if len(associations) > 1 and associations[0]["score"] - associations[1]["score"] < 0.12 else "candidate"
            if association == "candidate":
                signal_id = associations[0]["signal_id"]
        continuity = min(1.0, sum(len(track["observations"]) for track in approach_tracks) / (len(approach_tracks) * 5.0))
        direction_confidence = next((item["confidence"] for item in direction_candidates if item.get("direction") == direction), 0.0)
        approaches.append({
            "approach_id": f"approach_{approach_index:02d}",
            "track_ids": [int(track["_approach_track_index"]) for track in approach_tracks],
            "entry_region": [round(value, 5) for value in entry],
            "exit_region": [round(value, 5) for value in exit_point],
            "median_direction_vector": [round(exit_point[0] - entry[0], 5), round(exit_point[1] - entry[1], 5)],
            "observed_movement_direction": direction,
            "permitted_direction": None,
            "direction_confidence": round(float(direction_confidence), 3),
            "trajectory_support": {"track_count": len(approach_tracks), "continuity": round(continuity, 3)},
            "road_corridor": corridor,
            "lane_boundaries": [],
            "signal_association": {"status": association, "signal_id": signal_id, "candidates": associations},
            "stop_line": stop_line,
            "status": "candidate",
            "reason": "Observed trajectory only; permitted direction and road boundaries are not inferred.",
        })
    return approaches


def _line_axis_position(coords: list[float] | tuple[float, ...], direction: str | None) -> float:
    """Return the line position along the traffic travel axis (Y for up/down, X for left/right)."""
    if direction in {"left", "right"}:
        return (float(coords[0]) + float(coords[2])) / 2.0
    return (float(coords[1]) + float(coords[3])) / 2.0


def _line_axial_span(coords: list[float] | tuple[float, ...], direction: str | None) -> tuple[float, float]:
    """Return the sorted start/end interval along the line's main axis."""
    if direction in {"left", "right"}:
        a, b = float(coords[1]), float(coords[3])
    else:
        a, b = float(coords[0]), float(coords[2])
    return (min(a, b), max(a, b))


def _line_axial_overlap_ratio(
    first: list[float] | tuple[float, ...],
    second: list[float] | tuple[float, ...],
    direction: str | None,
) -> float:
    a1, a2 = _line_axial_span(first, direction)
    b1, b2 = _line_axial_span(second, direction)
    overlap = max(0.0, min(a2, b2) - max(a1, b1))
    span = max(0.001, min(a2 - a1, b2 - b1))
    return overlap / span


def _sample_profile(gray: np.ndarray, x1: float, y1: float, x2: float, y2: float, samples: int = 64) -> np.ndarray:
    height, width = gray.shape[:2]
    xs = np.clip(np.rint(np.linspace(x1, x2, samples) * (width - 1)).astype(int), 0, width - 1)
    ys = np.clip(np.rint(np.linspace(y1, y2, samples) * (height - 1)).astype(int), 0, height - 1)
    return gray[ys, xs].astype(np.float32)


def _zebra_stripe_likelihood(
    line_norm: list[float] | tuple[float, ...],
    median_gray: np.ndarray | None,
    direction: str | None,
) -> float:
    """Estimate [0, 1] likelihood of phase-coherent rectangular zebra stripes adjacent to an edge.

    Requires two parallel offset profiles on the same side of the edge (representing
    the elongated body of rectangular zebra bars) to show matching periodic bright/dark
    alternations with strong phase correlation, avoiding false positives from tree
    shadows dappled across a thin solid stop bar.
    """
    if median_gray is None or median_gray.size == 0:
        return 0.0
    x1, y1, x2, y2 = (float(v) for v in line_norm)
    length = math.hypot(x2 - x1, y2 - y1)
    if length < 0.16:
        return 0.0
    dx, dy = (x2 - x1) / length, (y2 - y1) / length
    nx, ny = -dy, dx

    def _stripe_runs(profile: np.ndarray) -> tuple[int, int, float]:
        p20 = float(np.percentile(profile, 20))
        p80 = float(np.percentile(profile, 80))
        contrast = p80 - p20
        if contrast < 38.0:
            return 0, 0, contrast
        binary = profile >= (p20 + p80) / 2.0
        duty = float(np.mean(binary))
        if not (0.22 <= duty <= 0.70):
            return 0, 0, contrast
        runs: list[bool] = []
        run_len = 1
        for prev, curr in zip(binary, binary[1:]):
            if curr == prev:
                run_len += 1
            else:
                if run_len >= 2:
                    runs.append(bool(prev))
                run_len = 1
        if run_len >= 2:
            runs.append(bool(binary[-1]))
        return sum(1 for s in runs if s), sum(1 for s in runs if not s), contrast

    best_score = 0.0
    for sign in (-1.0, 1.0):
        s1 = sign * 0.014
        s2 = sign * 0.032
        p1 = _sample_profile(
            median_gray,
            max(0.0, min(1.0, x1 + nx * s1)),
            max(0.0, min(1.0, y1 + ny * s1)),
            max(0.0, min(1.0, x2 + nx * s1)),
            max(0.0, min(1.0, y2 + ny * s1)),
            samples=80,
        )
        p2 = _sample_profile(
            median_gray,
            max(0.0, min(1.0, x1 + nx * s2)),
            max(0.0, min(1.0, y1 + ny * s2)),
            max(0.0, min(1.0, x2 + nx * s2)),
            max(0.0, min(1.0, y2 + ny * s2)),
            samples=80,
        )
        b1, d1, _ = _stripe_runs(p1)
        b2, d2, _ = _stripe_runs(p2)
        if b1 >= 3 and d1 >= 2 and b2 >= 3 and d2 >= 2:
            std1, std2 = float(np.std(p1)), float(np.std(p2))
            if std1 > 1e-3 and std2 > 1e-3:
                corr = float(np.mean((p1 - np.mean(p1)) * (p2 - np.mean(p2))) / (std1 * std2))
                if corr >= 0.65:
                    best_score = max(best_score, min(1.0, 0.70 + 0.30 * (corr - 0.65) / 0.35))
                elif corr >= 0.45:
                    best_score = max(best_score, 0.35 * (corr - 0.45) / 0.20)
    return round(best_score, 3)


def _is_zebra_stripe_pattern(
    line_norm: list[float] | tuple[float, ...],
    median_gray: np.ndarray | None,
    direction: str | None,
) -> bool:
    return _zebra_stripe_likelihood(line_norm, median_gray, direction) >= 0.65


def _solid_stop_bar_paint_score(
    line_norm: list[float] | tuple[float, ...],
    median_gray: np.ndarray | None,
) -> float:
    """Measure [0, 1] how strongly a segment looks like a continuous bright painted bar vs dark asphalt."""
    if median_gray is None or median_gray.size == 0:
        return 0.0
    x1, y1, x2, y2 = (float(v) for v in line_norm)
    length = math.hypot(x2 - x1, y2 - y1)
    if length < 0.08:
        return 0.0
    dx, dy = (x2 - x1) / length, (y2 - y1) / length
    nx, ny = -dy, dx
    on_line = _sample_profile(median_gray, x1, y1, x2, y2, samples=64)
    off_a = _sample_profile(
        median_gray,
        max(0.0, min(1.0, x1 + nx * 0.018)),
        max(0.0, min(1.0, y1 + ny * 0.018)),
        max(0.0, min(1.0, x2 + nx * 0.018)),
        max(0.0, min(1.0, y2 + ny * 0.018)),
        samples=64,
    )
    off_b = _sample_profile(
        median_gray,
        max(0.0, min(1.0, x1 - nx * 0.018)),
        max(0.0, min(1.0, y1 - ny * 0.018)),
        max(0.0, min(1.0, x2 - nx * 0.018)),
        max(0.0, min(1.0, y2 - ny * 0.018)),
        samples=64,
    )
    bg = 0.5 * (off_a + off_b)
    diff = on_line - bg
    bright_frac = float(np.mean(diff >= 6.0))
    mean_lift = max(0.0, float(np.mean(diff)))
    return round(min(1.0, 0.6 * bright_frac + 0.4 * min(1.0, mean_lift / 20.0)), 3)


def _double_edge_paint_continuity(
    first_coords: list[float],
    second_coords: list[float],
    direction: str | None,
    median_gray: np.ndarray | None,
) -> bool | None:
    """Verify whether the band between two close parallel edges is a bright solid paint stripe."""
    if median_gray is None or median_gray.size == 0:
        return None
    a1, a2 = _line_axial_span(first_coords, direction)
    b1, b2 = _line_axial_span(second_coords, direction)
    ov1, ov2 = max(a1, b1), min(a2, b2)
    if ov2 - ov1 < 0.05:
        return False
    p1 = _line_axis_position(first_coords, direction)
    p2 = _line_axis_position(second_coords, direction)
    low, high = min(p1, p2), max(p1, p2)
    gap = high - low
    mid = (low + high) / 2.0
    margin = max(0.010, gap * 0.9)
    if direction in {"left", "right"}:
        inner = _sample_profile(median_gray, mid, ov1, mid, ov2, samples=48)
        outer_a = _sample_profile(median_gray, max(0.0, low - margin), ov1, max(0.0, low - margin), ov2, samples=48)
        outer_b = _sample_profile(median_gray, min(1.0, high + margin), ov1, min(1.0, high + margin), ov2, samples=48)
    else:
        inner = _sample_profile(median_gray, ov1, mid, ov2, mid, samples=48)
        outer_a = _sample_profile(median_gray, ov1, max(0.0, low - margin), ov2, max(0.0, low - margin), samples=48)
        outer_b = _sample_profile(median_gray, ov1, min(1.0, high + margin), ov2, min(1.0, high + margin), samples=48)
    outer_mean = 0.5 * (float(np.mean(outer_a)) + float(np.mean(outer_b)))
    inner_mean = float(np.mean(inner))
    # Paint stripe is brighter than road asphalt on both sides and mostly continuous.
    bright_fraction = float(np.mean(inner >= outer_mean + 4.0))
    return bool(inner_mean >= outer_mean + 8.0 and bright_fraction >= 0.55)


def _merge_double_edge_lines(
    clusters: list[dict[str, Any]],
    direction: str | None,
    *,
    median_gray: np.ndarray | None = None,
    lane_span: float | None = None,
) -> list[dict[str, Any]]:
    """Merge the top/bottom (or left/right) edges of a single thick painted stop bar.

    Never merges >=3 evenly spaced zebra stripes or two distinct separated lines.
    """
    if len(clusters) < 2:
        return [dict(item) for item in clusters]
    ordered = sorted((dict(item) for item in clusters), key=lambda item: _line_axis_position(item["coordinates"], direction))
    # Adaptive thickness cap relative to lane extent; when photometric continuity confirms a solid
    # painted bar between two edges, allow perspective-thick bars near the camera while rejecting zebra series.
    max_bar_thickness = min(0.055, max(0.015, (lane_span or 0.25) * 0.14))
    merged: list[dict[str, Any]] = []
    index = 0
    while index < len(ordered):
        current = ordered[index]
        if index + 1 < len(ordered):
            nxt = ordered[index + 1]
            pos_a = _line_axis_position(current["coordinates"], direction)
            pos_b = _line_axis_position(nxt["coordinates"], direction)
            gap = abs(pos_b - pos_a)
            overlap = _line_axial_overlap_ratio(current["coordinates"], nxt["coordinates"], direction)
            # Reject merge if a third parallel stripe sits nearby (zebra crossing series).
            near_third = any(
                other_idx not in {index, index + 1}
                and min(
                    abs(_line_axis_position(ordered[other_idx]["coordinates"], direction) - pos_a),
                    abs(_line_axis_position(ordered[other_idx]["coordinates"], direction) - pos_b),
                ) <= max(0.06, 3.0 * gap)
                and _line_axial_overlap_ratio(ordered[other_idx]["coordinates"], current["coordinates"], direction) >= 0.35
                for other_idx in range(len(ordered))
            )
            if 0.0 <= gap <= max_bar_thickness and overlap >= 0.50 and not near_third:
                paint_ok = _double_edge_paint_continuity(
                    current["coordinates"], nxt["coordinates"], direction, median_gray
                )
                if paint_ok is True or (paint_ok is None and gap <= 0.024 and overlap >= 0.65):
                    mid_pos = (pos_a + pos_b) / 2.0
                    a1, a2 = _line_axial_span(current["coordinates"], direction)
                    b1, b2 = _line_axial_span(nxt["coordinates"], direction)
                    span_start, span_end = min(a1, b1), max(a2, b2)
                    coords = (
                        [mid_pos, span_start, mid_pos, span_end]
                        if direction in {"left", "right"}
                        else [span_start, mid_pos, span_end, mid_pos]
                    )
                    merged.append({
                        "coordinates": coords,
                        "support_frames": max(int(current["support_frames"]), int(nxt["support_frames"])),
                        "merged_double_edge": True,
                        "merged_edge_gap": round(gap, 5),
                        "position_stability": round(
                            max(float(current.get("position_stability", 0.85)), float(nxt.get("position_stability", 0.85))), 3
                        ),
                        "orientation_stability": round(
                            max(float(current.get("orientation_stability", 0.85)), float(nxt.get("orientation_stability", 0.85))), 3
                        ),
                    })
                    index += 2
                    continue
        merged.append(current)
        index += 1
    return sorted(merged, key=lambda item: (-int(item["support_frames"]), _line_axis_position(item["coordinates"], direction)))


def _estimate_road_y_min(
    vehicle_frames: list[list[dict[str, Any]]],
    tracks: list[dict[str, Any]],
    lane_candidate: dict[str, Any] | None,
    signal_roi_norm: tuple[float, float, float, float] | None,
    direction: str | None,
) -> float:
    """Estimate upper normalized Y boundary of the drivable road surface (excludes sky/roofs/far clutter)."""
    moving_foot_ys: list[float] = []
    all_foot_ys: list[float] = []
    for track in tracks:
        is_moving = _trajectory_direction(track) is not None
        for obs in track.get("observations") or []:
            fy = float(obs["bbox"][3])
            all_foot_ys.append(fy)
            if is_moving:
                moving_foot_ys.append(fy)
    foot_ys = moving_foot_ys if len(moving_foot_ys) >= 4 else all_foot_ys
    if not foot_ys:
        for frame_items in vehicle_frames:
            for item in frame_items:
                foot_ys.append(float(item["bbox"][3]))
    if foot_ys:
        ordered = sorted(foot_ys)
        p10 = ordered[max(0, int(0.10 * (len(ordered) - 1)))]
        road_y_min = max(0.18, p10 - 0.04)
    else:
        road_y_min = 0.25

    if lane_candidate is not None and direction in {"up", "down"}:
        poly = lane_candidate["coordinates"]
        lane_top = min(float(v) for v in poly[1::2])
        road_y_min = max(0.18, min(road_y_min, lane_top))

    if signal_roi_norm is not None and direction in {"up", "down", None}:
        signal_y2 = float(signal_roi_norm[3])
        if signal_y2 <= 0.45:
            # Lines above an overhead traffic signal are wires, roofs, or sign gantries.
            if lane_candidate is None:
                road_y_min = max(road_y_min, signal_y2 + 0.02)
            else:
                lane_top = min(float(v) for v in lane_candidate["coordinates"][1::2])
                if lane_top >= signal_y2:
                    road_y_min = max(road_y_min, signal_y2 + 0.02)
    return min(0.85, road_y_min)


def _tracks_in_lane_corridor(
    tracks: list[dict[str, Any]],
    lane_candidate: dict[str, Any] | None,
    direction: str | None,
) -> list[dict[str, Any]]:
    """Return tracks matching target direction and falling within the target lane corridor."""
    if direction is None:
        return []
    matched: list[dict[str, Any]] = []
    lane_bounds = None
    if lane_candidate is not None:
        poly = lane_candidate["coordinates"]
        xs = [float(v) for v in poly[::2]]
        ys = [float(v) for v in poly[1::2]]
        lane_bounds = (min(xs), min(ys), max(xs), max(ys))
    for track in tracks:
        movement = _trajectory_direction(track)
        if movement is None or movement[0] != direction:
            continue
        if lane_bounds is None:
            matched.append(track)
            continue
        lx1, ly1, lx2, ly2 = lane_bounds
        centers = [
            ((float(obs["bbox"][0]) + float(obs["bbox"][2])) / 2.0, float(obs["bbox"][3]))
            for obs in track["observations"]
        ]
        inside = sum(
            1 for cx, cy in centers
            if (lx1 - 0.05 <= cx <= lx2 + 0.05) and (ly1 - 0.05 <= cy <= ly2 + 0.05)
        )
        if inside >= max(1, len(centers) // 2):
            matched.append(track)
    return matched


def _cross_traffic_corridor_bounds(
    tracks: list[dict[str, Any]],
    direction: str | None,
) -> tuple[float, float] | None:
    """Return the normalized position span along the target axis occupied by perpendicular branches."""
    if direction not in {"up", "down", "left", "right"}:
        return None
    perpendicular = {"left", "right"} if direction in {"up", "down"} else {"up", "down"}
    positions: list[float] = []
    cross_track_count = 0
    for track in tracks:
        movement = _trajectory_direction(track)
        if movement is None or movement[0] not in perpendicular:
            continue
        cross_track_count += 1
        for obs in track["observations"]:
            box = obs["bbox"]
            pos = float(box[3]) if direction in {"up", "down"} else (float(box[0]) + float(box[2])) / 2.0
            positions.append(pos)
    if cross_track_count < 2 or not positions:
        return None
    ordered = sorted(positions)
    return (ordered[max(0, int(0.15 * (len(ordered) - 1)))], ordered[min(len(ordered) - 1, int(0.85 * (len(ordered) - 1)))])


def _evaluate_stop_line_candidate(
    line_norm: list[float] | tuple[float, float, float, float],
    *,
    source: str,
    support_frames: int,
    sampled_frames: int,
    direction: str | None,
    lane_candidate: dict[str, Any] | None,
    target_tracks: list[dict[str, Any]],
    all_tracks: list[dict[str, Any]],
    road_y_min: float,
    crossing_clusters: list[dict[str, Any]],
    cross_corridor: tuple[float, float] | None,
    median_gray: np.ndarray | None = None,
    detector_confidence: float | None = None,
    merged_double_edge: bool = False,
    vehicle_region: tuple[float, float, float, float] | None = None,
    position_stability: float | None = None,
    orientation_stability: float | None = None,
) -> dict[str, Any]:
    """Unified geometric validation for both YOLO-D and OpenCV/Hough stop-line candidates."""
    x1, y1, x2, y2 = (float(v) for v in line_norm)
    line_dx, line_dy = x2 - x1, y2 - y1
    length = math.hypot(line_dx, line_dy)
    x_mid, y_mid = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    rejections: list[str] = []

    if length < 0.08:
        rejections.append("line_too_short")

    # Reject frame-border artifacts (e.g. bottom video border at y=0.999 in 4K videos).
    if direction in {"left", "right"}:
        if x_mid <= 0.02 or x_mid >= 0.98:
            rejections.append("frame_border_edge")
    else:
        if y_mid <= 0.03 or y_mid >= 0.97:
            rejections.append("frame_border_edge")

    travel_vectors = {
        "up": (0.0, -1.0), "down": (0.0, 1.0),
        "left": (-1.0, 0.0), "right": (1.0, 0.0),
    }
    alignment = 1.0
    if direction in travel_vectors and length >= 1e-6:
        normal = (-line_dy / length, line_dx / length)
        travel = travel_vectors[direction]
        alignment = abs(travel[0] * normal[0] + travel[1] * normal[1])
        if alignment < 0.70:
            rejections.append("parallel_or_oblique_to_direction")

    # Reject lines on sky, rooftops, or overhead wires.
    if direction in {"left", "right"}:
        if max(y1, y2) < road_y_min:
            rejections.append("above_road_surface")
    else:
        if y_mid < road_y_min:
            rejections.append("above_road_surface")

    # Reject pedestrian crossings using multi-feature crosswalk likelihood
    # (multi-stripe cluster membership + periodic zebra texture + solid paint distinction).
    solid_bar_score = _solid_stop_bar_paint_score(line_norm, median_gray)
    zebra_score = _zebra_stripe_likelihood(line_norm, median_gray, direction)
    # Use tighter band padding when the line itself exhibits continuous solid paint
    # so a genuine solid stop bar located just upstream of a crosswalk is never discarded.
    cluster_margin = 0.015 if (solid_bar_score >= 0.45 and zebra_score < 0.50) else 0.035
    in_crossing_cluster = False
    for cluster in crossing_clusters:
        poly = cluster.get("polygon") or []
        if len(poly) != 4:
            continue
        cx1, cy1, cx2, cy2 = (float(v) for v in poly)
        if direction in {"left", "right"}:
            pos_close = (cx1 - cluster_margin <= x_mid <= cx2 + cluster_margin)
            ov = max(0.0, min(max(y1, y2), cy2) - max(min(y1, y2), cy1))
            span = max(0.001, min(abs(y2 - y1), cy2 - cy1))
        else:
            pos_close = (cy1 - cluster_margin <= y_mid <= cy2 + cluster_margin)
            ov = max(0.0, min(max(x1, x2), cx2) - max(min(x1, x2), cx1))
            span = max(0.001, min(abs(x2 - x1), cx2 - cx1))
        if pos_close and ov / span >= 0.25:
            in_crossing_cluster = True
            break
    crosswalk_likelihood = round(
        min(
            1.0,
            max(
                0.85 if in_crossing_cluster else 0.0,
                zebra_score,
                (0.75 if in_crossing_cluster else 0.0) + 0.25 * zebra_score,
            ) * (0.85 if (solid_bar_score >= 0.60 and not in_crossing_cluster and zebra_score < 0.65) else 1.0),
        ),
        3,
    )
    is_crossing = bool(in_crossing_cluster or zebra_score >= 0.65)
    if is_crossing:
        rejections.append("pedestrian_crossing")

    # Lane ROI overlap, corridor span, and other-branch / far-side rejection.
    lane_overlap = 0.0
    lane_position = 0.0
    road_position = 0.0
    partial_corridor_overlap = False
    if lane_candidate is not None and direction in {"up", "down"}:
        poly = lane_candidate["coordinates"]
        lane_left, lane_right = min(poly[::2]), max(poly[::2])
        lane_top, lane_bottom = min(poly[1::2]), max(poly[1::2])
        lane_width = max(0.001, lane_right - lane_left)
        lane_overlap = min(1.0, max(0.0, min(max(x1, x2), lane_right) - max(min(x1, x2), lane_left)) / lane_width)
        lane_position = float(lane_top - 0.04 <= y_mid <= lane_bottom + 0.04)
        road_position = max(0.0, 1.0 - abs(y_mid - 0.68) / 0.32)
        if lane_overlap < 0.25:
            rejections.append("outside_lane_roi")
        elif lane_overlap < 0.50:
            if lane_position >= 1.0 and not is_crossing:
                partial_corridor_overlap = True
            else:
                rejections.append("outside_lane_roi")
        if lane_position < 1.0:
            rejections.append("outside_lane_span")
    elif lane_candidate is not None and direction in {"left", "right"}:
        poly = lane_candidate["coordinates"]
        lane_left, lane_right = min(poly[::2]), max(poly[::2])
        lane_top, lane_bottom = min(poly[1::2]), max(poly[1::2])
        lane_height = max(0.001, lane_bottom - lane_top)
        lane_overlap = min(1.0, max(0.0, min(max(y1, y2), lane_bottom) - max(min(y1, y2), lane_top)) / lane_height)
        lane_position = float(lane_left - 0.04 <= x_mid <= lane_right + 0.04)
        road_position = max(0.0, 1.0 - abs(x_mid - 0.50) / 0.50)
        if lane_overlap < 0.25:
            rejections.append("outside_lane_roi")
        elif lane_overlap < 0.50:
            if lane_position >= 1.0 and not is_crossing:
                partial_corridor_overlap = True
            else:
                rejections.append("outside_lane_roi")
        if lane_position < 1.0:
            rejections.append("outside_lane_span")
    elif direction is None:
        road_position = max(0.0, 1.0 - abs(y_mid - 0.78) / 0.35)

    # Independent vehicle-activity region correlation (includes stationary red-light traffic).
    vehicle_region_overlap = 0.0
    if vehicle_region is not None:
        vx1, vy1, vx2, vy2 = vehicle_region
        if direction in {"left", "right"}:
            ov = max(0.0, min(max(y1, y2), vy2) - max(min(y1, y2), vy1))
            span = max(0.001, abs(y2 - y1))
            in_depth = float(vx1 - 0.06 <= x_mid <= vx2 + 0.06)
        else:
            ov = max(0.0, min(max(x1, x2), vx2) - max(min(x1, x2), vx1))
            span = max(0.001, abs(x2 - x1))
            in_depth = float(vy1 - 0.06 <= y_mid <= vy2 + 0.06)
        vehicle_region_overlap = min(1.0, ov / span) * (1.0 if in_depth else 0.4)

    # Reject lines located beyond the perpendicular cross-traffic corridor (far side of intersection).
    if cross_corridor is not None and direction in {"up", "down", "left", "right"}:
        c_min, c_max = cross_corridor
        if (
            (direction == "up" and y_mid < c_min - 0.02)
            or (direction == "down" and y_mid > c_max + 0.02)
            or (direction == "left" and x_mid < c_min - 0.02)
            or (direction == "right" and x_mid > c_max + 0.02)
        ):
            rejections.append("far_side_of_intersection")

    trajectory = _line_trajectory_support([x1, y1, x2, y2], target_tracks, direction) if direction else 0.0
    if lane_candidate is not None and direction is not None and trajectory < 0.20:
        # Check if line actually serves a different traffic branch instead of target lane.
        other_tracks = [track for track in all_tracks if track not in target_tracks]
        other_support = max(
            (_line_trajectory_support([x1, y1, x2, y2], other_tracks, alt_dir) for alt_dir in ("up", "down", "left", "right")),
            default=0.0,
        )
        if other_support > trajectory and other_support >= 0.20:
            rejections.append("other_traffic_branch")

    temporal = support_frames / max(1, sampled_frames)
    pos_stab = float(position_stability) if position_stability is not None else (0.85 if support_frames >= 3 else 0.5)
    orient_stab = float(orientation_stability) if orientation_stability is not None else alignment
    independent_visual_score = (
        0.30 * temporal
        + 0.25 * pos_stab
        + 0.20 * orient_stab
        + 0.15 * vehicle_region_overlap
        + 0.10 * road_position
    )
    if source == "yoloD":
        raw_conf = float(detector_confidence or 0.0)
        if raw_conf < 0.35:
            rejections.append("low_detector_confidence")
        if support_frames < 3:
            rejections.append("insufficient_temporal_support")
        score = raw_conf
        sufficient = (
            not rejections
            and raw_conf >= 0.35
            and support_frames >= 3
            and direction is not None
            and trajectory >= 0.20
            and (
                (lane_candidate is not None and lane_overlap >= 0.50)
                or (lane_candidate is None and vehicle_region_overlap >= 0.50)
            )
        )
    else:
        if lane_candidate is not None and direction is not None:
            score = (
                0.25 * temporal
                + 0.25 * lane_overlap
                + 0.30 * trajectory
                + 0.10 * lane_position
                + 0.10 * road_position
            )
            sufficient = (
                not rejections
                and score >= 0.55
                and lane_overlap >= 0.50
                and trajectory >= 0.20
            )
        elif direction is not None:
            # Direction is known without full lane_roi: require trajectory crossing + vehicle-region + visual stability.
            score = (
                0.25 * temporal
                + 0.25 * vehicle_region_overlap
                + 0.30 * trajectory
                + 0.10 * pos_stab
                + 0.10 * orient_stab
            )
            sufficient = (
                not rejections
                and score >= 0.55
                and vehicle_region_overlap >= 0.50
                and trajectory >= 0.20
                and pos_stab >= 0.80
                and orient_stab >= 0.80
            )
        else:
            # Missing direction/trajectory relation: report honest capped diagnostic confidence
            # from independent visual stability, but NEVER mark sufficient_geometry_support=True.
            score = min(0.68, independent_visual_score) if not rejections else min(0.35, independent_visual_score)
            sufficient = False

    if is_crossing:
        line_type = "pedestrian_crossing"
        line_classification = "crosswalk"
    elif "parallel_or_oblique_to_direction" in rejections:
        line_type = "candidate_line"
        line_classification = "lane_marking"
    elif any(r in rejections for r in ("frame_border_edge", "outside_lane_roi", "outside_lane_span", "far_side_of_intersection", "other_traffic_branch")):
        line_type = "candidate_line"
        line_classification = "road_edge"
    elif any(r in rejections for r in ("above_road_surface", "low_detector_confidence", "line_too_short", "insufficient_temporal_support")):
        line_type = "candidate_line"
        line_classification = "shadow_or_texture_noise"
    else:
        line_type = "stop_line_candidate"
        line_classification = "stop_line"

    orientation_deg = round(math.degrees(math.atan2(line_dy, line_dx)), 2) if length >= 1e-6 else 0.0
    if abs(line_dy) <= max(0.012, abs(line_dx) * 0.22):
        orientation_label = "horizontal"
    elif abs(line_dx) <= max(0.012, abs(line_dy) * 0.22):
        orientation_label = "vertical"
    else:
        orientation_label = "oblique"

    if lane_candidate is None:
        position_relative_to_corridor = "unlinked_no_corridor"
    elif "far_side_of_intersection" in rejections:
        position_relative_to_corridor = "far_side_of_intersection"
    elif "outside_lane_roi" in rejections or "outside_lane_span" in rejections:
        position_relative_to_corridor = "outside_corridor"
    elif partial_corridor_overlap:
        position_relative_to_corridor = "partial_corridor_overlap"
    else:
        position_relative_to_corridor = "within_corridor"

    temporal_consistency = round(
        min(1.0, 0.45 * temporal + 0.30 * pos_stab + 0.25 * orient_stab),
        3,
    )
    geom_status = "rejected" if rejections else "candidate"

    return {
        "source": source,
        "detection_method": source,
        "coordinate_space": "normalized_0_1",
        "coordinates": [round(x1, 5), round(y1, 5), round(x2, 5), round(y2, 5)],
        "orientation_deg": orientation_deg,
        "orientation": orientation_label,
        "position_relative_to_corridor": position_relative_to_corridor,
        "support_frames": int(support_frames),
        "frame_support": int(support_frames),
        "presence_ratio": round(temporal, 3),
        "temporal_consistency": temporal_consistency,
        "crosswalk_likelihood": crosswalk_likelihood,
        "line_classification": line_classification,
        "confidence": round(float(score), 4 if source == "yoloD" else 3),
        "sufficient_geometry_support": bool(sufficient),
        "ambiguous": False,
        "line_type": line_type,
        "geometry_status": geom_status,
        "merged_double_edge": bool(merged_double_edge),
        "partial_corridor_overlap": bool(partial_corridor_overlap),
        "rejection_reasons": rejections,
        "evidence": {
            "temporal_support": round(temporal, 3),
            "position_stability": round(pos_stab, 3),
            "orientation_stability": round(orient_stab, 3),
            "lane_overlap": round(lane_overlap, 3),
            "vehicle_region_overlap": round(vehicle_region_overlap, 3),
            "trajectory_relation": round(trajectory, 3),
            "lane_position": round(lane_position, 3),
            "road_position": round(road_position, 3),
            "direction_normal_alignment": round(alignment, 3),
            "independent_visual_score": round(independent_visual_score, 3),
            "solid_paint_score": round(solid_bar_score, 3),
            "zebra_texture_score": round(zebra_score, 3),
            "crosswalk_likelihood": crosswalk_likelihood,
        },
    }


def classify_road_topology(
    tracks: Sequence[dict[str, Any]],
    corridor_directions: Sequence[dict[str, Any]] = (),
) -> str:
    """Classify observed road topology into one_way, two_way, multi_approach, or unknown.

    Never forces a topology when directional trajectory evidence is insufficient.
    """
    dir_counts: dict[str, int] = {}
    for corr in corridor_directions:
        if str(corr.get("corridor_role") or "") == "noise_or_insufficient":
            continue
        d = str(corr.get("direction") or "").lower()
        tc = int(corr.get("track_count") or 0)
        if d in {"up", "down", "left", "right"} and tc > 0:
            dir_counts[d] = max(dir_counts.get(d, 0), tc)

    for track in tracks:
        res = _trajectory_direction(track)
        if res is not None and res[0] in {"up", "down", "left", "right"}:
            dir_counts[res[0]] = dir_counts.get(res[0], 0) + 1

    active_dirs = {d for d, cnt in dir_counts.items() if cnt >= 1}
    total_moving = sum(dir_counts.values())
    if not active_dirs or total_moving < 2:
        return "unknown"

    has_vert = bool(active_dirs & {"up", "down"})
    has_horiz = bool(active_dirs & {"left", "right"})
    if has_vert and has_horiz:
        return "multi_approach"
    if {"up", "down"}.issubset(active_dirs) or {"left", "right"}.issubset(active_dirs):
        return "two_way"
    if len(active_dirs) == 1 and total_moving >= 2:
        return "one_way"
    return "unknown"


def _detect_active_content_bbox(frame: np.ndarray, *, dark_threshold: float = 14.0) -> tuple[int, int, int, int]:
    """Detect active non-pillarbox/non-letterbox content rectangle in source-frame pixels."""
    if frame is None or frame.size == 0:
        return (0, 0, 0, 0)
    h, w = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    col_mean = gray.mean(axis=0)
    non_dark_x = np.where(col_mean > dark_threshold)[0]
    if len(non_dark_x) >= max(32, int(w * 0.40)):
        ax1 = int(non_dark_x[0])
        ax2 = int(non_dark_x[-1]) + 1
        # Only strip genuine pillarbox borders (>= 12 px) to avoid clipping edge pixels.
        if ax1 < 12:
            ax1 = 0
        if (w - ax2) < 12:
            ax2 = w
    else:
        ax1, ax2 = 0, w
    return (ax1, 0, ax2, h)


def _detect_signals_multiscale_and_horizontal(
    frame: np.ndarray,
    signal_detector: Any,
    *,
    imgsz: int,
    conf: float = 0.25,
    active_bbox: tuple[int, int, int, int] | None = None,
) -> list[dict[str, Any]]:
    """Run YOLO-B on full frame + upper-half high-res crop + 90-deg rotated horizontal-gantry pass.

    Preserves exact compatibility with mock detectors in unit tests by running
    multi-scale / rotated passes only on real Ultralytics YOLO detectors (having `.model`)
    and frames >= 320x240. Never modifies checkpoint weights.
    """
    h, w = frame.shape[:2]
    raw_dets: list[dict[str, Any]] = []

    def _collect(result_obj: Any, transform_fn: Any, *, min_conf: float = 0.0, horiz_only: bool = False) -> None:
        names = getattr(result_obj, "names", {}) or {}
        for box in getattr(result_obj, "boxes", []) or []:
            try:
                c_val = float(box.conf[0]) if getattr(box, "conf", None) is not None else 1.0
                if c_val < min_conf:
                    continue
                bx1, by1, bx2, by2 = (float(v) for v in box.xyxy[0].tolist())
                fx1, fy1, fx2, fy2 = transform_fn(bx1, by1, bx2, by2)
                fx1, fx2 = sorted((max(0.0, min(float(w), fx1)), max(0.0, min(float(w), fx2))))
                fy1, fy2 = sorted((max(0.0, min(float(h), fy1)), max(0.0, min(float(h), fy2))))
                bw_px, bh_px = fx2 - fx1, fy2 - fy1
                if bw_px < 4.0 or bh_px < 4.0:
                    continue
                if horiz_only and bw_px <= bh_px * 1.15:
                    continue
                cls_id = int(box.cls[0])
                raw_dets.append({
                    "bbox": (fx1, fy1, fx2, fy2),
                    "class_id": cls_id,
                    "class_name": str(names.get(cls_id, "")),
                    "confidence": c_val,
                })
            except (AttributeError, IndexError, TypeError, ValueError):
                continue

    # Pass 1: Standard full-frame pass (compatible with all unit-test mocks).
    result_full = signal_detector.predict(source=frame, imgsz=imgsz, conf=conf, verbose=False)[0]
    _collect(result_full, lambda x1, y1, x2, y2: (x1, y1, x2, y2))

    # Passes 2 & 3: Real Ultralytics detector on large frames -> upper-half high-res + 90-deg CW horizontal pass.
    # Task 16 perf: only run expensive 960px upper-crop & 90-deg rotated passes when Pass 1 did not already
    # find a strong traffic light (conf >= 0.50), preserving horizontal gantry recall (e.g. Download.mp4)
    # while eliminating ~48 redundant 960px CPU inferences per video.
    pass1_strong = any(float(d.get("confidence", 0.0)) >= 0.50 for d in raw_dets)
    if (not pass1_strong) and hasattr(signal_detector, "model") and w >= 320 and h >= 240:
        ax1, _ay1, ax2, _ay2 = active_bbox if active_bbox is not None else _detect_active_content_bbox(frame)
        top_h = max(64, int(round(h * 0.50)))
        if ax2 - ax1 >= 120 and top_h >= 64:
            top_crop = frame[0:top_h, ax1:ax2]
            top_h_actual, top_w_actual = top_crop.shape[:2]
            hi_imgsz = max(960, int(imgsz))
            result_top = signal_detector.predict(source=top_crop, imgsz=hi_imgsz, conf=conf, verbose=False)[0]
            _collect(result_top, lambda x1, y1, x2, y2: (ax1 + x1, y1, ax1 + x2, y2))

            # Rotate upper-half 90 deg CW so horizontal gantry traffic lights become vertical for YOLO-B.
            # Mapping CW (h_orig=top_h, w_orig=top_w -> rot shape (top_w, top_h)):
            # rot_x = top_h - 1 - orig_y  => orig_y = top_h - 1 - rot_x
            # rot_y = orig_x              => orig_x = rot_y
            top_cw = cv2.rotate(top_crop, cv2.ROTATE_90_CLOCKWISE)
            result_cw = signal_detector.predict(source=top_cw, imgsz=hi_imgsz, conf=max(conf, 0.45), verbose=False)[0]
            _collect(
                result_cw,
                lambda rx1, ry1, rx2, ry2: (
                    ax1 + ry1,
                    (top_h_actual - 1.0) - rx2,
                    ax1 + ry2,
                    (top_h_actual - 1.0) - rx1,
                ),
                min_conf=0.45,
                horiz_only=True,
            )

    if len(raw_dets) > 1:
        raw_dets = class_aware_nms(raw_dets, iou_threshold=0.45)
    return raw_dets


def estimate_upload_context(
    video_path: Path,
    vehicle_detector: Any,
    *,
    conf: float,
    imgsz: int,
    signal_detector: Any | None = None,
    stop_line_detector: Any | None = None,
) -> MediaAnalysisContext:
    """Build per-upload geometry candidates from vehicle detections, optional YOLO-D, and OpenCV.

    Candidate geometry remains diagnostic unless every component passes its
    independent confidence and cross-consistency gates. Only then are the
    corresponding active geometry fields marked validated for this upload.
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("Không đọc được frame mẫu để lập MediaAnalysisContext.")
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if width <= 0 or height <= 0 or frame_count <= 0:
        cap.release()
        raise RuntimeError("Video upload thiếu kích thước hoặc frame count hợp lệ.")
    sample_count = min(24, frame_count)
    sample_indices = sorted({round(index * (frame_count - 1) / max(1, sample_count - 1)) for index in range(sample_count)})
    vehicle_boxes: list[tuple[float, float, float, float]] = []
    vehicle_support_frames: set[int] = set()
    vehicle_frames: list[list[dict[str, Any]]] = []
    signal_observations: list[dict[str, Any]] = []
    horizontal_lines: list[dict[str, Any]] = []
    vertical_lines: list[dict[str, Any]] = []
    lane_lines: list[dict[str, Any]] = []
    sample_grays: list[np.ndarray] = []
    active_bboxes: list[tuple[int, int, int, int]] = []
    evidence_frames: set[int] = set()
    stop_line_stabilizer = StopLineStabilizer()
    stop_line_geometry = None
    stop_line_mask_count = 0
    stop_line_detection_enabled = stop_line_detector is not None
    sampled = 0
    try:
        for sample_index, frame_index in enumerate(sample_indices):
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
            ok, frame = cap.read()
            if not ok:
                continue
            sampled += 1
            active_bboxes.append(_detect_active_content_bbox(frame))
            frame_vehicles: list[dict[str, Any]] = []
            result = vehicle_detector.predict(source=frame, imgsz=imgsz, conf=conf, verbose=False)[0]
            names = getattr(result, "names", {}) or {}
            for box in getattr(result, "boxes", []) or []:
                try:
                    class_id = int(box.cls[0])
                    name = names.get(class_id, "")
                    if name not in {"car", "motorcycle", "motorbike", "truck", "bus"}:
                        continue
                    raw = tuple(float(v) for v in box.xyxy[0].tolist())
                    normalized = (
                        max(0.0, min(1.0, raw[0] / width)),
                        max(0.0, min(1.0, raw[1] / height)),
                        max(0.0, min(1.0, raw[2] / width)),
                        max(0.0, min(1.0, raw[3] / height)),
                    )
                    frame_vehicles.append({
                        "class_name": name,
                        "bbox": normalized,
                    })
                    vehicle_boxes.append(raw)
                    vehicle_support_frames.add(frame_index)
                except (AttributeError, IndexError, TypeError, ValueError):
                    continue
            vehicle_frames.append(frame_vehicles)
            if frame_vehicles:
                evidence_frames.add(frame_index)
            if signal_detector is not None:
                active_bbox = _detect_active_content_bbox(frame)
                frame_sig_dets = _detect_signals_multiscale_and_horizontal(
                    frame,
                    signal_detector,
                    imgsz=imgsz,
                    conf=0.25,
                    active_bbox=active_bbox,
                )
                for sig_det in frame_sig_dets:
                    raw = sig_det["bbox"]
                    obs_class = str(sig_det["class_name"])
                    if not is_luminous_traffic_light(frame, raw, obs_class):
                        continue
                    # Multi-aspect traffic lights (e.g. circular RED + co-illuminated green right-turn arrow)
                    # must preserve circular RED for straight-through signal state instead of collapsing to green.
                    aspects = analyze_signal_head_aspects(frame, raw)
                    if aspects.get("multi_aspect") and aspects.get("circular") == "red":
                        obs_class = "traffic_light_red"
                    coordinates = (
                        max(0.0, min(1.0, raw[0] / width)),
                        max(0.0, min(1.0, raw[1] / height)),
                        max(0.0, min(1.0, raw[2] / width)),
                        max(0.0, min(1.0, raw[3] / height)),
                    )
                    signal_observations.append({
                        "sample_index": sample_index,
                        "bbox": coordinates,
                        "class_name": obs_class,
                        "confidence": float(sig_det["confidence"]),
                    })
                    evidence_frames.add(frame_index)
            if stop_line_detector is not None:
                # Sample optional YOLO-D proposals; retain raw confidence for diagnostics
                # while requiring full confidence, temporal, and geometric validation.
                result_d = stop_line_detector.predict(source=frame, imgsz=imgsz, conf=0.01, verbose=False)[0]
                d_candidates = extract_stop_line_candidates(
                    result_d,
                    frame.shape,
                    confidence_threshold=0.01,
                    frame_index=frame_index,
                )
                stop_line_mask_count += len(d_candidates)
                updated_geometry = stop_line_stabilizer.update(d_candidates)
                if updated_geometry is not None:
                    stop_line_geometry = updated_geometry.as_dict()
                    if updated_geometry.status == "validated":
                        evidence_frames.add(frame_index)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if len(sample_grays) < 24:
                # Cap median-frame height for speed/memory while keeping aspect ratio.
                if max(width, height) > 960:
                    scale = 960.0 / max(width, height)
                    sample_grays.append(cv2.resize(gray, (max(1, round(width * scale)), max(1, round(height * scale))), interpolation=cv2.INTER_AREA))
                else:
                    sample_grays.append(gray)
            edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 60, 160)
            lines = cv2.HoughLinesP(
                edges,
                1,
                math.pi / 180,
                threshold=max(20, round(width * 0.045)),
                minLineLength=max(20, round(width * 0.08)),
                maxLineGap=max(6, round(width * 0.01)),
            )
            if lines is not None:
                for raw in lines.reshape(-1, 4):
                    x1, y1, x2, y2 = (int(value) for value in raw)
                    nx1, nx2 = sorted((x1 / width, x2 / width))
                    ny1, ny2 = sorted((y1 / height, y2 / height))
                    dx, dy = nx2 - nx1, ny2 - ny1
                    if dx >= 0.12 and dy <= max(0.012, dx * 0.12):
                        line_observation = {
                            "sample_index": sample_index,
                            "x1": nx1, "x2": nx2,
                            "y_center": (ny1 + ny2) / 2.0,
                            "dx": dx, "dy": dy,
                        }
                        horizontal_lines.append(line_observation)
                        lane_lines.append({
                            "sample_index": sample_index,
                            "x_center": (nx1 + nx2) / 2.0,
                            "y_center": (ny1 + ny2) / 2.0,
                            "dx": dx, "dy": dy,
                        })
                    if dy >= 0.12 and dx <= max(0.012, dy * 0.35):
                        vertical_observation = {
                            "sample_index": sample_index,
                            "x_center": (nx1 + nx2) / 2.0,
                            "y1": ny1, "y2": ny2,
                            "dx": dx, "dy": dy,
                        }
                        vertical_lines.append(vertical_observation)
                        lane_lines.append({
                            "sample_index": sample_index,
                            "x_center": (nx1 + nx2) / 2.0,
                            "y_center": (ny1 + ny2) / 2.0,
                            "dx": dx, "dy": dy,
                        })
    finally:
        cap.release()

    median_gray = np.median(np.stack(sample_grays, axis=0), axis=0).astype(np.uint8) if sample_grays else None

    detection_roi = None
    if len(vehicle_boxes) >= 8:
        x1 = min(box[0] for box in vehicle_boxes)
        y1 = min(box[1] for box in vehicle_boxes)
        x2 = max(box[2] for box in vehicle_boxes)
        y2 = max(box[3] for box in vehicle_boxes)
        padx, pady = max(8, int((x2 - x1) * 0.08)), max(8, int((y2 - y1) * 0.08))
        candidate = (max(0, int(x1 - padx)), max(0, int(y1 - pady)), min(width, int(x2 + padx)), min(height, int(y2 + pady)))
        coverage = (candidate[2] - candidate[0]) * (candidate[3] - candidate[1]) / (width * height)
        if 0.05 <= coverage < 0.98:
            detection_roi = candidate

    tracks = _associate_vehicle_samples(vehicle_frames)
    vehicle_trajectories = []
    for track in tracks:
        direction_result = _trajectory_direction(track)
        vehicle_trajectories.append({
            "class_name": track["class_name"],
            "direction": direction_result[0] if direction_result else None,
            "motion_confidence": round(min(1.0, direction_result[1] / 0.15), 3) if direction_result else 0.0,
            "observations": [
                {"sample_index": item["sample_index"], "bbox": [round(float(value), 5) for value in item["bbox"]]}
                for item in track["observations"]
            ],
        })
    # Estimate preliminary road-surface top boundary from footpoints before corridor polygon construction
    # so perspective lane polygons exclude sky/rooftop regions when footpoint evidence is available.
    prelim_road_y_min = _estimate_road_y_min(vehicle_frames, tracks, None, None, None) if tracks else 0.0
    lane_candidates, direction_candidates, selected_direction, all_corridors = _candidate_lane_geometry(
        tracks, lane_lines, sampled, width=width, height=height, road_y_min=prelim_road_y_min
    )
    lane_candidate = lane_candidates[0] if lane_candidates else None

    # Signal clustering & scoring (strictly in normalized [0, 1] space before pixel conversion).
    # Step 1: Per-frame deduplication so overlapping sub-boxes of the SAME traffic-light housing
    # in the same frame (e.g. upper + lower lamp on one pole) do not create false frame-to-frame jitter.
    def _canonical_signal_state(raw_name: str) -> str:
        low = str(raw_name or "").strip().lower()
        if "red" in low:
            return "red"
        if "yellow" in low or "amber" in low:
            return "yellow"
        if "green" in low:
            return "green"
        return "other"

    by_frame_signals: dict[int, list[dict[str, Any]]] = {}
    for observation in signal_observations:
        by_frame_signals.setdefault(int(observation["sample_index"]), []).append(observation)

    per_frame_merged_signals: list[dict[str, Any]] = []
    for frame_idx, frame_obs in sorted(by_frame_signals.items()):
        subgroups: list[list[dict[str, Any]]] = []
        for obs in frame_obs:
            b = obs["bbox"]
            c = ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
            matched = None
            for grp in subgroups:
                for other in grp:
                    ob = other["bbox"]
                    oc = ((ob[0] + ob[2]) / 2.0, (ob[1] + ob[3]) / 2.0)
                    iou = _xyxy_iou(b, ob)
                    horiz_ov = max(0.0, min(b[2], ob[2]) - max(b[0], ob[0])) / max(0.001, min(b[2] - b[0], ob[2] - ob[0]))
                    if iou >= 0.15 or (math.dist(c, oc) <= 0.055 and horiz_ov >= 0.50):
                        matched = grp
                        break
                if matched is not None:
                    break
            if matched is None:
                subgroups.append([obs])
            else:
                matched.append(obs)
        for grp in subgroups:
            gx1 = min(item["bbox"][0] for item in grp)
            gy1 = min(item["bbox"][1] for item in grp)
            gx2 = max(item["bbox"][2] for item in grp)
            gy2 = max(item["bbox"][3] for item in grp)
            best_obs = max(grp, key=lambda item: float(item["confidence"]))
            per_frame_merged_signals.append({
                "sample_index": frame_idx,
                "bbox": (gx1, gy1, gx2, gy2),
                "confidence": float(best_obs["confidence"]),
                "class_name": best_obs.get("class_name", ""),
                "raw_observations": grp,
            })

    # Step 2: Cross-frame temporal clustering (keeps distinct signal heads separate).
    signal_clusters: list[list[dict[str, Any]]] = []
    for merged_obs in per_frame_merged_signals:
        box = merged_obs["bbox"]
        center = ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
        cluster = next((
            group for group in signal_clusters
            if any(
                _xyxy_iou(box, other["bbox"]) >= 0.20
                or math.dist(center, (
                    (other["bbox"][0] + other["bbox"][2]) / 2.0,
                    (other["bbox"][1] + other["bbox"][3]) / 2.0,
                )) <= 0.065
                for other in group
            )
        ), None)
        if cluster is None:
            signal_clusters.append([merged_obs])
        else:
            cluster.append(merged_obs)

    vehicle_region = (
        (detection_roi[0] / width, detection_roi[1] / height,
         detection_roi[2] / width, detection_roi[3] / height)
        if detection_roi is not None else None
    )
    if vehicle_region is None and vehicle_boxes:
        vehicle_region = (
            min(box[0] for box in vehicle_boxes) / width,
            min(box[1] for box in vehicle_boxes) / height,
            max(box[2] for box in vehicle_boxes) / width,
            max(box[3] for box in vehicle_boxes) / height,
        )

    signal_candidates: list[tuple[int, int, int, int]] = []
    scored_signals: list[dict[str, Any]] = []
    signal_roi = None
    signal_roi_norm: tuple[float, float, float, float] | None = None
    min_signal_frames = max(2, round(sampled * 0.10))
    for cluster in signal_clusters:
        frame_boxes = [item["bbox"] for item in cluster]
        raw_items = [raw for item in cluster for raw in item["raw_observations"]]
        # Use trimmed bounds across frames when rich to prevent single-frame outlier expansion
        # (and avoid grabbing countdown timers or bare poles), while retaining full coverage for compact clusters.
        if len(frame_boxes) >= 4:
            x1 = float(np.percentile([box[0] for box in frame_boxes], 10))
            y1 = float(np.percentile([box[1] for box in frame_boxes], 10))
            x2 = float(np.percentile([box[2] for box in frame_boxes], 90))
            y2 = float(np.percentile([box[3] for box in frame_boxes], 90))
            padx, pady = max(0.010, (x2 - x1) * 0.20), max(0.014, (y2 - y1) * 0.16)
        else:
            x1, y1 = min(box[0] for box in frame_boxes), min(box[1] for box in frame_boxes)
            x2, y2 = max(box[2] for box in frame_boxes), max(box[3] for box in frame_boxes)
            padx, pady = max(0.015, (x2 - x1) * 0.35), max(0.025, (y2 - y1) * 0.35)
        region = (max(0.0, x1 - padx), max(0.0, y1 - pady),
                  min(1.0, x2 + padx), min(1.0, y2 + pady))
        region_px = _denormalize_line(region, width, height)
        support = len({item["sample_index"] for item in cluster})
        temporal = support / max(1, sampled)
        detector_confidence = _median([float(item["confidence"]) for item in cluster])

        # Per-frame centroid stability (immune to multi-box same-frame duplicates and normal
        # vertical box elongation when a stationary signal head changes phase, e.g. yellow -> red+arrow).
        cxs = [(box[0] + box[2]) / 2.0 for box in frame_boxes]
        cys = [(box[1] + box[3]) / 2.0 for box in frame_boxes]
        med_cx, med_cy = _median(cxs), _median(cys)
        std_x = math.sqrt(sum((v - med_cx) ** 2 for v in cxs) / len(cxs))
        std_y = math.sqrt(sum((v - med_cy) ** 2 for v in cys) / len(cys))
        mad_x = _median([abs(v - med_cx) for v in cxs])
        mad_y = _median([abs(v - med_cy) for v in cys])
        # Use robust MAD-based jitter when the pole's horizontal alignment is rock-solid (stationary pole
        # undergoing a phase transition between single-bulb yellow and two-bulb red+arrow).
        if len(frame_boxes) >= 6 and std_x <= 0.012 and mad_y <= 0.012:
            pos_jitter = std_x + mad_y
        else:
            pos_jitter = std_x + std_y
        position_stability = max(0.0, min(1.0, 1.0 - pos_jitter / 0.04))

        state_counts: dict[str, int] = {}
        for item in raw_items:
            st = _canonical_signal_state(item.get("class_name", ""))
            state_counts[st] = state_counts.get(st, 0) + 1
        known_state_total = sum(cnt for key, cnt in state_counts.items() if key in {"red", "yellow", "green"})
        dominant_known = max((cnt for key, cnt in state_counts.items() if key in {"red", "yellow", "green"}), default=0)
        state_stability = (
            (known_state_total / max(1, len(raw_items))) * (0.5 + 0.5 * (dominant_known / max(1, known_state_total)))
            if known_state_total > 0 else 0.0
        )

        box_ws = [box[2] - box[0] for box in frame_boxes]
        box_hs = [box[3] - box[1] for box in frame_boxes]
        med_w, med_h = _median(box_ws), _median(box_hs)
        med_area = med_w * med_h
        plausibility = 1.0
        if med_w > 0.18 or med_h > 0.35 or med_area > 0.045:
            plausibility *= 0.25
        if med_cy > 0.65:
            plausibility *= 0.30
        elif med_cy > 0.52:
            plausibility *= 0.70
        if med_area < 0.00015:
            plausibility *= 0.50

        # Separate independent signal detection quality from vehicle/corridor association.
        spatial = 0.0
        if vehicle_region is not None:
            vx1, vy1, vx2, vy2 = vehicle_region
            cx, cy = (region[0] + region[2]) / 2.0, (region[1] + region[3]) / 2.0
            dx, dy = max(vx1 - cx, 0.0, cx - vx2), max(vy1 - cy, 0.0, cy - vy2)
            spatial = math.exp(-math.hypot(dx, dy) / 0.25)

        det_quality = min(1.0, detector_confidence / 0.55) if detector_confidence >= 0.38 else detector_confidence
        independent_quality = (
            0.35 * temporal
            + 0.25 * det_quality
            + 0.20 * position_stability
            + 0.10 * state_stability
            + 0.10 * plausibility
        ) * (0.5 + 0.5 * plausibility)

        # Reject single-frame noise, implausible boxes (sky/buildings/vehicles), unstable jumps, or weak detections.
        sig_rejections: list[str] = []
        if support < min_signal_frames:
            sig_rejections.append("insufficient_temporal_support")
        if plausibility < 0.55:
            sig_rejections.append("implausible_size_or_position")
        if position_stability < 0.35:
            sig_rejections.append("unstable_position")
        if detector_confidence < 0.32:
            sig_rejections.append("low_detector_confidence")
        if known_state_total == 0:
            sig_rejections.append("no_known_signal_state")

        score = independent_quality if not sig_rejections else min(0.35, independent_quality)
        cluster_status = "rejected" if sig_rejections else ("estimated" if score >= 0.65 else "candidate")
        scored_signals.append({
            "coordinate_space": "normalized_0_1",
            "coordinates": [round(v, 5) for v in region],
            "roi_px": list(region_px),
            "support_frames": support,
            "detection_count": len(raw_items),
            "presence_ratio": round(temporal, 3),
            "confidence": round(score, 3),
            "signal_quality_score": round(independent_quality, 3),
            "position_stability": round(position_stability, 3),
            "observed_classes": dict(sorted(state_counts.items())),
            "observed_states": sorted(k for k in state_counts if k in {"red", "yellow", "green"}),
            "geometry_status": cluster_status,
            "status": cluster_status,
            "rejection_reasons": sig_rejections,
            "associated_corridor_ids": [],
            "corridor_association_status": "unlinked_no_corridor",
            "evidence": {
                "temporal_support": round(temporal, 3),
                "detector_confidence": round(detector_confidence, 3),
                "vehicle_region_association": round(spatial, 3),
                "position_stability": round(position_stability, 3),
                "state_stability": round(state_stability, 3),
                "size_position_plausibility": round(plausibility, 3),
                "independent_signal_quality": round(independent_quality, 3),
            },
        })
    scored_signals.sort(key=lambda item: (item["status"] != "rejected", item["confidence"], item["support_frames"]), reverse=True)
    for signal_index, signal in enumerate(scored_signals, 1):
        sid = f"signal_{signal_index:02d}"
        signal["signal_id"] = sid
        signal["signal_cluster_id"] = sid
        if signal["status"] != "rejected":
            signal_candidates.append(tuple(int(v) for v in signal["roi_px"]))

    valid_signals = [item for item in scored_signals if item["status"] != "rejected"]
    plausible_signals = [
        item for item in valid_signals
        if item["evidence"].get("size_position_plausibility", 0.0) >= 0.70
        and item["support_frames"] >= min_signal_frames
    ]
    s0_states = set(plausible_signals[0].get("observed_states") or ()) if len(plausible_signals) > 0 else set()
    s1_states = set(plausible_signals[1].get("observed_states") or ()) if len(plausible_signals) > 1 else set()
    s0_cy = 0.5 * (plausible_signals[0]["coordinates"][1] + plausible_signals[0]["coordinates"][3]) if len(plausible_signals) > 0 else 0.0
    s1_cy = 0.5 * (plausible_signals[1]["coordinates"][1] + plausible_signals[1]["coordinates"][3]) if len(plausible_signals) > 1 else 0.0
    # Overhead gantry + lower pole repeater on the same approach share identical single state at distinct vertical levels.
    same_repeater_state = bool(len(s0_states) == 1 and s0_states == s1_states and abs(s0_cy - s1_cy) >= 0.12)
    ambiguous_signal_clusters = bool(
        len(plausible_signals) > 1
        and plausible_signals[0]["confidence"] >= 0.65
        and plausible_signals[1]["confidence"] >= 0.65
        and (plausible_signals[0]["confidence"] - plausible_signals[1]["confidence"]) < 0.15
        and not same_repeater_state
    )
    if scored_signals:
        scored_signals[0]["evidence"]["cluster_separation"] = round(
            1.0 if len(plausible_signals) <= 1 else max(0.0, min(1.0, (plausible_signals[0]["confidence"] - plausible_signals[1]["confidence"]) / 0.25)),
            3,
        )
        scored_signals[0]["evidence"]["ambiguous_competing_clusters"] = ambiguous_signal_clusters
    if valid_signals:
        best = valid_signals[0]
        if (
            best["support_frames"] >= min_signal_frames
            and best["confidence"] >= 0.65
            and best["evidence"].get("size_position_plausibility", 0.0) >= 0.65
        ):
            signal_roi_norm = tuple(float(v) for v in best["coordinates"])
            signal_roi = _denormalize_line(signal_roi_norm, width, height)

    # Compute road-surface bounds before crossing detection so rooftop/sky edges never form crossing clusters.
    road_y_min = _estimate_road_y_min(vehicle_frames, tracks, lane_candidate, signal_roi_norm, selected_direction)
    # Prevent vehicle_detection_roi from collapsing to None when raw vehicle coverage >= 0.98
    # by falling back to the perspective-bounded road surface envelope.
    detection_roi_fallback_used = False
    if detection_roi is None and len(vehicle_boxes) >= 8:
        road_top_px = max(0, min(height - 1, round(road_y_min * height)))
        road_boxes = [box for box in vehicle_boxes if box[3] >= road_top_px]
        if len(road_boxes) >= 4:
            rx1 = max(0, int(min(box[0] for box in road_boxes)))
            ry1 = max(road_top_px, int(min(box[1] for box in road_boxes)))
            rx2 = min(width, int(max(box[2] for box in road_boxes)))
            ry2 = min(height, int(max(box[3] for box in road_boxes)))
            if rx2 > rx1 and ry2 > ry1:
                road_cov = (rx2 - rx1) * (ry2 - ry1) / max(1, width * height)
                if 0.05 <= road_cov < 0.96:
                    detection_roi = (rx1, ry1, rx2, ry2)
                    detection_roi_fallback_used = True

    # Build per-corridor direction summaries across ALL directional branches (without dropping secondary corridors).
    corridor_directions: list[dict[str, Any]] = []
    for corridor in all_corridors:
        poly_px = _denormalize_polygon(corridor["coordinates"], width, height)
        corridor_directions.append({
            "corridor_id": corridor["corridor_id"],
            "corridor_role": str(corridor.get("corridor_role", "secondary")),
            "direction": corridor["direction"],
            "direction_label": corridor["direction"],
            "direction_vector": list(corridor["direction_vector"]) if corridor.get("direction_vector") else None,
            "direction_vector_norm": list(corridor["direction_vector_norm"]) if corridor.get("direction_vector_norm") else None,
            "vector_consistency": float(corridor.get("vector_consistency", 0.0)),
            "confidence": float(corridor.get("direction_confidence", 0.0)),
            "lane_confidence": float(corridor.get("confidence", 0.0)),
            "track_count": int(corridor.get("track_count", 0)),
            "frame_count": int(corridor.get("frame_count", 0)),
            "corridor_agreement": float(corridor.get("corridor_agreement", 0.0)),
            "agreement": float(corridor.get("corridor_agreement", 0.0)),
            "competing_tracks_in_corridor": int(corridor.get("competing_tracks_in_corridor", 0)),
            "opposing_tracks_in_corridor": int(corridor.get("opposing_tracks_in_corridor", 0)),
            "crossing_branch_tracks": int(corridor.get("crossing_branch_tracks", 0)),
            "status": str(corridor.get("direction_status", "unknown")),
            "is_primary_corridor": bool(corridor.get("is_primary_corridor", False)),
            "spatial_region": list(poly_px),
            "polygon_norm": list(corridor["coordinates"]),
            "polygon_px": list(poly_px),
            "vehicle_classes": list(corridor.get("vehicle_classes") or []),
        })

    # Build multi-lane target corridors for all adjacent lanes sharing selected_direction
    # without ever merging opposing or perpendicular traffic directions.
    target_corridors: list[dict[str, Any]] = []
    if selected_direction is not None and lane_candidates:
        same_dir_lanes = [item for item in lane_candidates if item.get("direction") == selected_direction]
        for idx, item in enumerate(same_dir_lanes, 1):
            poly_px = _denormalize_polygon(item["coordinates"], width, height)
            target_corridors.append({
                "corridor_id": item.get("corridor_id") or f"corridor_{selected_direction}_{idx:02d}",
                "direction": selected_direction,
                "direction_status": str(item.get("direction_status", "candidate")),
                "direction_vector": list(item["direction_vector"]) if item.get("direction_vector") else None,
                "direction_vector_norm": list(item["direction_vector_norm"]) if item.get("direction_vector_norm") else None,
                "corridor_agreement": float(item.get("corridor_agreement", 0.0)),
                "frame_count": int(item.get("frame_count", 0)),
                "polygon_norm": list(item["coordinates"]),
                "polygon_px": list(poly_px),
                "track_count": int(item.get("track_count", 0)),
                "vehicle_classes": list(item.get("vehicle_classes") or []),
                "confidence": float(item.get("confidence", 0.0)),
                "associated_stop_line": None,
                "associated_signal_id": scored_signals[0]["signal_id"] if scored_signals and signal_roi is not None else None,
                "signal_status": "estimated" if signal_roi is not None else "unverified",
            })

    target_tracks = _tracks_in_lane_corridor(tracks, lane_candidate, selected_direction)
    cross_corridor = _cross_traffic_corridor_bounds(tracks, selected_direction)

    # Identify pedestrian crossing clusters on the road surface before stop-line scoring.
    transverse_lines = horizontal_lines if selected_direction in {"up", "down", None} else vertical_lines
    crossing_direction = selected_direction or "up"
    crossing_clusters = _pedestrian_crossing_clusters(
        transverse_lines,
        direction=crossing_direction,
        sampled_frames=sampled,
        road_y_min=road_y_min,
    )

    # Cluster Hough markings and merge double edges of a single thick painted stop bar.
    lane_span = None
    if lane_candidate is not None:
        poly = lane_candidate["coordinates"]
        if selected_direction in {"left", "right"}:
            lane_span = max(poly[::2]) - min(poly[::2])
        else:
            lane_span = max(poly[1::2]) - min(poly[1::2])

    raw_line_clusters = [
        item for item in (
            _cluster_horizontal_lines(horizontal_lines)
            if selected_direction in {"up", "down"}
            else _cluster_vertical_lines(vertical_lines)
            if selected_direction in {"left", "right"}
            else _cluster_horizontal_lines(horizontal_lines)
        )
        if item["support_frames"] >= (
            max(2, round(sampled * 0.12))
            if selected_direction is not None
            else max(4, round(sampled * 0.35))
        )
    ]
    line_clusters = _merge_double_edge_lines(
        raw_line_clusters,
        selected_direction,
        median_gray=median_gray,
        lane_span=lane_span,
    )

    # Always evaluate OpenCV/Hough candidates (never wiped merely because YOLO-D exists).
    all_hough_evaluated: list[dict[str, Any]] = []
    for candidate in line_clusters:
        evaluated = _evaluate_stop_line_candidate(
            candidate["coordinates"],
            source="opencv_hough",
            support_frames=candidate["support_frames"],
            sampled_frames=sampled,
            direction=selected_direction,
            lane_candidate=lane_candidate,
            target_tracks=target_tracks,
            all_tracks=tracks,
            road_y_min=road_y_min,
            crossing_clusters=crossing_clusters,
            cross_corridor=cross_corridor,
            median_gray=median_gray,
            merged_double_edge=bool(candidate.get("merged_double_edge")),
            vehicle_region=vehicle_region,
            position_stability=candidate.get("position_stability"),
            orientation_stability=candidate.get("orientation_stability"),
        )
        all_hough_evaluated.append(evaluated)

    # Task 14F: Also feed temporal-median background paint stop-line candidates through the exact
    # same geometric & crosswalk validation gate (never bypassing road/corridor/crosswalk rules).
    if median_gray is not None and selected_direction not in {"left", "right"}:
        mg_h, mg_w = median_gray.shape[:2]
        scaled_road_roi: list[int] | None = None
        if vehicle_region is not None and len(vehicle_region) == 4:
            vrx1, vry1, vrx2, vry2 = (float(v) for v in vehicle_region)
            scaled_road_roi = [
                int(round(vrx1 * mg_w)), int(round(vry1 * mg_h)),
                int(round(vrx2 * mg_w)), int(round(vry1 * mg_h)),
                int(round(vrx2 * mg_w)), int(round(vry2 * mg_h)),
                int(round(vrx1 * mg_w)), int(round(vry2 * mg_h)),
            ]
        bg_cands = estimate_stop_line_candidates(
            median_gray,
            min_y_ratio=max(0.30, road_y_min),
            road_roi=scaled_road_roi,
        )
        for bg in bg_cands:
            ep = bg.get("endpoints")
            if not ep or len(ep) != 4:
                continue
            bg_norm = [
                max(0.0, min(1.0, float(ep[0]) / max(1, mg_w))),
                max(0.0, min(1.0, float(ep[1]) / max(1, mg_h))),
                max(0.0, min(1.0, float(ep[2]) / max(1, mg_w))),
                max(0.0, min(1.0, float(ep[3]) / max(1, mg_h))),
            ]
            bg_eval = _evaluate_stop_line_candidate(
                bg_norm,
                source="background_paint",
                support_frames=max(3, round(sampled * 0.50)),
                sampled_frames=sampled,
                direction=selected_direction,
                lane_candidate=lane_candidate,
                target_tracks=target_tracks,
                all_tracks=tracks,
                road_y_min=road_y_min,
                crossing_clusters=crossing_clusters,
                cross_corridor=cross_corridor,
                median_gray=median_gray,
                vehicle_region=vehicle_region,
                position_stability=0.90,
                orientation_stability=0.90,
            )
            all_hough_evaluated.append(bg_eval)

    # Keep road-surface non-crossing candidates in scored_lines; filter out sky/roof/border/zebra noise.
    hard_exclude = {
        "above_road_surface",
        "frame_border_edge",
        "parallel_or_oblique_to_direction",
        "pedestrian_crossing",
        "line_too_short",
    }
    scored_lines = [
        item for item in all_hough_evaluated
        if not any(reason in hard_exclude for reason in item["rejection_reasons"])
        and (
            selected_direction is not None
            or math.hypot(
                item["coordinates"][2] - item["coordinates"][0],
                item["coordinates"][3] - item["coordinates"][1],
            ) >= 0.22
        )
    ]
    scored_lines.sort(key=lambda item: (item["sufficient_geometry_support"], item["confidence"], item["support_frames"]), reverse=True)

    # Check ambiguity and direction-aware nearby parallel lines (Y for up/down, X for left/right).
    in_lane_lines = [
        item for item in scored_lines
        if "outside_lane_roi" not in item["rejection_reasons"]
        and "outside_lane_span" not in item["rejection_reasons"]
        and "far_side_of_intersection" not in item["rejection_reasons"]
        and "other_traffic_branch" not in item["rejection_reasons"]
    ]
    ambiguous_lines = (
        len(in_lane_lines) > 1
        and in_lane_lines[0]["confidence"] >= 0.45
        and in_lane_lines[1]["confidence"] >= 0.45
        and in_lane_lines[0]["confidence"] - in_lane_lines[1]["confidence"] < 0.12
    )
    for item in scored_lines:
        item["ambiguous"] = ambiguous_lines and item in in_lane_lines
        if item["ambiguous"]:
            item["sufficient_geometry_support"] = False
        item_pos = _line_axis_position(item["coordinates"], selected_direction)
        nearby_parallel = [
            other for other in scored_lines
            if other is not item
            and abs(_line_axis_position(other["coordinates"], selected_direction) - item_pos) <= 0.12
            and _line_axial_overlap_ratio(other["coordinates"], item["coordinates"], selected_direction) >= 0.25
        ]
        item["evidence"]["parallel_marking_competition"] = round(
            min(1.0, len(nearby_parallel) / 2.0), 3
        )
        # Three or more close parallel markings indicate a crossing/ladder pattern;
        # two distinct close lines remain ambiguous without mislabeling a single stop bar.
        if len(nearby_parallel) >= 2:
            item["line_type"] = "pedestrian_crossing"
            item["line_classification"] = "crosswalk"
            item["geometry_status"] = "rejected"
            item["crosswalk_likelihood"] = round(max(float(item.get("crosswalk_likelihood", 0.0)), 0.85), 3)
            item["evidence"]["crosswalk_likelihood"] = item["crosswalk_likelihood"]
            item["sufficient_geometry_support"] = False
            if "pedestrian_crossing" not in item["rejection_reasons"]:
                item["rejection_reasons"].append("pedestrian_crossing")
        elif len(nearby_parallel) == 1 and item in in_lane_lines and ambiguous_lines:
            item["sufficient_geometry_support"] = False
            item["crosswalk_likelihood"] = round(max(float(item.get("crosswalk_likelihood", 0.0)), 0.30), 3)
            item["evidence"]["crosswalk_likelihood"] = item["crosswalk_likelihood"]

    # Evaluate optional YOLO-D geometry with the exact same road/lane/direction criteria.
    yolo_d_evaluated: dict[str, Any] | None = None
    if stop_line_detection_enabled and stop_line_geometry is not None:
        yolo_d_norm = _normalize_line(stop_line_geometry["endpoints"], width, height)
        yolo_d_evaluated = _evaluate_stop_line_candidate(
            yolo_d_norm,
            source="yoloD",
            support_frames=int(stop_line_geometry.get("support_frames", 1)),
            sampled_frames=sampled,
            direction=selected_direction,
            lane_candidate=lane_candidate,
            target_tracks=target_tracks,
            all_tracks=tracks,
            road_y_min=road_y_min,
            crossing_clusters=crossing_clusters,
            cross_corridor=cross_corridor,
            median_gray=median_gray,
            detector_confidence=float(stop_line_geometry.get("confidence", 0.0)),
            vehicle_region=vehicle_region,
        )
        stop_line_geometry = {
            **stop_line_geometry,
            "normalized_endpoints": yolo_d_evaluated["coordinates"],
            "geometry_valid": bool(yolo_d_evaluated["sufficient_geometry_support"]),
            "line_type": yolo_d_evaluated["line_type"],
            "rejection_reasons": list(yolo_d_evaluated["rejection_reasons"]),
            "evidence": dict(yolo_d_evaluated["evidence"]),
        }
        if yolo_d_evaluated["rejection_reasons"]:
            stop_line_geometry["status"] = (
                "rejected_low_confidence"
                if "low_detector_confidence" in yolo_d_evaluated["rejection_reasons"]
                else "rejected_geometry"
            )

    # Determine whether YOLO-D passes all quality & geometric gates; otherwise fall back to Hough.
    yolo_d_usable_for_validation = bool(
        yolo_d_evaluated is not None
        and stop_line_geometry is not None
        and not yolo_d_evaluated["rejection_reasons"]
        and yolo_d_evaluated["sufficient_geometry_support"]
    )
    eligible_hough_candidates = [
        item for item in scored_lines
        if item["line_type"] == "stop_line_candidate"
        and not item["rejection_reasons"]
    ]
    hough_fallback_used = bool(
        (not stop_line_detection_enabled)
        or (not yolo_d_usable_for_validation)
    )
    active_stop_line_candidates = (
        [yolo_d_evaluated]
        if yolo_d_usable_for_validation and yolo_d_evaluated is not None
        else eligible_hough_candidates
    )
    approaches = _build_approaches(
        tracks, lane_candidates, direction_candidates, active_stop_line_candidates, scored_signals
    )

    vehicle_support = len(vehicle_support_frames) / max(1, sampled)
    detection_density = min(1.0, len(vehicle_boxes) / max(8.0, sampled * 2.0))
    roi_coverage = 0.0
    if detection_roi is not None:
        coverage = (
            (detection_roi[2] - detection_roi[0]) * (detection_roi[3] - detection_roi[1])
            / (width * height)
        )
        roi_coverage = min(1.0, coverage / 0.25) if coverage < 0.95 else 0.0
    confidence = {
        "vehicle_detection_roi": round(
            0.35 * vehicle_support + 0.25 * detection_density + 0.40 * roi_coverage
            if detection_roi is not None else 0.0, 3
        ),
        "signal_roi": valid_signals[0]["confidence"] if valid_signals else 0.0,
        "lane_roi": lane_candidates[0]["confidence"] if lane_candidates else 0.0,
        "allowed_direction": (
            direction_candidates[0]["confidence"] if selected_direction is not None else 0.0
        ),
        "stop_line": (
            float(yolo_d_evaluated["confidence"])
            if yolo_d_usable_for_validation and yolo_d_evaluated is not None
            else (
                float(eligible_hough_candidates[0]["confidence"])
                if eligible_hough_candidates
                else (float(scored_lines[0]["confidence"]) if scored_lines else 0.0)
            )
        ),
    }
    geometry_status = {
        "vehicle_detection_roi": "estimated" if detection_roi else "unknown",
        "signal_roi": "estimated" if signal_roi else ("candidate" if valid_signals else "unknown"),
        "lane_roi": "candidate" if lane_candidates else "unknown",
        "allowed_direction": "candidate" if direction_candidates else "unknown",
        "stop_line": "unknown",
    }
    if detection_roi is not None and confidence["vehicle_detection_roi"] >= 0.85:
        geometry_status["vehicle_detection_roi"] = "validated"
    lane_roi = None
    allowed_direction = None
    stop_line = None

    if lane_candidates:
        best_lane = lane_candidates[0]
        if (
            best_lane["confidence"] >= 0.75
            and best_lane["track_count"] >= 6
            and best_lane["evidence"].get("track_continuity", 0.0) >= 0.75
            and best_lane["evidence"].get("opencv_boundary_support", 0.0) >= 0.35
        ):
            lane_roi = _denormalize_polygon(best_lane["coordinates"], width, height)
            geometry_status["lane_roi"] = "validated"

    # Derive primary direction_vector from multi-frame trajectories when consistent (never fabricated).
    direction_vector: tuple[int, int, int, int] | None = None
    direction_vector_norm: tuple[float, float] | None = None
    direction_vector_consistency = 0.0
    if selected_direction is not None and lane_candidate is not None and lane_candidate.get("direction_vector"):
        raw_vec = lane_candidate["direction_vector"]
        direction_vector = (int(raw_vec[0]), int(raw_vec[1]), int(raw_vec[2]), int(raw_vec[3]))
        raw_norm = lane_candidate.get("direction_vector_norm")
        direction_vector_norm = (float(raw_norm[0]), float(raw_norm[1])) if raw_norm else None
        direction_vector_consistency = float(lane_candidate.get("vector_consistency", 0.0))
    elif selected_direction is not None:
        direction_vector, direction_vector_norm, direction_vector_consistency = _compute_direction_vector_from_tracks(
            target_tracks, selected_direction, width, height
        )

    if selected_direction is not None and direction_candidates:
        best_direction = direction_candidates[0]
        corridor_dir_agreement = float(
            best_direction["evidence"].get(
                "corridor_agreement",
                best_direction["evidence"].get("direction_agreement", 0.0),
            )
        )
        if (
            best_direction["direction"] == selected_direction
            and best_direction["confidence"] >= 0.75
            and best_direction["track_count"] >= 8
            and corridor_dir_agreement >= 0.65
            and direction_vector is not None
        ):
            allowed_direction = selected_direction
            geometry_status["allowed_direction"] = "validated"
        else:
            allowed_direction = None
            geometry_status["allowed_direction"] = "candidate" if direction_candidates else "unknown"

    # Ensure direction_vector always matches allowed_direction if validated, or selected_direction if candidate.
    expected_vector_dir = allowed_direction or selected_direction
    if direction_vector is not None and expected_vector_dir in {"up", "down", "left", "right"}:
        vdx, vdy = direction_vector[2] - direction_vector[0], direction_vector[3] - direction_vector[1]
        vlabel = ("right" if vdx > 0 else "left") if abs(vdx) >= abs(vdy) else ("down" if vdy > 0 else "up")
        if math.hypot(vdx, vdy) < 5.0 or vlabel != expected_vector_dir:
            direction_vector = None
            direction_vector_norm = None
            direction_vector_consistency = 0.0

    # Select validated stop-line (YOLO-D first ONLY if validated & geometrically sound; else Hough fallback).
    # Lane ROI is NOT the sole mandatory requirement: if allowed_direction + trajectory crossing +
    # vehicle-region overlap + independent multi-frame stability hold, stop-line can validate independently.
    # Conversely, if movement-direction / trajectory relation is missing, stop-line MUST remain candidate.
    active_stop_line_source = "none"
    if yolo_d_usable_for_validation and yolo_d_evaluated is not None and stop_line_geometry is not None:
        has_direction_and_spatial = bool(
            allowed_direction is not None
            and yolo_d_evaluated["evidence"].get("trajectory_relation", 0.0) >= 0.20
            and (
                (lane_roi is not None and yolo_d_evaluated["evidence"].get("lane_overlap", 0.0) >= 0.50)
                or (lane_roi is None and yolo_d_evaluated["evidence"].get("vehicle_region_overlap", 0.0) >= 0.50)
            )
        )
        if has_direction_and_spatial:
            stop_line = tuple(int(value) for value in stop_line_geometry["endpoints"])
            geometry_status["stop_line"] = "validated"
            yolo_d_evaluated["line_type"] = "validated_stop_line"
            yolo_d_evaluated["geometry_status"] = "validated"
            stop_line_geometry["status"] = "validated"
            stop_line_geometry["line_type"] = "validated_stop_line"
            active_stop_line_source = "yoloD"
        else:
            stop_line = None
            geometry_status["stop_line"] = "candidate"
            yolo_d_evaluated["geometry_status"] = "candidate"
            stop_line_geometry["status"] = "candidate"
            active_stop_line_source = "yoloD"
    elif eligible_hough_candidates:
        best_line = eligible_hough_candidates[0]
        active_stop_line_source = "opencv_hough"
        has_spatial_support = (
            best_line["evidence"].get("lane_overlap", 0.0) >= 0.50
            if lane_roi is not None
            else (
                best_line["evidence"].get("vehicle_region_overlap", 0.0) >= 0.50
                and best_line["evidence"].get("position_stability", 0.0) >= 0.80
                and best_line["evidence"].get("orientation_stability", 0.0) >= 0.80
            )
        )
        if (
            not ambiguous_lines
            and allowed_direction is not None
            and best_line["confidence"] >= 0.55
            and best_line["sufficient_geometry_support"]
            and best_line["support_frames"] >= max(4, round(sampled * 0.20))
            and has_spatial_support
            and best_line["evidence"].get("trajectory_relation", 0.0) >= 0.20
        ):
            stop_line = _denormalize_line(best_line["coordinates"], width, height)
            geometry_status["stop_line"] = "validated"
            best_line["line_type"] = "validated_stop_line"
            best_line["geometry_status"] = "validated"
        else:
            stop_line = None
            geometry_status["stop_line"] = "candidate"
            best_line["geometry_status"] = "candidate"
    else:
        stop_line = None
        geometry_status["stop_line"] = "unknown"

    # Associate stop-line evidence per same-direction target corridor so multi-lane videos
    # report every lane explicitly. Rejected/noisy YOLO-D must NEVER override eligible Hough candidates.
    all_stop_candidates_for_corridors: list[dict[str, Any]] = list(eligible_hough_candidates or scored_lines)
    if yolo_d_usable_for_validation and yolo_d_evaluated is not None:
        all_stop_candidates_for_corridors.insert(0, yolo_d_evaluated)
    for corridor in target_corridors:
        c_poly = corridor["polygon_norm"]
        c_dir = corridor["direction"]
        c_left, c_right = min(c_poly[::2]), max(c_poly[::2])
        c_top, c_bottom = min(c_poly[1::2]), max(c_poly[1::2])
        best_match = None
        best_ov = 0.0
        for cand in all_stop_candidates_for_corridors:
            coords = cand["coordinates"]
            if "low_detector_confidence" in (cand.get("rejection_reasons") or []):
                continue
            if "above_road_surface" in (cand.get("rejection_reasons") or []):
                continue
            if "frame_border_edge" in (cand.get("rejection_reasons") or []):
                continue
            if "pedestrian_crossing" in (cand.get("rejection_reasons") or []):
                continue
            if c_dir in {"up", "down"}:
                ov = max(0.0, min(max(coords[0], coords[2]), c_right) - max(min(coords[0], coords[2]), c_left)) / max(0.001, c_right - c_left)
                y_mid = (coords[1] + coords[3]) / 2.0
                in_span = c_top - 0.05 <= y_mid <= c_bottom + 0.05
            else:
                ov = max(0.0, min(max(coords[1], coords[3]), c_bottom) - max(min(coords[1], coords[3]), c_top)) / max(0.001, c_bottom - c_top)
                x_mid = (coords[0] + coords[2]) / 2.0
                in_span = c_left - 0.05 <= x_mid <= c_right + 0.05
            if in_span and ov >= 0.35 and ov > best_ov:
                best_ov = ov
                best_match = {
                    "source": cand.get("source"),
                    "endpoints_px": list(_denormalize_line(coords, width, height)),
                    "confidence": float(cand.get("confidence", 0.0)),
                    "support_frames": int(cand.get("support_frames", 0)),
                    "lane_overlap": round(ov, 3),
                }
        corridor["associated_stop_line"] = best_match

    # Strict invariant: never report validated without an actual validated stop_line segment,
    # and keep confidence=0.0 when stop_line status is unknown.
    if stop_line is None and geometry_status["stop_line"] == "validated":
        geometry_status["stop_line"] = "candidate" if eligible_hough_candidates else "unknown"
    if geometry_status["stop_line"] == "unknown":
        confidence["stop_line"] = 0.0

    # Resolution-independent signal-to-lane association + independent signal validation (Task 12B).
    # Each valid signal cluster is evaluated independently of lane_roi first, then linked to
    # compatible non-noise corridors without ever assigning a single signal to opposing directions.
    non_noise_corridors = [
        c for c in corridor_directions
        if c.get("corridor_role") != "noise_or_insufficient" and c.get("polygon_norm")
    ]
    for sig in valid_signals:
        sig_coords = sig["coordinates"]
        sig_ev = sig["evidence"]
        indep_ok = bool(
            sig["confidence"] >= 0.80
            and sig["support_frames"] >= max(6, round(sampled * 0.35))
            and sig_ev.get("position_stability", 0.0) >= 0.85
            and sig_ev.get("state_stability", 0.0) >= 0.75
            and sig_ev.get("size_position_plausibility", 0.0) >= 0.80
            and sig_ev.get("detector_confidence", 0.0) >= 0.42
        )
        sig_ev["independent_signal_quality_passed"] = indep_ok
        if non_noise_corridors:
            scored_links: list[tuple[float, dict[str, Any]]] = []
            for corr in non_noise_corridors:
                c_dir = corr.get("direction")
                c_poly = corr.get("polygon_norm") or []
                if c_dir not in {"up", "down", "left", "right"} or len(c_poly) < 6:
                    continue
                assoc = compute_signal_lane_association(sig_coords, c_poly, c_dir)
                if assoc >= 0.45:
                    scored_links.append((assoc, corr))
            scored_links.sort(key=lambda pair: pair[0], reverse=True)
            if scored_links:
                best_dir = scored_links[0][1].get("direction")
                opposite_best = {"up": "down", "down": "up", "left": "right", "right": "left"}.get(str(best_dir))
                # Never assign the same signal cluster to two opposing traffic directions.
                compatible = [corr for _, corr in scored_links if corr.get("direction") != opposite_best]
                # Check if an opposing corridor had nearly identical alignment -> mark ambiguous.
                has_opposing_tie = any(
                    corr.get("direction") == opposite_best and (scored_links[0][0] - sc) < 0.12
                    for sc, corr in scored_links
                )
                if has_opposing_tie:
                    sig["associated_corridor_ids"] = []
                    sig["corridor_association_status"] = "ambiguous"
                else:
                    sig["associated_corridor_ids"] = [str(corr.get("corridor_id")) for corr in compatible]
                    sig["corridor_association_status"] = "linked"
            else:
                sig["associated_corridor_ids"] = []
                sig["corridor_association_status"] = "unlinked_misaligned"
        else:
            sig["associated_corridor_ids"] = []
            sig["corridor_association_status"] = "unlinked_no_corridor"

    # Check if two valid signal clusters compete ambiguously for the exact same primary corridor.
    if len(valid_signals) > 1 and lane_candidate is not None:
        primary_cid = lane_candidate.get("corridor_id")
        competing_on_primary = [
            s for s in valid_signals
            if primary_cid in (s.get("associated_corridor_ids") or []) and s["confidence"] >= 0.65
        ]
        c0_st = set(competing_on_primary[0].get("observed_states") or ()) if len(competing_on_primary) > 0 else set()
        c1_st = set(competing_on_primary[1].get("observed_states") or ()) if len(competing_on_primary) > 1 else set()
        same_primary_repeater = bool(len(c0_st) == 1 and c0_st == c1_st)
        if (
            len(competing_on_primary) > 1
            and (competing_on_primary[0]["confidence"] - competing_on_primary[1]["confidence"]) < 0.15
            and not same_primary_repeater
        ):
            for s in competing_on_primary:
                s["corridor_association_status"] = "ambiguous"

    if valid_signals:
        best_signal = valid_signals[0]
        if lane_candidate is not None:
            lane_poly_norm = (
                _normalize_polygon(lane_roi, width, height)
                if lane_roi is not None
                else tuple(float(v) for v in lane_candidate["coordinates"])
            )
            association_direction = allowed_direction or selected_direction
            association = compute_signal_lane_association(
                best_signal["coordinates"],
                lane_poly_norm,
                association_direction,
            )
            best_signal["evidence"]["lane_association"] = round(association, 3)
            best_signal["evidence"]["independent_validation_used"] = False
            if (
                signal_roi is not None
                and not ambiguous_signal_clusters
                and association >= 0.45
                and best_signal["confidence"] >= 0.80
                and best_signal["support_frames"] >= max(4, round(sampled * 0.20))
                and best_signal["evidence"].get("position_stability", 0.0) >= 0.80
                and best_signal["evidence"].get("state_stability", 0.0) >= 0.70
                and best_signal["evidence"].get("size_position_plausibility", 0.0) >= 0.75
            ):
                geometry_status["signal_roi"] = "validated"
                best_signal["geometry_status"] = "validated"
                best_signal["status"] = "validated"
        else:
            independent_signal_ok = bool(
                signal_roi is not None
                and not ambiguous_signal_clusters
                and best_signal["evidence"].get("independent_signal_quality_passed", False)
            )
            best_signal["evidence"]["independent_validation_used"] = independent_signal_ok
            if independent_signal_ok:
                geometry_status["signal_roi"] = "validated"
                best_signal["geometry_status"] = "validated"
                best_signal["status"] = "validated"
        # Allow additional distinct valid signal clusters to carry their own independent status
        # when clearly separated (multi-signal support without overriding ambiguous primary).
        for other_sig in valid_signals[1:]:
            if (
                not ambiguous_signal_clusters
                and other_sig["evidence"].get("independent_signal_quality_passed", False)
                and other_sig.get("corridor_association_status") != "ambiguous"
            ):
                other_sig["geometry_status"] = "validated"
                other_sig["status"] = "validated"
        for corridor in target_corridors:
            cid = corridor.get("corridor_id")
            linked_sig = next((s for s in valid_signals if cid in (s.get("associated_corridor_ids") or [])), None)
            if linked_sig is not None:
                corridor["associated_signal_id"] = linked_sig["signal_cluster_id"]
                corridor["signal_status"] = linked_sig["geometry_status"]
            elif corridor.get("associated_signal_id") == best_signal.get("signal_id"):
                corridor["signal_status"] = geometry_status["signal_roi"]

    limitations = []
    if detection_roi is None:
        limitations.append("Không đủ detection ổn định để ước lượng vehicle detection ROI; dùng toàn khung hình.")
    if lane_candidates:
        limitations.append("Lane candidate là hành lang quỹ đạo, chưa xác nhận ranh giới làn thực.")
    else:
        limitations.append("Không đủ quỹ đạo phương tiện độc lập, liên tục để tạo lane candidate.")
    if selected_direction is None:
        limitations.append("Hướng chuyển động chưa đủ nhất quán hoặc có nhiều cách giải thích.")
    else:
        limitations.append("Hướng là candidate từ quỹ đạo; chưa xác nhận hướng nghiệp vụ được phép.")
    if ambiguous_lines:
        limitations.append("Nhiều đường vạch dừng có điểm hỗ trợ tương đương, còn mơ hồ; stop-line vẫn uncertain.")
    elif active_stop_line_source == "yoloD" and stop_line_geometry:
        limitations.append("YOLO-D segmentation mask vượt cổng tin cậy và kiểm định làn/hướng; chỉ geometry ổn định mới được active.")
    elif stop_line_detection_enabled and hough_fallback_used and (eligible_hough_candidates or scored_lines):
        limitations.append("YOLO-D không đạt ngưỡng tin cậy/hình học; đã fallback sang OpenCV Hough và chỉ candidate vượt mọi cổng mới được validated.")
    elif eligible_hough_candidates or scored_lines:
        limitations.append("Hough tạo stop-line candidate; chỉ candidate vượt các cổng độ tin cậy mới được đánh dấu validated.")
    else:
        limitations.append("Không có stop-line candidate đủ hỗ trợ hình học trên mặt đường.")
    if signal_roi is None:
        limitations.append("Không có signal ROI đủ bằng chứng thời gian và liên hệ không gian với vùng xe.")
    elif confidence["signal_roi"] < 0.70:
        limitations.append("Signal ROI còn là candidate yếu; cần review liên hệ với vùng xe.")
    limitations.append("Confidence là điểm heuristic có breakdown, chưa được hiệu chuẩn trên tập dữ liệu gán nhãn.")
    if approaches:
        limitations.append("Đã tách các approach theo quỹ đạo và corridor; permitted_direction vẫn UNKNOWN và không tự tạo hồ sơ vi phạm.")
    else:
        limitations.append("Chưa đủ quỹ đạo độc lập để tách approach; geometry upload vẫn cần xác nhận.")

    # Never expose low-confidence or geometrically rejected YOLO-D proposals in stop_line_candidates.
    if yolo_d_usable_for_validation and stop_line_geometry is not None:
        candidate_lines: tuple[tuple[int, int, int, int], ...] = (
            tuple(int(value) for value in stop_line_geometry["endpoints"]),
        )
    else:
        candidate_source = eligible_hough_candidates or [
            item for item in scored_lines
            if item["line_type"] == "stop_line_candidate"
        ]
        candidate_lines = tuple(
            _denormalize_line(item["coordinates"], width, height)
            for item in candidate_source[:5]
        )

    stop_line_candidates_diagnostic: list[dict[str, Any]] = []
    if yolo_d_usable_for_validation and yolo_d_evaluated is not None:
        stop_line_candidates_diagnostic.append(yolo_d_evaluated)
        stop_line_candidates_diagnostic.extend(scored_lines)
    else:
        stop_line_candidates_diagnostic.extend(scored_lines)
        if yolo_d_evaluated is not None:
            stop_line_candidates_diagnostic.append(yolo_d_evaluated)

    # Task 14A: Compute explicit Zone 2 (stop_line_search_region), Zone 3 (post_line_violation_region),
    # and Zone 4 (warning_region) per corridor, and attach full stop-line classification & search metadata.
    from source.spatial_intelligence import (
        compute_post_line_violation_region,
        compute_stop_line_search_region,
        compute_warning_region,
    )
    from source.vehicle_zones import point_in_roi as _point_in_roi

    for corr in corridor_directions:
        c_poly = corr.get("polygon_px") or corr.get("spatial_region") or []
        c_dir = corr.get("direction")
        if len(c_poly) >= 6:
            z2 = compute_stop_line_search_region(c_poly, c_dir, width, height)
            corr["stop_line_search_region"] = list(z2) if z2 is not None else None
        else:
            corr["stop_line_search_region"] = None
        corr["post_line_violation_region"] = None
        corr["warning_region"] = None

    sorted_evidence_frames = list(sorted(evidence_frames))
    for sl_index, sl_item in enumerate(stop_line_candidates_diagnostic, 1):
        sl_item["stop_line_id"] = f"stopline_{sl_index:02d}"
        ep_px = list(_denormalize_line(sl_item["coordinates"], width, height))
        sl_item["endpoints_px"] = ep_px
        sl_item["start_point"] = [ep_px[0], ep_px[1]]
        sl_item["end_point"] = [ep_px[2], ep_px[3]]
        sl_item["status"] = str(sl_item.get("geometry_status") or "candidate")
        sl_item["temporal_support"] = round(float(sl_item.get("support_frames", 0)) / max(1, sampled), 4)
        sl_item["evidence_frames"] = sorted_evidence_frames[:12]

        # Explicit 5-class surface line classification (Section IV)
        rejs = set(sl_item.get("rejection_reasons") or [])
        lcls = str(sl_item.get("line_classification") or "")
        ltype = str(sl_item.get("line_type") or "")
        if ltype == "pedestrian_crossing" or lcls == "crosswalk" or "pedestrian_crossing" in rejs:
            surface_cls = "pedestrian_crossing"
        elif "parallel_or_oblique_to_direction" in rejs:
            surface_cls = "lane_marking"
        elif "frame_border_edge" in rejs or "above_road_surface" in rejs:
            surface_cls = "road_edge"
        elif sl_item["status"] == "rejected" or "low_detector_confidence" in rejs or "line_too_short" in rejs:
            surface_cls = "shadow_or_texture_noise"
        else:
            surface_cls = "stop_line"
        sl_item["surface_line_class"] = surface_cls

        # Corridor-bounded Zone 2 search-region association
        mid_pt = ((ep_px[0] + ep_px[2]) / 2.0, (ep_px[1] + ep_px[3]) / 2.0)
        matched_cid: str | None = None
        in_search_reg = False
        for corr in corridor_directions:
            if corr.get("corridor_role") == "noise_or_insufficient":
                continue
            z2_poly = corr.get("stop_line_search_region")
            if z2_poly and len(z2_poly) >= 6 and _point_in_roi(z2_poly, mid_pt[0], mid_pt[1]):
                matched_cid = str(corr.get("corridor_id"))
                in_search_reg = True
                break
        if matched_cid is None and corridor_directions:
            for corr in corridor_directions:
                if corr.get("corridor_role") == "noise_or_insufficient":
                    continue
                c_poly = corr.get("polygon_px") or []
                if len(c_poly) >= 6 and _point_in_roi(c_poly, mid_pt[0], mid_pt[1]):
                    matched_cid = str(corr.get("corridor_id"))
                    break
        sl_item["corridor_id"] = matched_cid
        sl_item["in_stop_line_search_region"] = in_search_reg

    # Final Hotfix: Sparse red-light approach auto-validation.
    # On short red-light clips, legal traffic stops so <3 vehicles move through the red light.
    # Promote automatically ONLY when ALL 4 independent physical evidences align:
    #   1. Validated road_roi & validated stable RED-dominant signal_roi (conf >= 0.85, red >= 50% of known states).
    #   2. At least 1 long, straight foreground 'up' track (n >= 8, straightness >= 0.75, dy <= -0.08).
    #   3. A high-stability YOLO-D stop-line mask (priority 1) OR solid painted horizontal Hough stop-line
    #      on the lower road (not overlapping any crosswalk) crossed/approached by that foreground 'up' track.
    #   4. Target approach lane polygon excludes any opposing 'down' traffic lane.
    _primary_sig_classes = (valid_signals[0].get("observed_classes") or {}) if valid_signals else {}
    _sig_known_total = sum(int(_primary_sig_classes.get(k, 0)) for k in ("red", "yellow", "green"))
    _sig_red_ratio = (int(_primary_sig_classes.get("red", 0)) / float(_sig_known_total)) if _sig_known_total > 0 else 0.0
    if (
        (stop_line is None or lane_roi is None)
        and median_gray is not None
        and geometry_status.get("vehicle_detection_roi") == "validated"
        and geometry_status.get("signal_roi") == "validated"
        and not ambiguous_signal_clusters
        and float(confidence.get("signal_roi", 0.0)) >= 0.85
        and valid_signals
        and "red" in (valid_signals[0].get("observed_states") or [])
        and _sig_red_ratio >= 0.50
        and int(valid_signals[0].get("support_frames", 0)) >= max(6, round(sampled * 0.50))
    ):
        strong_up_tracks: list[tuple[dict[str, Any], list[tuple[float, float]]]] = []
        down_x_max: float | None = None
        for tr in tracks:
            d_res = _trajectory_direction(tr)
            disp = _track_robust_displacement(tr)
            pts_tr = _track_footpoints(tr)
            if not d_res or not disp or len(pts_tr) < 8:
                continue
            if (
                (d_res[0] == "up" or abs(disp[0]) <= 1.6 * abs(disp[1]))
                and disp[3] >= 0.75
                and disp[1] <= -0.08
                and pts_tr[0][1] >= 0.52
            ):
                strong_up_tracks.append((tr, pts_tr))
            elif d_res[0] == "down" and disp[3] >= 0.70 and disp[1] >= 0.08:
                xs_d = [p[0] for p in pts_tr]
                cand_x = float(np.percentile(xs_d, 80))
                down_x_max = cand_x if down_x_max is None else max(down_x_max, cand_x)

        if strong_up_tracks:
            chosen_bar: dict[str, Any] | None = None
            chosen_source_tag = "background_paint_sparse_approach"
            chosen_in_src_px = False
            # Priority 1: Use high-stability YOLO-D stop-line segmentation mask when it agrees with
            # foreground 'up' trajectory crossing and is cleanly separated from crosswalks.
            if (
                stop_line_geometry is not None
                and stop_line_geometry.get("source") == "yoloD"
                and isinstance(stop_line_geometry.get("endpoints"), (list, tuple))
                and len(stop_line_geometry["endpoints"]) == 4
            ):
                yd_ep = [int(v) for v in stop_line_geometry["endpoints"]]
                yd_x1, yd_y1, yd_x2, yd_y2 = (
                    yd_ep[0] / float(width), yd_ep[1] / float(height),
                    yd_ep[2] / float(width), yd_ep[3] / float(height),
                )
                if yd_x1 > yd_x2:
                    yd_x1, yd_x2 = yd_x2, yd_x1
                yd_ymid = 0.5 * (yd_y1 + yd_y2)
                yd_ev = stop_line_geometry.get("evidence") or {}
                yd_cw_overlap = any(
                    float(cw["coordinates"][1]) - 0.03 <= yd_ymid <= float(cw["coordinates"][3]) + 0.03
                    for cw in (crossing_clusters or [])
                    if cw.get("coordinates") and len(cw["coordinates"]) == 4
                )
                yd_crossed_by_up = any(
                    pts_tr[-1][1] <= yd_ymid + 0.03
                    and pts_tr[0][1] >= yd_ymid + 0.03
                    and (yd_x1 - 0.16 <= float(np.mean([p[0] for p in pts_tr])) <= yd_x2 + 0.16)
                    for _, pts_tr in strong_up_tracks
                )
                if (
                    0.45 <= yd_ymid <= 0.92
                    and not yd_cw_overlap
                    and yd_crossed_by_up
                    and int(stop_line_geometry.get("support_frames", 0)) >= 5
                    and float(stop_line_geometry.get("confidence", 0.0)) >= 0.20
                    and float(stop_line_geometry.get("solidity", 0.0)) >= 0.85
                    and float(stop_line_geometry.get("temporal_consistency", 0.0)) >= 0.80
                    and abs(float(stop_line_geometry.get("orientation_deg", 0.0))) <= 12.0
                    and float(yd_ev.get("crosswalk_likelihood", 0.0)) <= 0.15
                ):
                    chosen_bar = {"endpoints": yd_ep}
                    chosen_source_tag = "yoloD_sparse_approach"
                    chosen_in_src_px = True

            mg_h, mg_w = median_gray.shape[:2]
            if chosen_bar is None:
                lower_road_roi: list[int] | None = None
                if vehicle_region is not None and len(vehicle_region) == 4:
                    vrx1, vry1, vrx2, vry2 = (float(v) for v in vehicle_region)
                    lower_road_roi = [
                        int(round(vrx1 * mg_w)), int(round(max(0.60, vry1) * mg_h)),
                        int(round(vrx2 * mg_w)), int(round(max(0.60, vry1) * mg_h)),
                        int(round(vrx2 * mg_w)), int(round(vry2 * mg_h)),
                        int(round(vrx1 * mg_w)), int(round(vry2 * mg_h)),
                    ]
                lower_bars = estimate_stop_line_candidates(
                    median_gray,
                    min_y_ratio=0.60,
                    max_candidates=6,
                    road_roi=lower_road_roi,
                )
                # Prefer high-contrast, foreground-most painted solid bars (real stop-line over distant seams)
                lower_bars.sort(
                    key=lambda b: float(b.get("contrast", 0.0)) * (0.5 + 0.5 * ((b["endpoints"][1] + b["endpoints"][3]) / (2.0 * max(1, mg_h)))),
                    reverse=True,
                )
                for bar in lower_bars:
                    ep = bar.get("endpoints")
                    if not ep or len(ep) != 4:
                        continue
                    bx1, by1, bx2, by2 = (ep[0] / mg_w, ep[1] / mg_h, ep[2] / mg_w, ep[3] / mg_h)
                    if bx1 > bx2:
                        bx1, bx2 = bx2, bx1
                    by_mid = 0.5 * (by1 + by2)
                    if not (0.60 <= by_mid <= 0.96):
                        continue
                    # Must not overlap any detected crosswalk
                    overlaps_cw = any(
                        float(cw["coordinates"][1]) - 0.03 <= by_mid <= float(cw["coordinates"][3]) + 0.03
                        for cw in (crossing_clusters or [])
                        if cw.get("coordinates") and len(cw["coordinates"]) == 4
                    )
                    if overlaps_cw:
                        continue
                    # Must be crossed/passed upward by a strong foreground 'up' track laterally aligned with the bar
                    crossed_by_up = any(
                        pts_tr[0][1] >= 0.60
                        and pts_tr[-1][1] <= by_mid + 0.04
                        and (pts_tr[0][1] >= by_mid - 0.18)
                        and (bx1 - 0.16 <= float(np.mean([p[0] for p in pts_tr])) <= bx2 + 0.16)
                        for _, pts_tr in strong_up_tracks
                    )
                    if crossed_by_up:
                        chosen_bar = bar
                        break

            if chosen_bar is not None:
                ep = chosen_bar["endpoints"]
                if chosen_in_src_px:
                    sx1_px, sy1_px, sx2_px, sy2_px = (int(ep[0]), int(ep[1]), int(ep[2]), int(ep[3]))
                else:
                    sx1_px = int(round(ep[0] * width / max(1, mg_w)))
                    sy1_px = int(round(ep[1] * height / max(1, mg_h)))
                    sx2_px = int(round(ep[2] * width / max(1, mg_w)))
                    sy2_px = int(round(ep[3] * height / max(1, mg_h)))
                if sx1_px > sx2_px:
                    sx1_px, sy1_px, sx2_px, sy2_px = sx2_px, sy2_px, sx1_px, sy1_px
                # Expand stop-line laterally to cover the foreground 'up' track width & target approach
                if chosen_in_src_px:
                    pad_lat = int(round(0.04 * width))
                    left_bound = max(int(round(0.08 * width)), sx1_px - pad_lat)
                    right_bound = min(int(round(0.88 * width)), sx2_px + pad_lat)
                else:
                    up_xs = [p[0] * width for _, pts_tr in strong_up_tracks for p in pts_tr]
                    left_bound = int(round(max(0.08 * width, min(sx1_px, min(up_xs) - 0.06 * width))))
                    if down_x_max is not None:
                        # Keep target approach to the right of opposing downward traffic when clearly separated
                        sep_x = int(round((down_x_max + 0.02) * width))
                        if sep_x < int(round(max(up_xs))):
                            left_bound = max(left_bound, min(sep_x, int(round(min(up_xs) - 0.02 * width))))
                    right_bound = int(round(min(0.88 * width, max(sx2_px, max(up_xs) + 0.22 * width))))
                if right_bound - left_bound < int(0.18 * width):
                    right_bound = min(int(0.88 * width), left_bound + int(0.35 * width))
                sy_avg = int(round(0.5 * (sy1_px + sy2_px)))
                stop_line = (left_bound, sy_avg, right_bound, sy_avg)
                top_y = int(round(max(0.28, min(road_y_min, 0.34)) * height))
                top_inset = int(round(0.04 * width))
                lane_roi = (
                    min(right_bound - 20, left_bound + top_inset), top_y,
                    max(left_bound + 20, right_bound - top_inset), top_y,
                    min(width, right_bound + int(round(0.08 * width))), height,
                    max(0, left_bound - int(round(0.08 * width))), height,
                )
                selected_direction = "up"
                allowed_direction = "up"
                mid_x = (left_bound + right_bound) // 2
                direction_vector = (mid_x, min(height - 4, sy_avg + int(0.06 * height)), mid_x, max(4, sy_avg - int(0.28 * height)))
                direction_vector_norm = (0.0, -1.0)
                direction_vector_consistency = 0.90
                geometry_status["lane_roi"] = "validated"
                geometry_status["allowed_direction"] = "validated"
                geometry_status["stop_line"] = "validated"
                confidence["lane_roi"] = max(float(confidence.get("lane_roi", 0.0)), 0.88)
                confidence["allowed_direction"] = max(float(confidence.get("allowed_direction", 0.0)), 0.88)
                confidence["stop_line"] = max(float(confidence.get("stop_line", 0.0)), 0.88)
                active_stop_line_source = chosen_source_tag
                if chosen_in_src_px and stop_line_geometry is not None:
                    stop_line_geometry = {
                        **stop_line_geometry,
                        "status": "validated",
                        "geometry_valid": True,
                        "rejection_reasons": [],
                    }
                    hough_fallback_used = False
                candidate_lines = (stop_line,)
                # Register primary corridor in corridor_directions so Zone 3/4 & CrossingGate bind automatically
                poly_norm = [
                    round(lane_roi[i] / float(width if i % 2 == 0 else height), 4)
                    for i in range(len(lane_roi))
                ]
                corridor_directions.insert(0, {
                    "corridor_id": "corridor_up_01",
                    "direction": "up",
                    "corridor_role": "primary",
                    "is_primary_corridor": True,
                    "direction_status": "validated",
                    "eligible_lane_candidate": True,
                    "track_count": len(strong_up_tracks),
                    "confidence": 0.88,
                    "direction_confidence": 0.88,
                    "polygon_px": list(lane_roi),
                    "polygon_norm": poly_norm,
                    "spatial_region": list(lane_roi),
                    "associated_signal_id": valid_signals[0].get("signal_cluster_id") or valid_signals[0].get("signal_id"),
                    "signal_status": "validated",
                    "associated_stop_line": {
                        "endpoints_px": list(stop_line),
                        "confidence": 0.88,
                        "support_frames": sampled,
                        "lane_overlap": 1.0,
                    },
                })
                valid_signals[0]["associated_corridor_ids"] = ["corridor_up_01"]
                valid_signals[0]["corridor_association_status"] = "linked"

    # Populate Zone 3 (post_line_violation_region) and Zone 4 (warning_region) on each corridor
    # whenever that corridor has a non-rejected stop-line candidate or validated stop-line.
    for corr in corridor_directions:
        c_poly = corr.get("polygon_px") or []
        c_dir = corr.get("direction")
        cid = corr.get("corridor_id")
        if len(c_poly) < 6 or c_dir not in {"up", "down", "left", "right"}:
            continue
        chosen_ep: list[int] | None = None
        if corr.get("is_primary_corridor") and stop_line is not None:
            chosen_ep = list(stop_line)
        else:
            for sl_item in stop_line_candidates_diagnostic:
                if (
                    sl_item.get("corridor_id") == cid
                    and sl_item.get("surface_line_class") == "stop_line"
                    and sl_item.get("status") != "rejected"
                ):
                    chosen_ep = sl_item.get("endpoints_px")
                    break
        if chosen_ep and len(chosen_ep) == 4:
            z3 = compute_post_line_violation_region(chosen_ep, c_poly, c_dir, width, height)
            z4 = compute_warning_region(z3, c_poly, c_dir, width, height) if z3 is not None else None
            corr["post_line_violation_region"] = list(z3) if z3 is not None else None
            corr["warning_region"] = list(z4) if z4 is not None else None

    stop_line_breakdown: dict[str, Any] = {
        "active_source": active_stop_line_source,
        "hough_fallback_used": hough_fallback_used,
        "yolo_d_enabled": stop_line_detection_enabled,
        "yolo_d_confidence": float((stop_line_geometry or {}).get("confidence", 0.0)) if stop_line_geometry else 0.0,
        "yolo_d_status": str((stop_line_geometry or {}).get("status", "not_detected")) if stop_line_detection_enabled else "disabled",
        "yolo_d_rejection_reasons": list((yolo_d_evaluated or {}).get("rejection_reasons") or []),
    }
    if active_stop_line_source == "yoloD" and yolo_d_evaluated is not None:
        stop_line_breakdown.update(yolo_d_evaluated["evidence"])
    elif eligible_hough_candidates:
        stop_line_breakdown.update(eligible_hough_candidates[0]["evidence"])
    elif scored_lines:
        stop_line_breakdown.update(scored_lines[0]["evidence"])

    direction_breakdown = dict(direction_candidates[0]["evidence"]) if direction_candidates else {}
    if direction_vector is not None:
        direction_breakdown["direction_vector_px"] = list(direction_vector)
        direction_breakdown["direction_vector_unit"] = list(direction_vector_norm) if direction_vector_norm else None
        direction_breakdown["direction_vector_consistency"] = round(direction_vector_consistency, 3)

    signal_breakdown = dict(valid_signals[0]["evidence"]) if valid_signals else (dict(scored_signals[0]["evidence"]) if scored_signals else {})
    if valid_signals and valid_signals[0].get("observed_classes"):
        signal_breakdown["observed_classes"] = dict(valid_signals[0]["observed_classes"])
    elif scored_signals and scored_signals[0].get("observed_classes"):
        signal_breakdown["observed_classes"] = dict(scored_signals[0]["observed_classes"])
    signal_breakdown["valid_cluster_count"] = len(valid_signals)
    signal_breakdown["rejected_cluster_count"] = len(scored_signals) - len(valid_signals)

    confidence_breakdown = {
        "vehicle_detection_roi": {
            "temporal_support": round(vehicle_support, 3),
            "detection_density": round(detection_density, 3),
            "roi_coverage_plausibility": round(roi_coverage, 3),
            "road_y_min_ratio": round(road_y_min, 4),
            "road_surface_fallback_used": detection_roi_fallback_used,
        },
        "signal_roi": signal_breakdown,
        "lane_roi": lane_candidates[0]["evidence"] if lane_candidates else {},
        "allowed_direction": direction_breakdown,
        "stop_line": stop_line_breakdown,
    }
    geometry_candidates = {
        "lane_roi": tuple(lane_candidates),
        "allowed_direction": tuple(direction_candidates),
        "stop_line": tuple(stop_line_candidates_diagnostic),
        "signal_roi": tuple(scored_signals),
    }
    geometry_methods = {
        "vehicle_detection_roi": "YOLO-A temporal detection envelope; not a road polygon",
        "signal_roi": "YOLO-B per-frame deduplicated temporal spatial clustering with independent validation & corridor association",
        "lane_roi": "YOLO-A trajectories plus OpenCV line support",
        "allowed_direction": "YOLO-A multi-frame bottom-center trajectories",
        "stop_line": (
            "YOLO-D segmentation mask validated against road/lane/direction geometry"
            if active_stop_line_source == "yoloD"
            else (
                "OpenCV Canny/Hough fallback (after YOLO-D unavailable or rejected) with double-edge merge and multi-feature crosswalk rejection"
                if stop_line_detection_enabled
                else "OpenCV Canny/Hough with double-edge merge and multi-feature crosswalk rejection"
            )
        ),
        "approaches": "trajectory clustering by observed direction and spatial corridor; no permitted-direction inference",
        "pedestrian_crossing": "multi-feature transverse-marking cluster, periodic zebra texture, and solid paint distinction",
    }
    consensus_active_bbox: tuple[int, int, int, int] = (0, 0, width, height)
    if active_bboxes:
        ax1_med = int(round(_median([float(b[0]) for b in active_bboxes])))
        ax2_med = int(round(_median([float(b[2]) for b in active_bboxes])))
        if ax2_med - ax1_med >= max(32, int(width * 0.40)):
            consensus_active_bbox = (ax1_med, 0, ax2_med, height)
    road_topology = classify_road_topology(tracks, corridor_directions)
    return MediaAnalysisContext(
        source_path=video_path.name, width=width, height=height, fps=round(fps, 3), frame_count=frame_count,
        vehicle_detection_roi=detection_roi, lane_roi=lane_roi, signal_roi=signal_roi,
        stop_line=stop_line, stop_line_geometry=stop_line_geometry,
        stop_line_mask_count=stop_line_mask_count,
        allowed_direction=allowed_direction,
        status="ready_for_detection_only" if detection_roi or signal_roi else "incomplete",
        limitations=tuple(limitations), sampled_frames=sampled,
        vehicle_samples=len(vehicle_boxes), signal_samples=len(signal_observations),
        geometry_confidence=confidence, geometry_status=geometry_status,
        stop_line_candidates=candidate_lines,
        signal_candidates=tuple(signal_candidates),
        direction_vector=direction_vector,
        geometry_candidates=geometry_candidates, confidence_breakdown=confidence_breakdown,
        evidence_frames=tuple(sorted(evidence_frames)), geometry_methods=geometry_methods,
        vehicle_trajectories=tuple(vehicle_trajectories), approaches=tuple(approaches),
        pedestrian_crossing_clusters=tuple(crossing_clusters),
        target_corridors=tuple(target_corridors),
        corridor_directions=tuple(corridor_directions),
        signal_clusters=tuple(scored_signals),
        road_y_min_ratio=round(road_y_min, 4),
        road_topology=road_topology,
        active_content_bbox=consensus_active_bbox,
    )


def _draw_geometry_line(frame: Any, line: tuple[int, int, int, int], color: tuple[int, int, int], thickness: int = 2) -> None:
    cv2.line(frame, (int(line[0]), int(line[1])), (int(line[2]), int(line[3])), color, thickness, cv2.LINE_AA)


def draw_geometry_overlay(
    frame: Any,
    context: MediaAnalysisContext,
    frame_index: int = 0,
    *,
    show_candidates: bool = True,
) -> Any:
    """Draw upload geometry without changing the inference context or DB."""
    annotated = frame.copy()
    if context.vehicle_detection_roi:
        x1, y1, x2, y2 = context.vehicle_detection_roi
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 215, 255), 2)
        cv2.putText(annotated, "vehicle detection envelope", (x1 + 4, max(18, y1 + 18)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.48, (0, 215, 255), 1, cv2.LINE_AA)
    if context.signal_clusters:
        for sig in context.signal_clusters:
            roi_px = sig.get("roi_px")
            if not roi_px or len(roi_px) != 4:
                continue
            sx1, sy1, sx2, sy2 = (int(v) for v in roi_px)
            s_status = str(sig.get("geometry_status") or sig.get("status") or "unknown")
            sid = str(sig.get("signal_cluster_id") or sig.get("signal_id") or "signal")
            s_conf = float(sig.get("confidence") or 0.0)
            s_states = ",".join(sig.get("observed_states") or []) or "none"
            if s_status in {"validated", "confirmed"}:
                scolor, thick = (0, 220, 0), 2
            elif s_status in {"estimated", "candidate"}:
                if not show_candidates:
                    continue
                scolor, thick = (0, 165, 255), 2
            else:
                if not show_candidates:
                    continue
                scolor, thick = (110, 110, 180), 1
            cv2.rectangle(annotated, (sx1, sy1), (sx2, sy2), scolor, thick)
            label_y = max(42, sy1 - 4) if sy1 > 46 else min(annotated.shape[0] - 8, sy2 + 14)
            label_x = max(6, min(annotated.shape[1] - 180, sx1))
            cv2.putText(
                annotated,
                f"{sid} [{s_status}] {s_states} {s_conf:.2f}",
                (label_x, label_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.42,
                scolor,
                1,
                cv2.LINE_AA,
            )
    else:
        if context.signal_roi:
            x1, y1, x2, y2 = context.signal_roi
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 220, 0), 2)
            cv2.putText(annotated, "signal ROI", (x1 + 4, max(18, y1 + 18)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.48, (0, 220, 0), 1, cv2.LINE_AA)
        if show_candidates:
            for candidate in context.signal_candidates:
                x1, y1, x2, y2 = candidate
                cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 165, 255), 1)
    visible_trajectories = sorted(
        (item for item in context.vehicle_trajectories if len(item.get("observations") or []) >= 3),
        key=lambda item: len(item.get("observations") or []),
        reverse=True,
    )[:20]
    for trajectory in visible_trajectories:
        observations = trajectory.get("observations") or []
        if len(observations) < 2:
            continue
        first = observations[0]["bbox"]
        last = observations[-1]["bbox"]
        start = (int((first[0] + first[2]) * annotated.shape[1] / 2), int(first[3] * annotated.shape[0]))
        end = (int((last[0] + last[2]) * annotated.shape[1] / 2), int(last[3] * annotated.shape[0]))
        cv2.arrowedLine(annotated, start, end, (255, 120, 0), 1, cv2.LINE_AA, tipLength=0.18)
        label = trajectory.get("direction") or "unknown"
        cv2.putText(annotated, label, (end[0] + 3, max(18, end[1] - 3)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 120, 0), 1, cv2.LINE_AA)
    # Draw multi-corridor polygons & direction vectors with distinct colors/labels per corridor.
    corridor_colors = {
        "up": (255, 255, 0),      # cyan-yellow
        "down": (0, 180, 255),    # amber-orange
        "left": (80, 255, 80),    # lime green
        "right": (255, 80, 255),  # magenta
    }
    for corridor in context.corridor_directions:
        poly_px = corridor.get("polygon_px") or corridor.get("spatial_region") or []
        c_dir = str(corridor.get("direction") or "unknown")
        c_status = str(corridor.get("status") or "unknown")
        c_role = str(corridor.get("corridor_role") or "")
        c_tracks = int(corridor.get("track_count") or 0)
        if c_tracks < 2 and c_status in {"pending", "unknown"}:
            continue
        color = (160, 160, 160) if c_status in {"pending", "unknown"} else corridor_colors.get(c_dir, (255, 255, 0))
        thickness = 3 if corridor.get("is_primary_corridor") else (2 if c_status in {"validated", "candidate"} else 1)
        if len(poly_px) >= 6:
            pts = [(int(x), int(y)) for x, y in zip(poly_px[::2], poly_px[1::2])]
            cv2.polylines(annotated, [np.array(pts, dtype="int32")], True, color, thickness, cv2.LINE_AA)
            label_x = min(pt[0] for pt in pts) + 4
            label_y = max(38, min(pt[1] for pt in pts) + 16)
            cid = str(corridor.get("corridor_id") or c_dir)
            agree = float(corridor.get("corridor_agreement") or 0.0)
            cv2.putText(
                annotated,
                f"{cid} [{c_role}:{c_status}] n={c_tracks} ag={agree:.2f}",
                (label_x, label_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.42,
                color,
                1,
                cv2.LINE_AA,
            )
        c_vec = corridor.get("direction_vector")
        if c_vec and len(c_vec) == 4:
            cv2.arrowedLine(
                annotated,
                (int(c_vec[0]), int(c_vec[1])),
                (int(c_vec[2]), int(c_vec[3])),
                color,
                2,
                cv2.LINE_AA,
                tipLength=0.25,
            )
        # Task 14A: Render Zone 2 (stop_line_search_region), Zone 3 (post_line_violation_region),
        # and Zone 4 (warning_region) when available on this corridor.
        z2_poly = corridor.get("stop_line_search_region") or []
        if len(z2_poly) >= 6:
            z2_pts = np.array([(int(x), int(y)) for x, y in zip(z2_poly[::2], z2_poly[1::2])], dtype="int32")
            cv2.polylines(annotated, [z2_pts], True, (255, 190, 90), 1, cv2.LINE_AA)
        z4_poly = corridor.get("warning_region") or []
        if len(z4_poly) >= 6:
            z4_pts = np.array([(int(x), int(y)) for x, y in zip(z4_poly[::2], z4_poly[1::2])], dtype="int32")
            cv2.polylines(annotated, [z4_pts], True, (0, 165, 255), 1, cv2.LINE_AA)
        z3_poly = corridor.get("post_line_violation_region") or []
        if len(z3_poly) >= 6:
            z3_pts = np.array([(int(x), int(y)) for x, y in zip(z3_poly[::2], z3_poly[1::2])], dtype="int32")
            cv2.polylines(annotated, [z3_pts], True, (0, 0, 255), 2, cv2.LINE_AA)
    if context.lane_roi and len(context.lane_roi) >= 6:
        points = [(int(x), int(y)) for x, y in zip(context.lane_roi[::2], context.lane_roi[1::2])]
        cv2.polylines(annotated, [np.array(points, dtype="int32")], True, (255, 255, 0), 2, cv2.LINE_AA)
    if context.direction_vector and len(context.direction_vector) == 4:
        vx1, vy1, vx2, vy2 = context.direction_vector
        cv2.arrowedLine(annotated, (int(vx1), int(vy1)), (int(vx2), int(vy2)), (0, 255, 255), 3, cv2.LINE_AA, tipLength=0.28)
    for cluster in context.pedestrian_crossing_clusters:
        polygon = cluster.get("polygon") or []
        if len(polygon) == 4:
            x1, y1, x2, y2 = (int(polygon[0] * annotated.shape[1]), int(polygon[1] * annotated.shape[0]),
                              int(polygon[2] * annotated.shape[1]), int(polygon[3] * annotated.shape[0]))
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (180, 80, 255), 2)
            cv2.putText(annotated, f"{cluster.get('crossing_cluster_id', 'crossing')} [crosswalk_rejected]",
                        (x1 + 3, max(18, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (180, 80, 255), 1, cv2.LINE_AA)
    statuses = context.geometry_status or {}
    if context.stop_line and statuses.get("stop_line") in {"validated", "confirmed"}:
        _draw_geometry_line(annotated, context.stop_line, (0, 0, 255), 3)
        cv2.putText(
            annotated,
            "VALIDATED STOP LINE",
            (int(context.stop_line[0]), max(18, int(min(context.stop_line[1], context.stop_line[3]) - 6))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.46,
            (0, 0, 255),
            1,
            cv2.LINE_AA,
        )
    if show_candidates:
        sl_diag = (context.geometry_candidates or {}).get("stop_line") or ()
        if sl_diag:
            for item in sl_diag[:6]:
                ep = item.get("endpoints_px")
                if not ep or len(ep) != 4:
                    continue
                sl_st = str(item.get("geometry_status") or "candidate")
                sl_id = str(item.get("stop_line_id") or "stopline")
                sl_src = str(item.get("detection_method") or item.get("source") or "")
                if sl_st == "validated":
                    continue
                if sl_st == "rejected" or item.get("line_type") != "stop_line_candidate":
                    color, thick = (110, 110, 180), 1
                    tag = f"{sl_id} [rejected:{item.get('line_classification', 'noise')}]"
                else:
                    color, thick = (255, 0, 255), 2
                    tag = f"{sl_id} [candidate:{sl_src}] cw={float(item.get('crosswalk_likelihood', 0.0)):.2f}"
                _draw_geometry_line(annotated, tuple(int(v) for v in ep), color, thick)
                cv2.putText(
                    annotated,
                    tag,
                    (max(6, int(min(ep[0], ep[2]))), max(40, int(min(ep[1], ep[3]) - 5))),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.38,
                    color,
                    1,
                    cv2.LINE_AA,
                )
        else:
            for candidate in context.stop_line_candidates:
                _draw_geometry_line(annotated, candidate, (255, 0, 255), 1)
    approach_y = 50
    for approach in context.approaches[:8]:
        association = approach.get("signal_association") or {}
        text = (f"{approach.get('approach_id', '?')} "
                f"tracks={len(approach.get('track_ids') or [])} "
                f"dir={approach.get('observed_movement_direction', 'unknown')} "
                f"signal={association.get('status', 'unknown')} "
                f"stop={'candidate' if approach.get('stop_line') else 'unknown'}")
        cv2.putText(annotated, text, (10, approach_y), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                    (220, 220, 220), 1, cv2.LINE_AA)
        approach_y += 16
    summary = (
        f"frame={frame_index} decision={context.decision_state} ready={context.is_violation_ready} "
        f"signal={statuses.get('signal_roi', 'unknown')} "
        f"lane={statuses.get('lane_roi', 'unknown')} "
        f"dir={statuses.get('allowed_direction', 'unknown')} "
        f"stop={statuses.get('stop_line', 'unknown')}"
    )
    cv2.rectangle(annotated, (6, 6), (min(annotated.shape[1] - 6, 920), 32), (0, 0, 0), -1)
    cv2.putText(annotated, summary, (12, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    return annotated


def write_geometry_artifacts(
    video_path: Path,
    context: MediaAnalysisContext,
    output_dir: Path,
    *,
    evidence_limit: int = 8,
) -> dict[str, Any]:
    """Persist per-upload geometry JSON, overlay video, and evidence frames."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{video_path.stem}_geometry.json"
    decision = context.decision_gate
    payload = context.as_dict()
    payload.update({
        "source_video": str(video_path),
        "artifact_kind": "upload_geometry",
        "component_summary": {
            key: {
                "status": str((context.geometry_status or {}).get(key, "unknown")),
                "confidence": round(float((context.geometry_confidence or {}).get(key, 0.0)), 4),
            }
            for key in ("vehicle_detection_roi", "signal_roi", "lane_roi", "allowed_direction", "stop_line")
        },
        "decision_summary": {
            "decision_state": decision.decision_state,
            "is_violation_ready": decision.is_violation_ready,
            "blocking_reasons": list(decision.blocking_reasons),
        },
    })
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {"json": str(json_path), "overlay_video": None, "evidence_frames": [], "status": "source_not_readable"}
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or context.width)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or context.height)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or context.frame_count or 0)
    overlay_path = output_dir / f"{video_path.stem}_geometry_overlay.mp4"
    writer = cv2.VideoWriter(str(overlay_path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    evidence_set = set(int(idx) for idx in (context.evidence_frames or ()))
    # Always guarantee representative start/mid/end evidence frames even when some component is unknown.
    if total_frames > 0:
        fallback_indices = {0, max(0, total_frames // 2), max(0, total_frames - 1)}
    else:
        fallback_indices = {0}
    if len(evidence_set) < 3:
        evidence_set.update(fallback_indices)
    evidence_paths: list[str] = []
    frame_index = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            annotated = draw_geometry_overlay(frame, context, frame_index)
            if writer.isOpened():
                writer.write(annotated)
            if frame_index in evidence_set and len(evidence_paths) < evidence_limit:
                evidence_path = output_dir / f"geometry_evidence_frame_{frame_index:06d}.jpg"
                if cv2.imwrite(str(evidence_path), annotated):
                    evidence_paths.append(str(evidence_path))
            frame_index += 1
    finally:
        cap.release()
        writer.release()
    return {
        "json": str(json_path),
        "overlay_video": str(overlay_path) if overlay_path.is_file() else None,
        "evidence_frames": evidence_paths,
        "frames_overlayed": frame_index,
        "status": "written" if overlay_path.is_file() else "json_only",
    }


def validate_confirmed_geometry(payload: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """Validate per-upload geometry in source-frame coordinates."""
    if width <= 0 or height <= 0:
        raise ValueError("Kích thước frame không hợp lệ.")

    def point_values(key: str, count: int, *, minimum: int = 0) -> list[int]:
        raw = payload.get(key)
        if not isinstance(raw, (list, tuple)) or len(raw) < minimum or len(raw) != count:
            raise ValueError(f"{key} chưa được cấu hình hợp lệ.")
        try:
            values = [int(round(float(value))) for value in raw]
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{key} phải chứa tọa độ số.") from exc
        if any(value < 0 for value in values[::2]) or any(value > width for value in values[::2]):
            raise ValueError(f"{key} nằm ngoài chiều rộng video.")
        if any(value < 0 for value in values[1::2]) or any(value > height for value in values[1::2]):
            raise ValueError(f"{key} nằm ngoài chiều cao video.")
        return values

    signal = point_values("signal_roi", 4)
    if signal[0] >= signal[2] or signal[1] >= signal[3]:
        raise ValueError("ROI đèn phải có chiều rộng và chiều cao lớn hơn 0.")
    line = point_values("stop_line", 4)
    line_length = math.hypot(line[2] - line[0], line[3] - line[1])
    if line_length < 5:
        raise ValueError("Stop Line cần có độ dài tối thiểu 5 pixel.")
    lane_raw = payload.get("lane_roi")
    if not isinstance(lane_raw, (list, tuple)) or len(lane_raw) < 6 or len(lane_raw) % 2:
        raise ValueError("Vùng làn cần ít nhất ba đỉnh.")
    lane = point_values("lane_roi", len(lane_raw))
    lane_points = list(zip(lane[::2], lane[1::2]))
    if len(set(lane_points)) < 3:
        raise ValueError("Vùng làn cần ít nhất ba đỉnh khác nhau.")
    area_twice = abs(sum(lane_points[index][0] * lane_points[(index + 1) % len(lane_points)][1]
                         - lane_points[(index + 1) % len(lane_points)][0] * lane_points[index][1]
                         for index in range(len(lane_points))))
    if area_twice == 0:
        raise ValueError("Các đỉnh vùng làn không tạo thành đa giác có diện tích.")
    direction = str(payload.get("allowed_direction") or "").lower()
    if direction not in {"up", "down", "left", "right"}:
        raise ValueError("Hướng xe phải là up, down, left hoặc right.")
    vector = point_values("direction_vector", 4)
    dx, dy = vector[2] - vector[0], vector[3] - vector[1]
    if math.hypot(dx, dy) < 5:
        raise ValueError("Vector hướng xe quá ngắn.")
    vector_direction = (("right" if dx > 0 else "left") if abs(dx) >= abs(dy)
                        else ("down" if dy > 0 else "up"))
    if vector_direction != direction:
        raise ValueError("Vector phải cùng hướng xe đã chọn.")
    # A stop line must have a non-trivial normal component along travel;
    # lines parallel to the traffic direction cannot be crossed reliably.
    line_dx, line_dy = line[2] - line[0], line[3] - line[1]
    line_length = math.hypot(line_dx, line_dy)
    travel = {"right": (1.0, 0.0), "left": (-1.0, 0.0),
              "down": (0.0, 1.0), "up": (0.0, -1.0)}[direction]
    normal = (-line_dy / line_length, line_dx / line_length)
    if abs(travel[0] * normal[0] + travel[1] * normal[1]) < 0.10:
        raise ValueError("Vạch dừng gần song song với hướng xe; hãy vẽ lại vạch cắt ngang làn.")
    vehicle_roi = point_values("vehicle_detection_roi", 4)
    if vehicle_roi[0] >= vehicle_roi[2] or vehicle_roi[1] >= vehicle_roi[3]:
        raise ValueError("Vùng phát hiện phương tiện không hợp lệ.")
    return {
        "signal_roi": tuple(signal), "stop_line": tuple(line), "lane_roi": tuple(lane),
        "allowed_direction": direction,
        "vehicle_detection_roi": tuple(vehicle_roi),
        "direction_vector": tuple(vector),
    }


def confirm_media_context(
    context: MediaAnalysisContext,
    geometry: dict[str, Any],
    *,
    confirmed_by: str | None = None,
    confirmed_at: str | None = None,
    geometry_source: str = "admin_upload_confirmation",
) -> MediaAnalysisContext:
    """Return a new per-upload context after validated Admin confirmation.

    Never fabricates AUTO_CONFIRMED; manual approval is explicitly recorded as
    ADMIN_CONFIRMED along with confirmer identity, timestamp and geometry source.
    """
    statuses = dict(context.geometry_status or {})
    confidence = dict(context.geometry_confidence or {})
    values = {
        "vehicle_detection_roi": geometry["vehicle_detection_roi"],
        "signal_roi": geometry["signal_roi"], "lane_roi": geometry["lane_roi"],
        "allowed_direction": geometry["allowed_direction"], "stop_line": geometry["stop_line"],
    }
    for key in values:
        statuses[key] = "confirmed"
        confidence[key] = 1.0
    resolved_confirmed_at = confirmed_at or datetime.now(timezone.utc).isoformat()
    confirmed_signal_roi = tuple(geometry["signal_roi"])
    keep_signal_clusters = bool(
        context.signal_clusters
        and (
            (context.signal_roi is not None and tuple(context.signal_roi) == confirmed_signal_roi)
            or any(
                tuple(int(v) for v in (c.get("bbox") or c.get("roi_px") or c.get("roi") or ())) == confirmed_signal_roi
                for c in context.signal_clusters
                if isinstance(c, dict)
            )
        )
    )
    return MediaAnalysisContext(
        source_path=context.source_path, width=context.width, height=context.height,
        fps=context.fps, frame_count=context.frame_count,
        vehicle_detection_roi=tuple(geometry["vehicle_detection_roi"]),
        lane_roi=tuple(geometry["lane_roi"]), signal_roi=confirmed_signal_roi,
        stop_line=tuple(geometry["stop_line"]), allowed_direction=geometry["allowed_direction"],
        status="confirmed_by_admin", limitations=(), sampled_frames=context.sampled_frames,
        vehicle_samples=context.vehicle_samples, signal_samples=context.signal_samples,
        geometry_confidence=confidence, geometry_status=statuses,
        stop_line_candidates=context.stop_line_candidates,
        signal_candidates=context.signal_candidates,
        direction_vector=tuple(geometry["direction_vector"]),
        evidence_frames=context.evidence_frames,
        geometry_methods=context.geometry_methods,
        vehicle_trajectories=context.vehicle_trajectories,
        approaches=context.approaches,
        pedestrian_crossing_clusters=context.pedestrian_crossing_clusters,
        target_corridors=(),
        corridor_directions=(),
        signal_clusters=context.signal_clusters if keep_signal_clusters else (),
        road_y_min_ratio=context.road_y_min_ratio,
        road_topology=context.road_topology,
        active_content_bbox=context.active_content_bbox,
        confirmed_by=confirmed_by,
        confirmed_at=resolved_confirmed_at,
        geometry_source=geometry_source,
    )


def estimate_image_geometry(
    image: np.ndarray,
    vehicle_detections: Sequence[Any],
    signal_detections: Sequence[Any],
    *,
    stop_line_detector: Any | None = None,
    imgsz: int = 640,
) -> dict[str, Any]:
    """Estimate honest, evidence-backed road geometry for a single static traffic image.

    Single images lack temporal trajectories, so inferred spatial regions are explicitly
    tagged as DETECTED / ESTIMATED / CANDIDATE / UNKNOWN and NEVER promoted to VALIDATED
    or violation-ready.
    """
    h, w = image.shape[:2]
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # 0. Scene classification: distinguish close-up vehicle/plate photos from intersection scenes.
    # A close-up photo with no overhead traffic signal and a single dominant vehicle occupying
    # >= 30% of the frame area (or >= 65% of frame height) must NEVER run intersection stop-line
    # detection across the license plate or clip the vehicle out via an intersection Monitoring Region.
    valid_signals_early = sorted(
        [
            d for d in signal_detections
            if getattr(d, "bbox", None) is not None and float(d.bbox[3]) < h * 0.45 and float(d.confidence) >= 0.25
        ],
        key=lambda d: 0.5 * (d.bbox[0] + d.bbox[2]),
    )
    frame_area = max(1.0, float(w * h))
    max_veh_area_ratio = 0.0
    max_veh_height_ratio = 0.0
    for d in vehicle_detections:
        bb = getattr(d, "bbox", None)
        if bb is not None and len(bb) == 4:
            bw = max(0.0, float(bb[2]) - float(bb[0]))
            bh = max(0.0, float(bb[3]) - float(bb[1]))
            max_veh_area_ratio = max(max_veh_area_ratio, (bw * bh) / frame_area)
            max_veh_height_ratio = max(max_veh_height_ratio, bh / max(1.0, float(h)))

    if not valid_signals_early and (max_veh_area_ratio >= 0.30 or max_veh_height_ratio >= 0.65):
        return {
            "scene_type": "CLOSEUP_VEHICLE_PHOTO",
            "approach_id": None,
            "geometry_status": "NEEDS_GEOMETRY_REVIEW",
            "lane_geometry_status": "UNKNOWN",
            "is_violation_ready": False,
            "note": "Ảnh cận cảnh phương tiện/biển số (không có đèn tín hiệu và không phải cảnh nút giao); giữ nguyên phương tiện để nhận diện biển số, không vẽ vạch dừng giả và không kết luận vi phạm.",
            "road_roi": None,
            "monitoring_region": None,
            "lane_ids": [],
            "lanes": [],
            "movement_ids": [],
            "enforcement_corridor": None,
            "stop_line": {"endpoints": None, "source": "none", "confidence": 0.0, "status": "NOT_APPLICABLE"},
            "stop_line_candidates": [],
            "rejected_markings": [],
            "signal_associations": [],
        }

    # 1. Stop-line candidates FIRST (preserved 100% unchanged from Task 29A/29B) so its physical
    # endpoints can anchor the monitored Approach Road ROI without fabricating coordinates.
    def _classify_line_marking(x1: float, y1: float, x2: float, y2: float) -> tuple[str, float, float]:
        dx, dy = float(x2 - x1), float(y2 - y1)
        angle_deg = abs(math.degrees(math.atan2(dy, max(1e-6, abs(dx)))))
        if angle_deg > 12.0:
            return "diagonal_or_box_junction", angle_deg, 0.0
        n_pts = max(20, int(round(math.hypot(dx, dy) / 3.0)))
        xs = np.clip(np.linspace(x1, x2, n_pts).astype(np.int32), 0, w - 1)
        ys = np.clip(np.linspace(y1, y2, n_pts).astype(np.int32), 0, h - 1)
        h_vals = hsv[ys, xs, 0]
        s_vals = hsv[ys, xs, 1]
        v_vals = hsv[ys, xs, 2]
        yellow_ratio = float(np.mean((h_vals >= 14) & (h_vals <= 38) & (s_vals >= 60) & (v_vals >= 110)))
        white_ratio = float(np.mean((s_vals <= 55) & (v_vals >= 175)))
        if yellow_ratio >= 0.22:
            return "box_junction_yellow", angle_deg, yellow_ratio
        bright_bin = (v_vals >= 170).astype(np.int32)
        transitions = int(np.sum(np.abs(np.diff(bright_bin))))
        if transitions >= max(8, int(n_pts * 0.14)) and white_ratio < 0.72:
            return "pedestrian_crossing", angle_deg, white_ratio
        return "stop_line_candidate", angle_deg, white_ratio

    sig_bottoms = [float(d.bbox[3]) for d in signal_detections if getattr(d, "bbox", None) is not None and float(d.bbox[3]) < h * 0.45]
    if sig_bottoms:
        road_top_y = int(round(max(h * 0.30, min(h * 0.44, max(sig_bottoms) + h * 0.12))))
    else:
        road_top_y = int(round(h * 0.32))

    stop_line_candidates: list[dict[str, Any]] = []
    rejected_markings: list[dict[str, Any]] = []

    if stop_line_detector is not None:
        try:
            rd = stop_line_detector.predict(source=image, imgsz=imgsz, conf=0.05, verbose=False)[0]
            d_cands = extract_stop_line_candidates(rd, image.shape, confidence_threshold=0.05, frame_index=0)
            for dc in d_cands:
                cd = dc.as_dict()
                ep = cd.get("endpoints")
                if not ep or len(ep) != 4:
                    continue
                x1, y1, x2, y2 = [float(v) for v in ep]
                if max(y1, y2) < road_top_y + (h - road_top_y) * 0.35:
                    rejected_markings.append({"source": "yoloD", "reason": "above_stop_zone", "endpoints": ep})
                    continue
                kind, ang, paint_ratio = _classify_line_marking(x1, y1, x2, y2)
                if kind != "stop_line_candidate":
                    rejected_markings.append({"source": "yoloD", "reason": kind, "endpoints": ep, "angle_deg": round(ang, 2)})
                    continue
                stop_line_candidates.append({
                    "endpoints": [int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))],
                    "source": "yoloD",
                    "confidence": round(float(cd.get("confidence", 0.0)), 4),
                    "white_paint_ratio": round(paint_ratio, 3),
                    "angle_deg": round(ang, 2),
                    "status": "CANDIDATE",
                })
        except Exception:
            pass

    roi_y_start = int(round(h * 0.58))
    lower_hsv = hsv[roi_y_start:h, :]
    white_mask = ((lower_hsv[:, :, 1] <= 55) & (lower_hsv[:, :, 2] >= 180)).astype(np.uint8) * 255
    white_mask = cv2.morphologyEx(white_mask, cv2.MORPH_CLOSE, np.ones((3, 15), np.uint8))
    edges = cv2.Canny(white_mask, 50, 150)
    hough_lines = cv2.HoughLinesP(edges, 1, np.pi / 180.0, threshold=50, minLineLength=int(w * 0.22), maxLineGap=40)
    if hough_lines is not None:
        best_hough = None
        for seg in np.asarray(hough_lines).reshape(-1, 4):
            x1, y1, x2, y2 = float(seg[0]), float(seg[1] + roi_y_start), float(seg[2]), float(seg[3] + roi_y_start)
            kind, ang, paint_ratio = _classify_line_marking(x1, y1, x2, y2)
            if kind != "stop_line_candidate" or paint_ratio < 0.45:
                continue
            length = math.hypot(x2 - x1, y2 - y1)
            score = (length / float(w)) * 0.6 + paint_ratio * 0.4
            if best_hough is None or score > best_hough["score"]:
                best_hough = {
                    "endpoints": [int(round(min(x1, x2))), int(round(y1)), int(round(max(x1, x2))), int(round(y2))],
                    "source": "opencv_hough",
                    "confidence": round(min(0.95, score), 3),
                    "white_paint_ratio": round(paint_ratio, 3),
                    "angle_deg": round(ang, 2),
                    "status": "CANDIDATE",
                    "score": score,
                }
        if best_hough is not None:
            best_hough.pop("score", None)
            stop_line_candidates.append(best_hough)

    primary_stop_line: dict[str, Any] | None = None
    if stop_line_candidates:
        yd_cands = [c for c in stop_line_candidates if c["source"] == "yoloD"]
        hg_cands = [c for c in stop_line_candidates if c["source"] == "opencv_hough"]
        if yd_cands and hg_cands:
            top_yd = max(yd_cands, key=lambda c: (c["confidence"], c["white_paint_ratio"]))
            top_hg = hg_cands[0]
            ym_yd = 0.5 * (top_yd["endpoints"][1] + top_yd["endpoints"][3])
            ym_hg = 0.5 * (top_hg["endpoints"][1] + top_hg["endpoints"][3])
            if abs(ym_yd - ym_hg) <= 25.0:
                primary_stop_line = {
                    "endpoints": [
                        min(top_yd["endpoints"][0], top_hg["endpoints"][0]),
                        int(round(0.5 * (ym_yd + ym_hg))),
                        max(top_yd["endpoints"][2], top_hg["endpoints"][2]),
                        int(round(0.5 * (ym_yd + ym_hg))),
                    ],
                    "source": "yoloD+opencv_hough",
                    "confidence": round(max(top_yd["confidence"], top_hg["confidence"]), 3),
                    "white_paint_ratio": max(top_yd["white_paint_ratio"], top_hg["white_paint_ratio"]),
                    "status": "CANDIDATE",
                }
        if primary_stop_line is None:
            primary_stop_line = max(stop_line_candidates, key=lambda c: (c["white_paint_ratio"], c["confidence"]))

    # 2. Approach-Scoped Road ROI (ESTIMATED): uses perspective road edges + physical stop-line width
    # to tightly bound ONE forward approach and exclude opposite-direction lanes / central median / sidewalks.
    sl_y = int(round(0.5 * (primary_stop_line["endpoints"][1] + primary_stop_line["endpoints"][3]))) if primary_stop_line else int(round(h * 0.90))
    sl_x1 = int(primary_stop_line["endpoints"][0]) if primary_stop_line else int(round(w * 0.14))
    sl_x2 = int(primary_stop_line["endpoints"][2]) if primary_stop_line else int(round(w * 0.88))

    # Detect perspective median/curb boundary lines converging toward the approach vanishing zone
    mid_gray = gray[road_top_y:sl_y, :]
    mid_edges = cv2.Canny(cv2.GaussianBlur(mid_gray, (5, 5), 0), 50, 140)
    persp_lines = cv2.HoughLinesP(mid_edges, 1, np.pi / 180.0, threshold=45, minLineLength=int(h * 0.12), maxLineGap=25)
    left_top_xs: list[float] = []
    right_top_xs: list[float] = []
    if persp_lines is not None:
        for seg in np.asarray(persp_lines).reshape(-1, 4):
            x1, y1, x2, y2 = float(seg[0]), float(seg[1] + road_top_y), float(seg[2]), float(seg[3] + road_top_y)
            if abs(y2 - y1) < 15.0:
                continue
            # Ensure (x_top, y_top) is upper point and (x_bot, y_bot) is lower point
            if y1 > y2:
                x1, y1, x2, y2 = x2, y2, x1, y1
            slope_dx_dy = (x2 - x1) / (y2 - y1)
            # Project to road_top_y and sl_y
            x_at_top = x1 + slope_dx_dy * (road_top_y - y1)
            x_at_bot = x1 + slope_dx_dy * (sl_y - y1)
            # Left perspective boundary converges inward going up (x_at_bot < x_at_top, slope < -0.15)
            if -1.4 <= slope_dx_dy <= -0.18 and (w * 0.02 <= x_at_bot <= w * 0.35) and (w * 0.28 <= x_at_top <= w * 0.48):
                left_top_xs.append(x_at_top)
            # Right perspective boundary converges inward going up (x_at_bot > x_at_top, slope > 0.15)
            elif 0.18 <= slope_dx_dy <= 1.4 and (w * 0.65 <= x_at_bot <= w * 0.98) and (w * 0.48 <= x_at_top <= w * 0.72):
                right_top_xs.append(x_at_top)

    road_left_top = int(round(float(np.median(left_top_xs)))) if left_top_xs else int(round(max(w * 0.32, sl_x1 + (sl_x2 - sl_x1) * 0.24)))
    road_right_top = int(round(float(np.median(right_top_xs)))) if right_top_xs else int(round(min(w * 0.64, sl_x2 - (sl_x2 - sl_x1) * 0.16)))
    if road_right_top - road_left_top < int(w * 0.16):
        road_left_top = int(round(w * 0.33))
        road_right_top = int(round(w * 0.62))
    road_left_bot = max(0, min(int(round(w * 0.14)), sl_x1 - int(round(w * 0.02))))
    road_right_bot = min(w - 1, max(int(round(w * 0.86)), sl_x2 + int(round(w * 0.06))))

    road_roi_poly = [
        [road_left_top, road_top_y],
        [road_right_top, road_top_y],
        [road_right_bot, h - 1],
        [road_left_bot, h - 1],
    ]

    # 3. Physical Lanes: ONLY created from genuine longitudinal lane markings — NEVER split by signal count!
    # On a single static image without temporal trajectory agreement, do not fabricate lane polygons.
    lanes: list[dict[str, Any]] = []
    lane_ids: list[str] = []
    lane_geometry_status = "UNKNOWN"

    # 4. Traffic Signals & Movements (strictly decoupled from Physical Lanes!)
    valid_signals = sorted(
        [
            d for d in signal_detections
            if getattr(d, "bbox", None) is not None and float(d.bbox[3]) < h * 0.45 and float(d.confidence) >= 0.25
        ],
        key=lambda d: 0.5 * (d.bbox[0] + d.bbox[2]),
    )
    corridor_top_y = int(round(max(road_top_y + (sl_y - road_top_y) * 0.28, h * 0.46)))
    # Interpolate Approach left/right x at corridor_top_y and sl_y along the Approach Road ROI edges
    t_top = (corridor_top_y - road_top_y) / max(1.0, float((h - 1) - road_top_y))
    t_sl = (sl_y - road_top_y) / max(1.0, float((h - 1) - road_top_y))
    ec_x1_top = int(round(road_left_top + t_top * (road_left_bot - road_left_top)))
    ec_x2_top = int(round(road_right_top + t_top * (road_right_bot - road_right_top)))
    ec_x1_bot = int(round(road_left_top + t_sl * (road_left_bot - road_left_top)))
    ec_x2_bot = int(round(road_right_top + t_sl * (road_right_bot - road_right_top)))
    approach_corridor_poly = [
        [ec_x1_top, corridor_top_y],
        [ec_x2_top, corridor_top_y],
        [ec_x2_bot, sl_y],
        [ec_x1_bot, sl_y],
    ]

    approach_id = "APPROACH-1"
    movement_ids: list[str] = []
    signal_associations: list[dict[str, Any]] = []
    approach_anchor_x = int(round(0.5 * (ec_x1_top + ec_x2_top)))
    approach_anchor_y = int(round(corridor_top_y + (sl_y - corridor_top_y) * 0.18))

    for i, sig in enumerate(valid_signals):
        sig_state = str(getattr(sig, "raw_class_name", None) or getattr(sig, "class_name", "unknown")).replace("_light", "")
        mov_id = f"MOVEMENT-UNKNOWN-{i + 1}"
        movement_ids.append(mov_id)
        signal_associations.append({
            "signal_id": f"SIG-{i + 1}",
            "controlled_approach": approach_id,
            "controlled_movement": mov_id,
            "lane_id": None,
            "signal_bbox": [int(round(v)) for v in sig.bbox],
            "signal_state": sig_state,
            "confidence": round(float(sig.confidence), 3),
            "target_point": [approach_anchor_x, approach_anchor_y],
            "evidence": ["overhead_signal_detection", "single_approach_perspective"],
            "status": "SIGNAL_ASSOCIATION_ESTIMATED",
        })

    # 5. Single Approach-Level Enforcement Corridor & Bounded 4-Boundary Monitoring Region
    # (left boundary, right boundary, upstream boundary, stop-line boundary — NEVER extends to horizon!)
    downstream_boundary_y = min(h - 1, sl_y + max(18, int(round(h * 0.05))))
    t_dn = (downstream_boundary_y - road_top_y) / max(1.0, float((h - 1) - road_top_y))
    mr_x1_bot = int(round(road_left_top + t_dn * (road_left_bot - road_left_top)))
    mr_x2_bot = int(round(road_right_top + t_dn * (road_right_bot - road_right_top)))
    monitoring_region_poly = [
        [ec_x1_top, corridor_top_y],
        [ec_x2_top, corridor_top_y],
        [mr_x2_bot, downstream_boundary_y],
        [mr_x1_bot, downstream_boundary_y],
    ]
    monitoring_region = {
        "monitoring_region_id": "MON-1",
        "approach_id": approach_id,
        "label": "Monitoring Region (4 biên: trái/phải/upstream/stop-line)",
        "polygon": monitoring_region_poly,
        "upstream_boundary_y": int(corridor_top_y),
        "stop_line_y": int(sl_y),
        "downstream_boundary_y": int(downstream_boundary_y),
        "boundaries": {
            "left_boundary": [[ec_x1_top, corridor_top_y], [mr_x1_bot, downstream_boundary_y]],
            "right_boundary": [[ec_x2_top, corridor_top_y], [mr_x2_bot, downstream_boundary_y]],
            "upstream_boundary": [[ec_x1_top, corridor_top_y], [ec_x2_top, corridor_top_y]],
            "stop_line_boundary": [sl_x1, sl_y, sl_x2, sl_y],
        },
        "status": "CANDIDATE",
    }

    enforcement_corridor = {
        "approach_id": approach_id,
        "lane_id": None,
        "movement_id": None,
        "label": "Approach Corridor (1 hướng giám sát)",
        "polygon": approach_corridor_poly,
        "status": "CANDIDATE",
        "violation_enabled": False,
    }

    return {
        "scene_type": "INTERSECTION_SCENE",
        "approach_id": approach_id,
        "geometry_status": "NEEDS_GEOMETRY_REVIEW",
        "lane_geometry_status": lane_geometry_status,
        "is_violation_ready": False,
        "note": "Ảnh tĩnh xác định 1 Approach + Monitoring Region 4 biên (trái, phải, upstream, stop-line); chưa đủ bằng chứng vạch phân làn vật lý/quỹ đạo để chia Physical Lane (lane_geometry_status=UNKNOWN), không xử lý vi phạm.",
        "road_roi": {"approach_id": approach_id, "polygon": road_roi_poly, "status": "ESTIMATED", "perspective_edges_used": bool(left_top_xs or right_top_xs)},
        "monitoring_region": monitoring_region,
        "lane_ids": lane_ids,
        "lanes": lanes,
        "movement_ids": movement_ids,
        "enforcement_corridor": enforcement_corridor,
        "stop_line": primary_stop_line or {"endpoints": None, "source": "none", "confidence": 0.0, "status": "UNKNOWN"},
        "stop_line_candidates": stop_line_candidates,
        "rejected_markings": rejected_markings,
        "signal_associations": signal_associations,
    }
