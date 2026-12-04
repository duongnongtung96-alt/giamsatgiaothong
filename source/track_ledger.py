"""Separate per-frame boxes, tracker identities, and estimated vehicle journeys.

Supports two strictly bounded association stages:
1. Direct high-IoU short-gap ID-switch merge (IoU >= 0.50 within switch_match_gap).
2. Conditional motion-predicted re-association through short detection gaps
   (requiring class, corridor, direction, bbox size, lateral alignment,
   predicted spatial proximity, temporal bound, and unambiguity margin).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
from typing import Any, Iterable, Mapping

from source.detection_types import Detection


_DIRECTION_VECTORS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
}
_OPPOSITE_DIRECTION: dict[str, str] = {
    "up": "down",
    "down": "up",
    "left": "right",
    "right": "left",
}


@dataclass(slots=True)
class _Entity:
    class_name: str
    bbox: tuple[float, float, float, float]
    frame_index: int
    track_ids: set[int]
    last_track_id: int
    timestamp: float | None = None
    corridor_id: int | str | None = None
    direction: str | None = None
    vx: float = 0.0
    vy: float = 0.0
    has_velocity: bool = False
    history: deque[tuple[int, float | None, tuple[float, float, float, float]]] = field(
        default_factory=lambda: deque(maxlen=16)
    )


class VehicleTrackLedger:
    """Count persistent tracked journeys once and safely re-associate ID swaps.

    Same-ID detections are one vehicle across frames. A new ID can join a
    recently missing entity ONLY when either:
    - Direct overlap is strong (same class, IoU >= 0.50, gap <= switch_match_gap), OR
    - Motion-predicted re-association passes all safety gates (class, corridor,
      direction, bbox size consistency, lateral alignment, predicted center
      proximity, temporal bound, and unambiguity margin against runner-up).
    Otherwise it starts a new journey. Never fabricates detections.
    """

    def __init__(
        self,
        *,
        max_gap_frames: int = 30,
        switch_match_gap: int = 3,
        fps: float = 30.0,
        max_reassoc_gap_seconds: float = 0.90,
        max_reassoc_gap_frames: int | None = None,
        min_reassoc_score: float = 0.55,
        ambiguity_margin: float = 0.12,
    ) -> None:
        self.max_gap_frames = max(1, int(max_gap_frames))
        self.switch_match_gap = max(1, int(switch_match_gap))
        self.fps = max(1.0, float(fps or 30.0))
        self.max_reassoc_gap_seconds = max(0.05, float(max_reassoc_gap_seconds))
        if max_reassoc_gap_frames is not None:
            self.max_reassoc_gap_frames = max(self.switch_match_gap, int(max_reassoc_gap_frames))
        else:
            # Cap at 14 frames (~0.88s at 16fps, ~0.47s at 30fps) so long gaps never bridge blindly.
            self.max_reassoc_gap_frames = min(
                self.max_gap_frames,
                min(14, max(5, int(round(self.fps * self.max_reassoc_gap_seconds)))),
            )
        self.min_reassoc_score = float(min_reassoc_score)
        self.ambiguity_margin = float(ambiguity_margin)

        self.entities: dict[int, _Entity] = {}
        self.track_to_entity: dict[int, int] = {}
        self.entity_observation_counts: dict[int, int] = {}
        self.seen_track_ids: set[int] = set()
        self.track_lifetimes: dict[int, dict[str, int | str]] = {}
        self.last_active_ids: set[int] = set()
        self.next_entity_id = 1
        self.id_switch_merges = 0
        self.motion_reassociations = 0
        self.ambiguous_reassociation_rejections = 0
        self.long_gap_reappearances = 0
        self.track_id_reappearances = 0
        self.last_reassociations: list[tuple[int, int, int]] = []

    @staticmethod
    def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
        x1, y1 = max(a[0], b[0]), max(a[1], b[1])
        x2, y2 = min(a[2], b[2]), min(a[3], b[3])
        intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
        area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
        union = area_a + area_b - intersection
        return intersection / union if union > 0 else 0.0

    @staticmethod
    def _center(box: tuple[float, float, float, float]) -> tuple[float, float]:
        return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)

    @staticmethod
    def _dims(box: tuple[float, float, float, float]) -> tuple[float, float, float]:
        w = max(1.0, box[2] - box[0])
        h = max(1.0, box[3] - box[1])
        return w, h, math.hypot(w, h)

    @staticmethod
    def _infer_cardinal_direction(dx: float, dy: float, min_motion: float = 4.0) -> str | None:
        if math.hypot(dx, dy) < min_motion:
            return None
        if abs(dx) >= 1.25 * abs(dy):
            return "right" if dx > 0 else "left"
        if abs(dy) >= 1.25 * abs(dx):
            return "down" if dy > 0 else "up"
        return ("right" if dx > 0 else "left") if abs(dx) >= abs(dy) else ("down" if dy > 0 else "up")

    @classmethod
    def _update_entity_kinematics(cls, entity: _Entity) -> None:
        if len(entity.history) < 2:
            return
        last_frame, _last_ts, last_box = entity.history[-1]
        last_cx, last_cy = cls._center(last_box)
        lw, lh, _ = cls._dims(last_box)

        # Find the earliest distinct observation within the last 15 frames.
        ref_entry = None
        for entry in entity.history:
            f_idx, _ts, box = entry
            df = last_frame - f_idx
            if df <= 0 or df > 15:
                continue
            cx, cy = cls._center(box)
            if abs(last_cx - cx) + abs(last_cy - cy) + abs(last_box[1] - box[1]) + abs(last_box[3] - box[3]) > 0.5:
                ref_entry = entry
                break
        if ref_entry is None:
            return

        first_frame, _first_ts, first_box = ref_entry
        df = float(last_frame - first_frame)
        first_cx, first_cy = cls._center(first_box)
        vx = (last_cx - first_cx) / df
        vy = (last_cy - first_cy) / df

        # Handle frame-edge clipping (e.g. vehicle entering from bottom edge y2=H while top edge y1 moves upward):
        # if bottom edge is pinned (|dy2| <= 1.5) while top edge moves steadily, use top-edge speed.
        dy1 = last_box[1] - first_box[1]
        dy2 = last_box[3] - first_box[3]
        if abs(dy2) <= 1.5 and abs(dy1) >= 6.0 and abs(dy1 / df) > abs(vy):
            vy = dy1 / df
        elif abs(dy1) <= 1.5 and abs(dy2) >= 6.0 and abs(dy2 / df) > abs(vy):
            vy = dy2 / df

        max_speed = 0.65 * max(lw, lh)
        speed = math.hypot(vx, vy)
        if speed > max_speed and speed > 1e-6:
            scale = max_speed / speed
            vx *= scale
            vy *= scale

        entity.vx = vx
        entity.vy = vy
        entity.has_velocity = speed >= 1.0
        inferred = cls._infer_cardinal_direction(vx * df, vy * df, min_motion=max(4.0, 0.08 * max(lw, lh)))
        if entity.direction is None and inferred is not None:
            entity.direction = inferred

    def _score_motion_candidate(
        self,
        candidate: _Entity,
        detection: Detection,
        frame_index: int,
        *,
        det_corridor: int | str | None,
        det_direction: str | None,
    ) -> float | None:
        gap_frames = frame_index - candidate.frame_index
        if gap_frames <= 0 or gap_frames > self.max_reassoc_gap_frames or gap_frames > self.max_gap_frames:
            return None
        if detection.timestamp is not None and candidate.timestamp is not None:
            gap_seconds = float(detection.timestamp) - float(candidate.timestamp)
            if gap_seconds <= 0.0 or gap_seconds > self.max_reassoc_gap_seconds:
                return None
        else:
            if (gap_frames / self.fps) > self.max_reassoc_gap_seconds:
                return None

        # 1. Class consistency (strict).
        if candidate.class_name != detection.class_name:
            return None

        # 2. Corridor consistency (strict when both known).
        if candidate.corridor_id is not None and det_corridor is not None:
            if candidate.corridor_id != det_corridor:
                return None

        # 3. Direction consistency (never merge opposing/perpendicular tracks).
        if candidate.direction is not None and det_direction is not None:
            if candidate.direction != det_direction:
                return None

        # 4. Bbox size consistency.
        cw, ch, cdiag = self._dims(candidate.bbox)
        dw, dh, ddiag = self._dims(detection.bbox)
        w_ratio = min(cw, dw) / max(cw, dw)
        h_ratio = min(ch, dh) / max(ch, dh)
        area_ratio = min(cw * ch, dw * dh) / max(cw * ch, dw * dh)
        if w_ratio < 0.45 or h_ratio < 0.45 or area_ratio < 0.25:
            return None

        # Must have motion/direction basis when gap exceeds direct-IoU window.
        if not candidate.has_velocity and candidate.direction is None:
            return None

        cand_cx, cand_cy = self._center(candidate.bbox)
        det_cx, det_cy = self._center(detection.bbox)
        disp_x = det_cx - cand_cx
        disp_y = det_cy - cand_cy
        disp_len = math.hypot(disp_x, disp_y)

        # Build expected travel unit vector from velocity or confirmed direction.
        vel_speed = math.hypot(candidate.vx, candidate.vy)
        if candidate.has_velocity and vel_speed >= 1.0:
            ux, uy = candidate.vx / vel_speed, candidate.vy / vel_speed
        elif candidate.direction in _DIRECTION_VECTORS:
            ux, uy = _DIRECTION_VECTORS[candidate.direction]
        else:
            return None

        # Check forward motion & lateral lane alignment (prevents merging side-by-side or opposite vehicles).
        forward_proj = disp_x * ux + disp_y * uy
        lateral_err = abs(-disp_x * uy + disp_y * ux)
        if disp_len >= 4.0 and forward_proj <= 0.0:
            return None  # Moved backwards / opposite to travel direction!
        if candidate.direction in _DIRECTION_VECTORS:
            dux, duy = _DIRECTION_VECTORS[candidate.direction]
            dir_forward = disp_x * dux + disp_y * duy
            dir_lateral = abs(-disp_x * duy + disp_y * dux)
            if disp_len >= 4.0 and dir_forward <= 0.0:
                return None
            lateral_err = max(lateral_err, dir_lateral)

        # Tight lateral bound: side-by-side vehicle in adjacent lane fails immediately.
        max_lateral = max(18.0, 0.55 * max(cw, dw))
        if lateral_err > max_lateral:
            return None
        if disp_len >= 8.0 and forward_proj < 1.2 * lateral_err:
            return None

        # Perspective-adjusted velocity prediction: as bbox shrinks/grows, apparent pixel speed scales with sqrt(area_ratio).
        scale = math.sqrt((dw * dh) / max(1.0, cw * ch))
        if candidate.has_velocity:
            v_factor = max(0.65, min(1.15, (1.0 + scale) * 0.5))
            pred_vx = candidate.vx * v_factor
            pred_vy = candidate.vy * v_factor
            pred_cx = cand_cx + pred_vx * gap_frames
            pred_cy = cand_cy + pred_vy * gap_frames
            pred_dist = math.hypot(det_cx - pred_cx, det_cy - pred_cy)
            max_pred_dist = max(24.0, min(135.0, 0.65 * max(cdiag, ddiag) + 3.5 * gap_frames))
            if pred_dist > max_pred_dist:
                return None
            # Predicted box shifted to (pred_cx, pred_cy) with target scale for predicted IoU.
            pred_box = (
                pred_cx - dw / 2.0,
                pred_cy - dh / 2.0,
                pred_cx + dw / 2.0,
                pred_cy + dh / 2.0,
            )
            pred_iou = self._iou(pred_box, detection.bbox)
        else:
            # Direction known without stable velocity: tighter forward distance window only.
            max_pred_dist = max(24.0, min(90.0, 0.50 * max(cdiag, ddiag) + 6.0 * gap_frames))
            if disp_len > max_pred_dist:
                return None
            pred_dist = disp_len * 0.5
            pred_iou = self._iou(candidate.bbox, detection.bbox)

        dist_score = max(0.0, 1.0 - pred_dist / max(1.0, max_pred_dist))
        lateral_score = max(0.0, 1.0 - lateral_err / max(1.0, max_lateral))
        size_score = 0.5 * (w_ratio + h_ratio)
        gap_penalty = 0.08 * (gap_frames / max(1.0, float(self.max_reassoc_gap_frames)))
        total = 0.45 * dist_score + 0.25 * pred_iou + 0.15 * lateral_score + 0.15 * size_score - gap_penalty
        return total if total >= self.min_reassoc_score else None

    def update(
        self,
        detections: Iterable[Detection],
        frame_index: int,
        *,
        corridor_by_track: Mapping[int, int | str | None] | None = None,
        direction_by_track: Mapping[int, str | None] | None = None,
    ) -> dict[str, Any]:
        vehicles = [d for d in detections if d.track_id is not None and d.track_id > 0]
        active_ids = {int(d.track_id) for d in vehicles if d.track_id is not None}
        lost_ids = self.last_active_ids - active_ids
        new_active_ids = active_ids - self.last_active_ids
        reappeared_ids = sum(1 for track_id in new_active_ids if track_id in self.seen_track_ids)
        self.track_id_reappearances += reappeared_ids
        self.last_reassociations = []

        claimed_entities: set[int] = set()
        unmatched_detections: list[Detection] = []

        # Pass 1: Update already-mapped active tracks and handle long-gap expirations.
        for detection in vehicles:
            assert detection.track_id is not None
            track_id = int(detection.track_id)
            entity_id = self.track_to_entity.get(track_id)
            entity = self.entities.get(entity_id) if entity_id is not None else None
            if entity is not None and frame_index - entity.frame_index > self.max_gap_frames:
                self.long_gap_reappearances += 1
                self.track_to_entity.pop(track_id, None)
                entity = None
                entity_id = None
            if entity is not None:
                self._apply_observation(
                    entity_id,  # type: ignore[arg-type]
                    entity,
                    detection,
                    frame_index,
                    corridor=corridor_by_track.get(track_id) if corridor_by_track else None,
                    direction=direction_by_track.get(track_id) if direction_by_track else None,
                )
                claimed_entities.add(entity_id)  # type: ignore[arg-type]
            else:
                unmatched_detections.append(detection)

        # Pass 2: Stage 1 direct high-IoU switch merges (gap <= switch_match_gap, IoU >= 0.50).
        still_unmatched: list[Detection] = []
        for detection in unmatched_detections:
            assert detection.track_id is not None
            track_id = int(detection.track_id)
            direct_candidates = [
                (candidate_id, candidate, self._iou(candidate.bbox, detection.bbox))
                for candidate_id, candidate in self.entities.items()
                if frame_index - candidate.frame_index <= self.switch_match_gap
                and candidate_id not in claimed_entities
                and not (candidate.track_ids & active_ids)
                and candidate.class_name == detection.class_name
                and self._iou(candidate.bbox, detection.bbox) >= 0.50
            ]
            if direct_candidates:
                direct_candidates.sort(key=lambda item: item[2], reverse=True)
                if len(direct_candidates) >= 2 and (direct_candidates[0][2] - direct_candidates[1][2]) < self.ambiguity_margin:
                    self.ambiguous_reassociation_rejections += 1
                    still_unmatched.append(detection)
                    continue
                entity_id, entity, _ = direct_candidates[0]
                old_tid = entity.last_track_id
                self.id_switch_merges += 1
                self.track_to_entity[track_id] = entity_id
                if old_tid != track_id:
                    self.last_reassociations.append((old_tid, track_id, entity_id))
                self._apply_observation(
                    entity_id,
                    entity,
                    detection,
                    frame_index,
                    corridor=corridor_by_track.get(track_id) if corridor_by_track else None,
                    direction=direction_by_track.get(track_id) if direction_by_track else None,
                )
                claimed_entities.add(entity_id)
            else:
                still_unmatched.append(detection)

        # Pass 3: Stage 2 conditional motion-predicted re-association with global unambiguity check.
        if still_unmatched:
            det_scores: dict[int, list[tuple[int, float]]] = {}
            entity_competitors: dict[int, list[tuple[int, float]]] = {}
            for det_idx, detection in enumerate(still_unmatched):
                assert detection.track_id is not None
                track_id = int(detection.track_id)
                det_corridor = corridor_by_track.get(track_id) if corridor_by_track else None
                det_direction = direction_by_track.get(track_id) if direction_by_track else None
                scored: list[tuple[int, float]] = []
                for candidate_id, candidate in self.entities.items():
                    if candidate_id in claimed_entities or (candidate.track_ids & active_ids):
                        continue
                    score = self._score_motion_candidate(
                        candidate,
                        detection,
                        frame_index,
                        det_corridor=det_corridor,
                        det_direction=det_direction,
                    )
                    if score is not None:
                        scored.append((candidate_id, score))
                        entity_competitors.setdefault(candidate_id, []).append((det_idx, score))
                scored.sort(key=lambda item: item[1], reverse=True)
                det_scores[det_idx] = scored

            for det_idx, detection in enumerate(still_unmatched):
                assert detection.track_id is not None
                track_id = int(detection.track_id)
                det_corridor = corridor_by_track.get(track_id) if corridor_by_track else None
                det_direction = direction_by_track.get(track_id) if direction_by_track else None
                scored = [item for item in det_scores.get(det_idx, []) if item[0] not in claimed_entities]

                matched_entity_id: int | None = None
                if scored:
                    best_eid, best_score = scored[0]
                    # Reject if another candidate journey is nearly as good for this detection.
                    if len(scored) >= 2 and (best_score - scored[1][1]) < self.ambiguity_margin:
                        self.ambiguous_reassociation_rejections += 1
                    else:
                        # Reject if another new track competes closely for the same old journey.
                        rivals = sorted(entity_competitors.get(best_eid, []), key=lambda item: item[1], reverse=True)
                        if len(rivals) >= 2 and rivals[0][0] == det_idx and (rivals[0][1] - rivals[1][1]) < self.ambiguity_margin:
                            self.ambiguous_reassociation_rejections += 1
                        elif rivals and rivals[0][0] == det_idx:
                            matched_entity_id = best_eid

                if matched_entity_id is not None:
                    entity = self.entities[matched_entity_id]
                    old_tid = entity.last_track_id
                    self.id_switch_merges += 1
                    self.motion_reassociations += 1
                    self.track_to_entity[track_id] = matched_entity_id
                    if old_tid != track_id:
                        self.last_reassociations.append((old_tid, track_id, matched_entity_id))
                    self._apply_observation(
                        matched_entity_id,
                        entity,
                        detection,
                        frame_index,
                        corridor=det_corridor,
                        direction=det_direction,
                    )
                    claimed_entities.add(matched_entity_id)
                else:
                    entity_id = self.next_entity_id
                    self.next_entity_id += 1
                    entity = _Entity(
                        class_name=detection.class_name,
                        bbox=detection.bbox,
                        frame_index=frame_index,
                        track_ids=set(),
                        last_track_id=track_id,
                        timestamp=detection.timestamp,
                        corridor_id=det_corridor,
                        direction=det_direction,
                    )
                    self.entities[entity_id] = entity
                    self.entity_observation_counts[entity_id] = 0
                    self.track_to_entity[track_id] = entity_id
                    self._apply_observation(
                        entity_id,
                        entity,
                        detection,
                        frame_index,
                        corridor=det_corridor,
                        direction=det_direction,
                    )
                    claimed_entities.add(entity_id)

        for track_id, entity_id in list(self.track_to_entity.items()):
            entity = self.entities.get(entity_id)
            if entity is None or frame_index - entity.frame_index > self.max_gap_frames:
                self.track_to_entity.pop(track_id, None)
        for entity_id, entity in list(self.entities.items()):
            if frame_index - entity.frame_index > self.max_gap_frames:
                self.entities.pop(entity_id, None)

        self.last_active_ids = active_ids
        return {
            "active_track_ids": len(active_ids),
            "tracked_vehicle_detections": len(vehicles),
            "lost_track_ids_this_frame": len(lost_ids),
            "reappeared_track_ids_this_frame": reappeared_ids,
            "unique_track_ids": len(self.seen_track_ids),
            "candidate_track_entities": self.next_entity_id - 1,
            "estimated_unique_vehicles": sum(count >= 2 for count in self.entity_observation_counts.values()),
            "unconfirmed_short_track_entities": sum(count < 2 for count in self.entity_observation_counts.values()),
            "id_switch_merges": self.id_switch_merges,
            "motion_reassociations": self.motion_reassociations,
            "ambiguous_reassociation_rejections": self.ambiguous_reassociation_rejections,
            "reassociated_pairs": list(self.last_reassociations),
            "long_gap_reappearances": self.long_gap_reappearances,
            "track_lifetimes": {
                str(track_id): dict(values)
                for track_id, values in sorted(self.track_lifetimes.items())
            },
        }

    def _apply_observation(
        self,
        entity_id: int,
        entity: _Entity,
        detection: Detection,
        frame_index: int,
        *,
        corridor: int | str | None,
        direction: str | None,
    ) -> None:
        assert detection.track_id is not None
        track_id = int(detection.track_id)
        entity.class_name = detection.class_name
        entity.bbox = detection.bbox
        entity.frame_index = frame_index
        entity.last_track_id = track_id
        if detection.timestamp is not None:
            entity.timestamp = detection.timestamp
        if corridor is not None:
            entity.corridor_id = corridor
        if direction is not None:
            entity.direction = direction
        entity.track_ids.add(track_id)
        entity.history.append((frame_index, detection.timestamp, detection.bbox))
        self._update_entity_kinematics(entity)
        self.entity_observation_counts[entity_id] = self.entity_observation_counts.get(entity_id, 0) + 1
        self.seen_track_ids.add(track_id)
        lifetime = self.track_lifetimes.setdefault(
            track_id,
            {"first_frame": frame_index, "last_frame": frame_index, "detections": 0, "class_name": detection.class_name},
        )
        lifetime["last_frame"] = frame_index
        lifetime["detections"] = int(lifetime["detections"]) + 1
