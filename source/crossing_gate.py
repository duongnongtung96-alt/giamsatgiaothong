"""Local stop-line Crossing Gate (Task 14F, crossing-event-first architecture).

A ``CrossingGate`` belongs to exactly ONE target approach (corridor + stop-line segment + allowed
direction + signal binding).  It deliberately knows nothing about the rest of the road: it only
observes vehicles inside a short *pre-line observation strip*, the *stop-line segment itself* and
a short *post-line confirmation strip*.  A crossing candidate is emitted only when the contact
point (bottom-centre) of one track moves from the pre-line side to the post-line side of the very
same segment, in the allowed travel direction, with enough local history.  The traffic-light state
is looked up *at the crossing frame* (never from the final frame of the video).

Nothing here uses a global Y coordinate: all geometry is expressed with a signed distance to the
(possibly slanted) stop-line segment, so up/down/left/right and arbitrary-angle lines are handled
by the same code path.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

Point = tuple[float, float]

_DIR_VECTORS: dict[str, Point] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
}

# Crossing classification labels (Task 14F Section VI).
CROSSING_RED = "crossing_red"
CROSSING_YELLOW = "crossing_yellow"
CROSSING_GREEN = "crossing_green"
CROSSING_UNKNOWN_SIGNAL = "crossing_signal_unknown"


def _point_in_polygon(poly: Sequence[float], x: float, y: float) -> bool:
    n = len(poly) // 2
    if n < 3:
        return True
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = poly[2 * i], poly[2 * i + 1]
        xj, yj = poly[2 * j], poly[2 * j + 1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


@dataclass(frozen=True, slots=True)
class CrossingCandidate:
    """One validated pre-line -> post-line transition of one track."""

    track_id: int
    corridor_id: str
    stop_line_id: str | None
    direction: str
    crossing_frame_index: int
    crossing_timestamp: float | None
    previous_contact: Point
    current_contact: Point
    previous_signed_distance: float
    current_signed_distance: float
    pre_observations: int
    signal_state_at_crossing: str
    signal_window_states: tuple[str, ...]
    classification: str
    segment_param: float

    @property
    def is_red_light_crossing(self) -> bool:
        return self.classification == CROSSING_RED

    def as_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "corridor_id": self.corridor_id,
            "stop_line_id": self.stop_line_id,
            "direction": self.direction,
            "crossing_frame_index": self.crossing_frame_index,
            "crossing_timestamp": self.crossing_timestamp,
            "previous_contact": [round(self.previous_contact[0], 1), round(self.previous_contact[1], 1)],
            "current_contact": [round(self.current_contact[0], 1), round(self.current_contact[1], 1)],
            "previous_signed_distance": round(self.previous_signed_distance, 2),
            "current_signed_distance": round(self.current_signed_distance, 2),
            "pre_observations": self.pre_observations,
            "signal_state_at_crossing": self.signal_state_at_crossing,
            "signal_window_states": list(self.signal_window_states),
            "classification": self.classification,
            "segment_param": round(self.segment_param, 3),
        }


@dataclass(slots=True)
class _TrackLocal:
    """Local observation record of one track inside the gate (no far-away history)."""

    track_id: int
    obs: deque = field(default_factory=lambda: deque(maxlen=48))  # (frame, ts, contact, signed, s)
    pre_count: int = 0
    first_side: str | None = None  # "pre" | "post"
    last_frame: int = -1
    emitted: bool = False
    status: str = "observing"


class CrossingGate:
    """Crossing gate of one approach (one corridor, one stop-line segment, one direction)."""

    def __init__(
        self,
        *,
        corridor_id: str,
        stop_line: Sequence[float],
        direction: str,
        frame_shape: Sequence[int],
        stop_line_id: str | None = None,
        lane_polygon: Sequence[float] | None = None,
        pre_depth: float | None = None,
        post_depth: float | None = None,
        min_pre_observations: int = 2,
        segment_margin: float = 0.10,
        max_gap_frames: int = 20,
        signal_window: int = 2,
    ) -> None:
        if direction not in _DIR_VECTORS:
            raise ValueError(f"invalid direction {direction!r}")
        x1, y1, x2, y2 = (float(v) for v in stop_line)
        length = math.hypot(x2 - x1, y2 - y1)
        if length < 8.0:
            raise ValueError("degenerate stop-line segment")
        self.corridor_id = str(corridor_id)
        self.stop_line_id = stop_line_id
        self.direction = direction
        self.p1: Point = (x1, y1)
        self.p2: Point = (x2, y2)
        self.length = length
        self.lane_polygon = tuple(float(v) for v in lane_polygon) if lane_polygon else None
        height, width = int(frame_shape[0]), int(frame_shape[1])
        self.frame_shape = (height, width)
        tx, ty = _DIR_VECTORS[direction]
        self.travel: Point = (tx, ty)
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        self.line_unit: Point = (ux, uy)
        nx, ny = -uy, ux
        if nx * tx + ny * ty < 0:
            nx, ny = -nx, -ny
        self.normal: Point = (nx, ny)  # points from the pre-line side to the post-line side
        if abs(nx * tx + ny * ty) < 0.35:
            raise ValueError("stop-line is (nearly) parallel to the allowed travel direction")
        axis_extent = float(height if direction in {"up", "down"} else width)
        self.pre_depth = float(pre_depth if pre_depth is not None else max(120.0, 0.28 * axis_extent))
        self.post_depth = float(post_depth if post_depth is not None else max(90.0, 0.22 * axis_extent))
        self.min_pre_observations = int(min_pre_observations)
        self.segment_margin = float(segment_margin)
        self.max_gap_frames = int(max_gap_frames)
        self.signal_window = int(signal_window)
        self._tracks: dict[int, _TrackLocal] = {}
        self._signal: dict[int, str] = {}
        self.candidates: dict[int, CrossingCandidate] = {}
        self.post_crossing_observations: dict[int, dict[str, Any]] = {}
        self.rejections: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ geometry
    def signed_distance(self, pt: Point) -> float:
        return (pt[0] - self.p1[0]) * self.normal[0] + (pt[1] - self.p1[1]) * self.normal[1]

    def segment_param(self, pt: Point) -> float:
        return ((pt[0] - self.p1[0]) * self.line_unit[0] + (pt[1] - self.p1[1]) * self.line_unit[1]) / self.length

    def in_zone(self, pt: Point, bbox: Sequence[float] | None = None) -> bool:
        sd = self.signed_distance(pt)
        if sd < -self.pre_depth or sd > self.post_depth:
            return False
        s = self.segment_param(pt)
        if s < -self.segment_margin or s > 1.0 + self.segment_margin:
            return False
        if self.lane_polygon is not None and not _point_in_polygon(self.lane_polygon, pt[0], pt[1]):
            # Wide foreground vehicle straddling the corridor edge: accept if an inner wheel contact
            # point (25% or 75% across bbox width at bottom edge y2) lies inside the corridor polygon.
            if bbox is not None and len(bbox) == 4:
                bx1, _by1, bx2, by2 = (float(v) for v in bbox)
                bw = bx2 - bx1
                if bw >= 80.0:
                    for qx in (bx1 + 0.25 * bw, bx1 + 0.75 * bw):
                        if _point_in_polygon(self.lane_polygon, qx, by2):
                            return True
            # Tolerate contact points just outside the corridor edge on the line itself.
            return abs(sd) <= 14.0 and -0.02 <= s <= 1.02
        return True

    def strip_polygons(self) -> dict[str, tuple[float, ...]]:
        """Quadrilaterals of the pre / post strips (for drawing and diagnostics)."""
        (x1, y1), (x2, y2) = self.p1, self.p2
        nx, ny = self.normal
        pre = (x1 - nx * self.pre_depth, y1 - ny * self.pre_depth, x2 - nx * self.pre_depth, y2 - ny * self.pre_depth, x2, y2, x1, y1)
        post = (x1, y1, x2, y2, x2 + nx * self.post_depth, y2 + ny * self.post_depth, x1 + nx * self.post_depth, y1 + ny * self.post_depth)
        return {"pre_line_strip": pre, "post_line_strip": post}

    # ------------------------------------------------------------------ signal
    def observe_signal(self, frame_index: int, state: str) -> None:
        self._signal[int(frame_index)] = str(state or "unknown").lower()
        if len(self._signal) > 600:
            for key in sorted(self._signal)[:200]:
                self._signal.pop(key, None)

    def signal_at(self, frame_index: int) -> tuple[str, tuple[str, ...]]:
        """Signal state at (and around) a given frame -- never the last frame of the video."""
        window = tuple(
            self._signal.get(f, "unknown")
            for f in range(frame_index - self.signal_window, frame_index + 1)
            if f in self._signal
        )
        at = self._signal.get(int(frame_index), "unknown")
        if at == "unknown" and window:
            known = [s for s in window if s != "unknown"]
            if known:
                at = max(set(known), key=known.count)
        return at, window

    # ------------------------------------------------------------------ tracking
    def forget(self, track_id: int) -> None:
        self._tracks.pop(int(track_id), None)

    def inherit_track(self, old_track_id: int, new_track_id: int) -> bool:
        """Carry verified local pre-line history across a TrackLedger-confirmed ID switch."""
        old_id, new_id = int(old_track_id), int(new_track_id)
        if old_id == new_id or new_id in self._tracks:
            return False
        prev_state = self._tracks.get(old_id)
        if prev_state is None:
            return False
        cloned = _TrackLocal(
            track_id=new_id,
            obs=deque(prev_state.obs, maxlen=prev_state.obs.maxlen),
            pre_count=prev_state.pre_count,
            first_side=prev_state.first_side,
            last_frame=prev_state.last_frame,
            emitted=prev_state.emitted,
            status=prev_state.status,
        )
        self._tracks[new_id] = cloned
        if old_id in self.candidates and new_id not in self.candidates:
            self.candidates[new_id] = self.candidates[old_id]
        return True

    def observe(
        self,
        track_id: int,
        contact: Point,
        frame_index: int,
        timestamp: float | None = None,
        bbox: Sequence[float] | None = None,
    ) -> CrossingCandidate | None:
        """Feed one contact point; returns a candidate exactly once per track."""
        track_id = int(track_id)
        state = self._tracks.get(track_id)
        if state is not None and state.emitted:
            if track_id not in self.post_crossing_observations and int(frame_index) > state.last_frame:
                self.post_crossing_observations[track_id] = {
                    "after_frame_index": int(frame_index),
                    "after_timestamp": timestamp,
                    "after_contact": [round(float(contact[0]), 1), round(float(contact[1]), 1)],
                    "after_signed_distance": round(float(self.signed_distance(contact)), 2),
                }
            return None
        sd = self.signed_distance(contact)
        s = self.segment_param(contact)
        if not self.in_zone(contact, bbox=bbox):
            # Left the local gate -> drop local history (no far-away tracking).
            if state is not None and state.obs and sd < -self.pre_depth:
                self._tracks.pop(track_id, None)
            return None
        if state is None or (frame_index - state.last_frame) > self.max_gap_frames:
            state = _TrackLocal(track_id=track_id)
            self._tracks[track_id] = state
        if not state.obs:
            state.first_side = "pre" if sd < 0 else "post"
            if state.first_side == "post":
                state.status = "started_after_line_no_crossing_history"
        prev = state.obs[-1] if state.obs else None
        state.obs.append((int(frame_index), timestamp, (float(contact[0]), float(contact[1])), sd, s))
        state.last_frame = int(frame_index)
        if sd < 0:
            state.pre_count += 1
        if prev is None or not (prev[3] < 0.0 <= sd):
            return None
        return self._validate_crossing(state, prev, state.obs[-1])

    def _validate_crossing(self, state: _TrackLocal, prev: tuple, cur: tuple) -> CrossingCandidate | None:
        reasons: list[str] = []
        if state.first_side != "pre":
            reasons.append("started_after_line")
        if state.pre_count < self.min_pre_observations:
            reasons.append("insufficient_pre_line_history")
        first = state.obs[0]
        mx, my = cur[2][0] - first[2][0], cur[2][1] - first[2][1]
        mnorm = math.hypot(mx, my)
        step_along = (cur[2][0] - prev[2][0]) * self.travel[0] + (cur[2][1] - prev[2][1]) * self.travel[1]
        if mnorm < 6.0 or (mx * self.travel[0] + my * self.travel[1]) < 0.5 * mnorm or step_along <= 0:
            reasons.append("motion_not_in_allowed_direction")
        if not (-self.segment_margin <= cur[4] <= 1.0 + self.segment_margin):
            reasons.append("outside_stop_line_segment")
        if reasons:
            state.status = "rejected:" + ",".join(reasons)
            self.rejections.append({"track_id": state.track_id, "frame": cur[0], "reasons": reasons})
            return None
        sig, window = self.signal_at(cur[0])
        classification = {
            "red": CROSSING_RED,
            "yellow": CROSSING_YELLOW,
            "green": CROSSING_GREEN,
        }.get(sig, CROSSING_UNKNOWN_SIGNAL)
        # A window that contains GREEN just before the crossing frame is never promoted to RED.
        if classification == CROSSING_RED and "green" in window:
            classification = CROSSING_GREEN
        prev_sd, cur_sd = float(prev[3]), float(cur[3])
        denom = cur_sd - prev_sd
        frac = max(0.0, min(1.0, -prev_sd / denom)) if abs(denom) > 1e-9 else 0.5
        if prev[1] is not None and cur[1] is not None:
            interp_ts: float | None = float(prev[1]) + frac * (float(cur[1]) - float(prev[1]))
        else:
            interp_ts = cur[1]
        cand = CrossingCandidate(
            track_id=state.track_id,
            corridor_id=self.corridor_id,
            stop_line_id=self.stop_line_id,
            direction=self.direction,
            crossing_frame_index=int(cur[0]),
            crossing_timestamp=interp_ts,
            previous_contact=prev[2],
            current_contact=cur[2],
            previous_signed_distance=prev_sd,
            current_signed_distance=cur_sd,
            pre_observations=state.pre_count,
            signal_state_at_crossing=sig,
            signal_window_states=window,
            classification=classification,
            segment_param=float(cur[4]),
        )
        state.emitted = True
        state.status = "crossed"
        self.candidates[state.track_id] = cand
        return cand

    def status_of(self, track_id: int) -> str:
        st = self._tracks.get(int(track_id))
        return st.status if st is not None else "not_in_gate"

    def in_gate_track_ids(self) -> set[int]:
        return set(self._tracks)


class CrossingGateRegistry:
    """All crossing gates of one source (upload video or camera); one gate per approach."""

    def __init__(self, gates: Iterable[CrossingGate] = ()) -> None:
        self.gates: dict[str, CrossingGate] = {g.corridor_id: g for g in gates}

    def __bool__(self) -> bool:
        return bool(self.gates)

    @classmethod
    def from_spatial_model(cls, spatial_model: Any, frame_shape: Sequence[int]) -> "CrossingGateRegistry":
        gates: list[CrossingGate] = []
        if spatial_model is None or not getattr(spatial_model, "geometry_confirmed", False):
            return cls()
        for binding in getattr(spatial_model, "corridor_bindings", ()) or ():
            if not binding.enforcement_ready or binding.stop_line_endpoints is None or binding.allowed_direction is None:
                continue
            try:
                gates.append(
                    CrossingGate(
                        corridor_id=binding.corridor_id,
                        stop_line=binding.stop_line_endpoints,
                        direction=binding.allowed_direction,
                        frame_shape=frame_shape,
                        stop_line_id=binding.stop_line_id,
                        lane_polygon=binding.corridor_polygon,
                    )
                )
            except ValueError:
                continue
        return cls(gates)

    def observe_signal(self, frame_index: int, state: str) -> None:
        for gate in self.gates.values():
            gate.observe_signal(frame_index, state)

    def gate_for(self, corridor_id: str | None) -> CrossingGate | None:
        if corridor_id is None:
            return None
        return self.gates.get(str(corridor_id))

    def candidate_for(self, track_id: int, corridor_id: str | None = None) -> CrossingCandidate | None:
        if corridor_id is not None:
            gate = self.gates.get(str(corridor_id))
            return gate.candidates.get(int(track_id)) if gate else None
        for gate in self.gates.values():
            if int(track_id) in gate.candidates:
                return gate.candidates[int(track_id)]
        return None

    def forget(self, track_id: int) -> None:
        for gate in self.gates.values():
            gate.forget(track_id)

    def inherit_track(self, old_track_id: int, new_track_id: int) -> bool:
        carried = False
        for gate in self.gates.values():
            if gate.inherit_track(old_track_id, new_track_id):
                carried = True
        return carried

    def all_candidates(self) -> list[CrossingCandidate]:
        return [c for g in self.gates.values() for c in g.candidates.values()]
