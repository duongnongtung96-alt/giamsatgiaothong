"""Track-aware stop-line crossing and red-light event decisions.

The vehicle reference point is the bounding-box bottom-centre. This matches
VehicleZoneFilter's lane-membership point and represents the vehicle's road
contact/leading ground point more consistently than the box centre.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import hypot
from typing import Any, Sequence

from source.detection_types import Detection
from source.vehicle_zones import point_in_roi


_CARDINAL_VECTORS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    # Backward-compatible legacy alias.
    "reverse": (0.0, -1.0),
}


def _line_points(
    *,
    x1: float,
    y1: float | None,
    x2: float,
    y2: float | None,
    stop_y: float,
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Build the configured finite line segment, including legacy horizontal lines."""
    if y1 is None or y2 is None:
        y1 = y2 = float(stop_y)
    first = (float(x1), float(y1))
    second = (float(x2), float(y2))
    if hypot(second[0] - first[0], second[1] - first[1]) < 1e-6:
        return None
    return first, second


def _oriented_line_distance(
    point: tuple[float, float],
    first: tuple[float, float],
    second: tuple[float, float],
    direction: str,
) -> tuple[float, float] | None:
    """Return signed distance (negative before, positive after) and line projection.

    The sign is oriented by the configured travel direction, so horizontal,
    vertical and slanted stop lines all use the same crossing state machine.
    The line normal must have a meaningful component along the travel vector;
    a line parallel to traffic is not a valid stop line for that direction.
    """
    expected = _CARDINAL_VECTORS.get(str(direction).lower())
    if expected is None:
        return None

    dx = second[0] - first[0]
    dy = second[1] - first[1]
    length = hypot(dx, dy)
    if length < 1e-6:
        return None

    # Unit normal obtained by rotating the line direction counter-clockwise.
    normal_x = -dy / length
    normal_y = dx / length
    alignment = expected[0] * normal_x + expected[1] * normal_y
    if abs(alignment) < 0.10:
        return None

    raw_distance = (point[0] - first[0]) * normal_x + (point[1] - first[1]) * normal_y
    oriented_distance = raw_distance if alignment > 0 else -raw_distance

    length_squared = dx * dx + dy * dy
    projection = (
        (point[0] - first[0]) * dx + (point[1] - first[1]) * dy
    ) / length_squared
    return oriented_distance, projection


@dataclass(slots=True)
class StopLineConfig:
    stop_line_ratio: float = 0.74
    stop_line_x1: int = 0
    stop_line_x2: int = 0
    stop_line_y1: int | None = None
    stop_line_y2: int | None = None
    direction: str = "down"
    hysteresis_px: int = 8
    enabled: bool = True

    def y_for_height(self, height: int) -> int:
        return int(max(0.05, min(0.95, self.stop_line_ratio)) * height)

    def y_for_x(self, x: float, height: int) -> float:
        """Legacy helper retained for callers that render a y value at x."""
        if self.stop_line_y1 is None or self.stop_line_y2 is None or self.stop_line_x2 == self.stop_line_x1:
            return float(self.y_for_height(height))
        ratio = (x - self.stop_line_x1) / float(self.stop_line_x2 - self.stop_line_x1)
        return float(self.stop_line_y1 + ratio * (self.stop_line_y2 - self.stop_line_y1))

    def line_points(self, height: int) -> tuple[tuple[float, float], tuple[float, float]] | None:
        return _line_points(
            x1=self.stop_line_x1,
            y1=self.stop_line_y1,
            x2=self.stop_line_x2,
            y2=self.stop_line_y2,
            stop_y=self.y_for_height(height),
        )

    def oriented_distance(
        self,
        point: tuple[float, float],
        frame_height: int,
    ) -> tuple[float, float] | None:
        line = self.line_points(frame_height)
        if line is None:
            return None
        return _oriented_line_distance(point, line[0], line[1], self.direction)


def evaluate_violation_event(
    signal_state: str,
    crossed_stop_line: bool,
    already_recorded: bool,
    track_is_stable: bool,
) -> bool:
    if not crossed_stop_line or already_recorded or not track_is_stable:
        return False
    return signal_state == "red"


def crossed_stop_line(
    previous_center: tuple[float, float] | None,
    current_center: tuple[float, float],
    *,
    stop_y: int,
    x1: int,
    x2: int,
    direction: str = "down",
    hysteresis_px: int = 8,
    y1: int | None = None,
    y2: int | None = None,
) -> bool:
    """Detect a finite directional crossing for horizontal, vertical or slanted lines."""
    if previous_center is None:
        return False
    line = _line_points(x1=x1, y1=y1, x2=x2, y2=y2, stop_y=stop_y)
    if line is None:
        return False
    previous = _oriented_line_distance(previous_center, line[0], line[1], direction)
    current = _oriented_line_distance(current_center, line[0], line[1], direction)
    if previous is None or current is None:
        return False
    previous_distance, _ = previous
    current_distance, _ = current
    margin = max(0.0, float(hysteresis_px))
    if not (previous_distance < -margin and current_distance >= margin):
        return False

    denominator = current_distance - previous_distance
    fraction = -previous_distance / denominator if abs(denominator) > 1e-9 else 0.5
    fraction = max(0.0, min(1.0, fraction))
    crossing_point = (
        previous_center[0] + fraction * (current_center[0] - previous_center[0]),
        previous_center[1] + fraction * (current_center[1] - previous_center[1]),
    )
    crossing_projection = _oriented_line_distance(crossing_point, line[0], line[1], direction)
    return bool(crossing_projection is not None and -1e-6 <= crossing_projection[1] <= 1.000001)


class ViolationEngine:
    """Per-video state machine; never share this object between jobs."""

    def __init__(self, stop_line: StopLineConfig | None = None) -> None:
        self.stop_line = stop_line or StopLineConfig()
        self.history: dict[int, dict[str, Any]] = {}
        self.recorded_journeys: set[int] = set()
        self.journey_to_track: dict[int, int] = {}
        self.signal_timeline: dict[int, str] = {}

    def reset(self) -> None:
        self.history.clear()
        self.recorded_journeys.clear()
        self.journey_to_track.clear()
        self.signal_timeline.clear()

    def observe_signal(self, frame_index: int | None, signal_state: str) -> None:
        """Record smoothed traffic-light state per frame for gap-crossing verification."""
        if frame_index is None:
            return
        normalized = signal_state if signal_state in {"red", "green", "yellow"} else "unknown"
        idx = int(frame_index)
        self.signal_timeline[idx] = normalized
        if len(self.signal_timeline) > 120:
            cutoff = idx - 120
            for old_idx in [k for k in self.signal_timeline if k < cutoff]:
                self.signal_timeline.pop(old_idx, None)

    def _signal_consistent_across_gap(
        self,
        previous_frame_index: int | None,
        current_frame_index: int | None,
        expected_signal: str,
    ) -> bool:
        if expected_signal not in {"red", "green", "yellow"}:
            return False
        if previous_frame_index is None or current_frame_index is None:
            return True
        if current_frame_index - previous_frame_index <= 1:
            return True
        intervening = [
            state
            for f_idx, state in self.signal_timeline.items()
            if previous_frame_index <= f_idx <= current_frame_index
        ]
        # If intermediate frames were observed in the timeline, EVERY observed frame
        # across the gap must agree with expected_signal (zero conflict / zero unknown dip).
        if intervening and any(state != expected_signal for state in intervening):
            return False
        return True

    def forget_track(self, track_id: int) -> None:
        """Drop a track after it leaves the configured monitoring lane."""
        self.history.pop(track_id, None)

    def prune_stale(self, frame_index: int, *, max_missing_frames: int = 30) -> int:
        """Release crossing state after a track has been absent for a while."""
        stale = [
            track_id
            for track_id, state in self.history.items()
            if state.get("frame_index") is not None
            and frame_index - int(state["frame_index"]) > max_missing_frames
        ]
        for track_id in stale:
            self.history.pop(track_id, None)
        return len(stale)

    def evaluate(
        self,
        detection: Detection,
        *,
        signal_state: str,
        frame_shape: tuple[int, ...],
        journey_id: int | None = None,
        direction_allowed: bool = True,
        direction_status: str | None = None,
        post_line_violation_region: Sequence[int] | None = None,
    ) -> bool:
        if not self.stop_line.enabled or detection.track_id is None or detection.track_id <= 0:
            return False

        x1, _y1, x2, y2 = detection.bbox
        # Use the same road-contact reference point as VehicleZoneFilter.
        anchor = ((x1 + x2) / 2.0, float(y2))
        current_measurement = self.stop_line.oriented_distance(anchor, int(frame_shape[0]))
        if current_measurement is None:
            return False
        distance, projection = current_measurement

        previous = self.history.get(detection.track_id)
        reassociated_from_track_id: int | None = None
        if previous is None and journey_id is not None:
            previous_track_id = self.journey_to_track.get(journey_id)
            if previous_track_id is not None and previous_track_id != detection.track_id:
                carried = self.history.get(previous_track_id)
                if carried is not None:
                    previous = dict(carried)
                    reassociated_from_track_id = previous_track_id
        if previous and detection.timestamp is not None and previous.get("timestamp") is not None:
            gap = detection.timestamp - previous["timestamp"]
            if gap <= 0 or gap > 1.0:
                previous = None  # Never infer crossing across a temporal discontinuity.

        margin = max(1.0, float(self.stop_line.hysteresis_px))
        # A little projection tolerance allows the anchor to move around the
        # endpoints, while the interpolated physical crossing must hit the line.
        near_segment = -0.10 <= projection <= 1.10
        armed = bool(previous and previous.get("armed")) or (near_segment and distance < -margin)
        consumed = bool(previous and previous.get("crossing_consumed"))
        crossing_detected = bool(previous and previous.get("crossing_detected"))
        crossing_signal = previous.get("crossing_signal") if previous else None
        crossing_timestamp = previous.get("crossing_timestamp") if previous else None
        crossing_frame_index = previous.get("crossing_frame_index") if previous else None
        crossing_fraction = previous.get("crossing_fraction") if previous else None
        crossing_point_saved = previous.get("crossing_point") if previous else None
        crossing_interpolated = bool(previous and previous.get("crossing_interpolated"))
        crossing_gap_frames = int(previous.get("crossing_gap_frames", 1)) if previous else 1

        if previous and armed and not consumed and not crossing_detected:
            previous_distance = float(previous["distance"])
            if previous_distance < 0.0 <= distance:
                denominator = distance - previous_distance
                fraction = -previous_distance / denominator if abs(denominator) > 1e-9 else 0.5
                fraction = max(0.0, min(1.0, fraction))
                previous_anchor = previous["anchor"]
                crossing_point = (
                    previous_anchor[0] + fraction * (anchor[0] - previous_anchor[0]),
                    previous_anchor[1] + fraction * (anchor[1] - previous_anchor[1]),
                )
                crossing_measurement = self.stop_line.oriented_distance(crossing_point, int(frame_shape[0]))
                crossing_projection = crossing_measurement[1] if crossing_measurement else None
                hits_segment = bool(crossing_projection is not None and -1e-6 <= crossing_projection <= 1.000001)
                # Task 14D Blocker B: Wide foreground vehicle (bw >= 120px) straddling the stop-line
                # endpoint: if its center projection is within 5% of the endpoint AND an inner wheel
                # contact point (25% or 75% across bbox width) projects strictly onto [0, 1], accept crossing.
                if not hits_segment and crossing_projection is not None and -0.05 <= crossing_projection <= 1.05:
                    bw = float(x2 - x1)
                    if bw >= 120.0:
                        for qx in (float(x1) + 0.25 * bw, float(x1) + 0.75 * bw):
                            qm = self.stop_line.oriented_distance((qx, float(crossing_point[1])), int(frame_shape[0]))
                            if qm is not None and 0.0 <= qm[1] <= 1.0:
                                hits_segment = True
                                break
                if hits_segment:
                    crossing_detected = True
                    crossing_point_saved = crossing_point
                    previous_signal = str(previous.get("last_signal_state") or "unknown")
                    current_signal = str(signal_state or "unknown")
                    prev_frame_idx = previous.get("frame_index")
                    curr_frame_idx = detection.frame_index
                    gap_frames = (
                        int(curr_frame_idx) - int(prev_frame_idx)
                        if prev_frame_idx is not None and curr_frame_idx is not None
                        else 1
                    )
                    gap_signal_ok = self._signal_consistent_across_gap(prev_frame_idx, curr_frame_idx, current_signal)
                    # The signal must agree on both bracketing observations AND across any
                    # intervening timeline observations during a short detection gap.
                    crossing_signal = (
                        current_signal
                        if current_signal in {"red", "green", "yellow"}
                        and current_signal == previous_signal
                        and gap_signal_ok
                        else "unknown"
                    )
                    previous_timestamp = previous.get("timestamp")
                    if previous_timestamp is not None and detection.timestamp is not None:
                        crossing_timestamp = float(previous_timestamp) + fraction * (
                            float(detection.timestamp) - float(previous_timestamp)
                        )
                    else:
                        crossing_timestamp = detection.timestamp
                    crossing_frame_index = detection.frame_index
                    crossing_fraction = fraction
                    crossing_gap_frames = max(1, gap_frames)
                    crossing_interpolated = crossing_gap_frames > 1

        # If the road-contact anchor returns to the approach side before the
        # hysteresis confirmation, cancel this attempt. A later crossing is a
        # new physical attempt and must sample its own signal state.
        if crossing_detected and not consumed and distance < 0.0:
            crossing_detected = False
            crossing_signal = None
            crossing_timestamp = None
            crossing_frame_index = None
            crossing_fraction = None
            crossing_point_saved = None
            crossing_interpolated = False
            crossing_gap_frames = 1

        # Task 14A Zone 3 check: when a corridor's small post_line_violation_region is provided,
        # require that the post-crossing anchor (or immediate post-crossing trajectory point)
        # lies strictly inside that corridor's post_line_violation_region (blocks opposing lane /
        # far-side vehicles at the same y while keeping fast single-step crossings inside the lane).
        in_post_line_region = True
        if post_line_violation_region is not None and len(post_line_violation_region) >= 4:
            in_post_line_region = bool(point_in_roi(post_line_violation_region, anchor[0], anchor[1]))
            if not in_post_line_region and crossing_point_saved is not None and distance >= margin:
                # Check immediate post-crossing sample along the crossing->anchor segment (25% past line)
                # so a fast vehicle that crosses cleanly from before-line to warning-zone in one frame
                # is still verified as traversing this corridor's Zone 3 polygon.
                probe_pt = (
                    float(crossing_point_saved[0]) + 0.25 * (anchor[0] - float(crossing_point_saved[0])),
                    float(crossing_point_saved[1]) + 0.25 * (anchor[1] - float(crossing_point_saved[1])),
                )
                in_post_line_region = bool(point_in_roi(post_line_violation_region, probe_pt[0], probe_pt[1]))

        crossed = bool(crossing_detected and not consumed and distance >= margin and in_post_line_region)
        seen_frames = int(previous.get("seen_frames", 0)) + 1 if previous else 1
        track_stable = seen_frames >= 2
        already_recorded = bool(
            (previous and previous.get("recorded"))
            or (journey_id is not None and journey_id in self.recorded_journeys)
        )
        # Separate traffic-light observation from vehicle direction readiness:
        # direction_pending preserves real bracketing signal states (red/yellow/green)
        # while strictly preventing violation emission until direction_allowed is True.
        # If direction is still pending on the crossing frame, defer consumption while
        # keeping crossing_signal and crossing_timestamp frozen at the crossing moment.
        defer_for_pending = bool(
            crossed and not direction_allowed and direction_status == "direction_pending"
        )
        should_record = bool(direction_allowed) and evaluate_violation_event(
            crossing_signal or "unknown",
            crossed,
            already_recorded,
            track_is_stable=track_stable,
        )

        if crossed:
            if defer_for_pending:
                track_state = "crossing_pending_direction"
                event_state = "CROSSED_STOP_LINE"
            else:
                track_state = "event_created" if should_record else "crossing_resolved_without_violation"
                if should_record or already_recorded:
                    event_state = "VIOLATION_CONFIRMED"
                elif (crossing_signal or "unknown") in {"green", "yellow"} and direction_allowed:
                    event_state = "NOT_VIOLATION"
                else:
                    event_state = "NEEDS_REVIEW"
        elif already_recorded:
            track_state = "after_line"
            event_state = "VIOLATION_CONFIRMED"
        elif distance < -25.0:
            track_state = "approaching" if seen_frames < 2 else "before_line"
            event_state = "TRACKED" if seen_frames < 2 else "APPROACHING_STOP_LINE"
        elif distance < 0.0:
            track_state = "approaching" if seen_frames < 2 else "before_line"
            event_state = "NEAR_STOP_LINE"
        else:
            track_state = "after_line"
            event_state = "NOT_VIOLATION"

        crossing_resolved = bool(crossed and not defer_for_pending)
        self.history[detection.track_id] = {
            "anchor": anchor,
            "center": anchor,
            "recorded": already_recorded or should_record,
            "vehicle_journey_id": journey_id,
            "last_signal_state": signal_state if signal_state in {"red", "green", "yellow"} else "unknown",
            "direction_allowed": bool(direction_allowed),
            "direction_status": direction_status,
            "seen_frames": seen_frames,
            "track_stable": track_stable,
            "state": track_state,
            "event_state": event_state,
            "armed": armed and not consumed,
            "distance": distance,
            "crossing_signal": crossing_signal,
            "crossing_timestamp": crossing_timestamp,
            "crossing_frame_index": crossing_frame_index,
            "crossing_fraction": crossing_fraction,
            "crossing_point": crossing_point_saved,
            "in_post_line_violation_region": in_post_line_region,
            "crossing_interpolated": crossing_interpolated,
            "crossing_gap_frames": crossing_gap_frames,
            "crossing_timestamp_basis": (
                "interpolated_across_gap" if crossing_interpolated else "interpolated_adjacent_frames"
            ),
            "reassociated_from_track_id": reassociated_from_track_id,
            "crossing_detected": crossing_detected,
            # A physically crossed line is consumed once direction readiness resolves,
            # whether it was RED, GREEN or UNKNOWN. Later signal changes cannot
            # retroactively alter the decision because crossing_signal is frozen.
            "crossing_consumed": consumed or crossing_resolved,
            "timestamp": detection.timestamp,
            "frame_index": detection.frame_index,
            "confirmation_timestamp": detection.timestamp if crossing_resolved else None,
            "confirmation_frame_index": detection.frame_index if crossing_resolved else None,
        }
        if journey_id is not None:
            self.journey_to_track[journey_id] = detection.track_id
            if should_record:
                self.recorded_journeys.add(journey_id)
        return should_record

    def get_track_event_state(self, track_id: int) -> str:
        """Return canonical Task 30 Event State Machine status for a track."""
        entry = self.history.get(track_id)
        return str(entry.get("event_state", "TRACKED")) if entry else "UNKNOWN"

    def export_event_traces(self) -> list[dict[str, Any]]:
        """Export per-track finite stop-line crossing and state-machine trace."""
        traces: list[dict[str, Any]] = []
        for tid, st in sorted(self.history.items()):
            traces.append({
                "track_id": int(tid),
                "event_state": st.get("event_state", "TRACKED"),
                "legacy_state": st.get("state"),
                "signed_distance_px": round(float(st.get("distance", 0.0)), 2),
                "seen_frames": int(st.get("seen_frames", 0)),
                "direction_allowed": bool(st.get("direction_allowed", False)),
                "crossing_detected": bool(st.get("crossing_detected", False)),
                "crossing_frame_index": st.get("crossing_frame_index"),
                "crossing_timestamp": st.get("crossing_timestamp"),
                "crossing_signal": st.get("crossing_signal"),
                "recorded": bool(st.get("recorded", False)),
            })
        return traces


class SignalStateSmoother:
    """Confidence-aware temporal signal smoother with hysteresis and bounded dropout hold.

    Default ``max_hold_frames=0`` preserves strict immediate-unknown behavior on missing frames
    for backwards compatibility, while ``max_hold_frames > 0`` bridges brief detection dropouts
    without ever holding a stale state across an active color change or past the hold limit.
    """

    def __init__(
        self,
        window_size: int = 3,
        minimum_votes: int = 2,
        *,
        max_hold_frames: int = 0,
        min_switch_confidence: float = 0.25,
    ) -> None:
        self.states: deque[str] = deque(maxlen=max(1, window_size))
        self.confidences: deque[float] = deque(maxlen=max(1, window_size))
        self.minimum_votes = max(1, minimum_votes)
        self.max_hold_frames = max(0, int(max_hold_frames))
        self.min_switch_confidence = float(min_switch_confidence)
        self.last_confirmed_state: str = "unknown"
        self.missing_frames: int = 0

    def reset(self) -> None:
        self.states.clear()
        self.confidences.clear()
        self.last_confirmed_state = "unknown"
        self.missing_frames = 0

    def update(self, state: str, confidence: float = 1.0) -> str:
        if state not in {"red", "yellow", "green"}:
            self.missing_frames += 1
            if self.max_hold_frames > 0 and self.last_confirmed_state in {"red", "yellow", "green"} and self.missing_frames <= self.max_hold_frames:
                return self.last_confirmed_state
            self.states.clear()
            self.confidences.clear()
            self.last_confirmed_state = "unknown"
            return "unknown"

        self.missing_frames = 0
        conf = max(0.0, min(1.0, float(confidence)))
        # Never leak stale evidence from an old color when a new color starts appearing:
        # keep sliding window, require minimum_votes and confidence agreement for switch.
        self.states.append(state)
        self.confidences.append(conf)
        counts = {candidate: 0 for candidate in ("red", "yellow", "green")}
        scores = {candidate: 0.0 for candidate in ("red", "yellow", "green")}
        for s_item, c_item in zip(self.states, self.confidences):
            counts[s_item] += 1
            scores[s_item] += c_item

        # Fast-confirm genuine state transition when the most recent `minimum_votes` consecutive
        # frames all agree on the incoming `state` with sufficient confidence, pruning stale old votes.
        if len(self.states) >= self.minimum_votes:
            recent_states = list(self.states)[-self.minimum_votes:]
            recent_confs = list(self.confidences)[-self.minimum_votes:]
            if all(s_item == state for s_item in recent_states) and sum(recent_confs) >= self.min_switch_confidence:
                self.states = deque(recent_states, maxlen=self.states.maxlen)
                self.confidences = deque(recent_confs, maxlen=self.confidences.maxlen)
                self.last_confirmed_state = state
                return state

        # Current state must be the leading state by vote count (tie-broken by cumulative confidence)
        # and meet minimum_votes + confidence floor.
        best_state = max(("red", "yellow", "green"), key=lambda k: (counts[k], scores[k]))
        if best_state == state and counts[best_state] >= self.minimum_votes and scores[best_state] >= self.min_switch_confidence:
            self.last_confirmed_state = best_state
            return best_state
        # On a real color change (different from last_confirmed_state), never emit stale old color!
        if self.last_confirmed_state in {"red", "yellow", "green"} and state != self.last_confirmed_state:
            self.last_confirmed_state = "unknown"
        return "unknown"


class SignalTrack:
    """Independent per-signal-group state tracker with EMA bbox stabilization and timeline intervals."""

    def __init__(
        self,
        signal_id: str,
        approach_id: str = "MAIN",
        *,
        window_size: int = 5,
        minimum_votes: int = 2,
        max_hold_frames: int = 4,
        bbox_ema_alpha: float = 0.30,
    ) -> None:
        self.signal_id = signal_id
        self.approach_id = approach_id
        self.smoother = SignalStateSmoother(
            window_size=window_size,
            minimum_votes=minimum_votes,
            max_hold_frames=max_hold_frames,
        )
        self.interval_tracker = SignalIntervalTracker()
        self.bbox_ema_alpha = float(bbox_ema_alpha)
        self.stable_bbox: tuple[float, float, float, float] | None = None
        self.current_state: str = "unknown"
        self.last_timestamp: float = 0.0
        self.flicker_count: int = 0
        self._recent_states: deque[str] = deque(maxlen=3)

    def update(
        self,
        raw_state: str,
        confidence: float,
        timestamp: float,
        bbox: tuple[float, float, float, float] | None = None,
    ) -> tuple[str, tuple[float, float, float, float] | None]:
        stable_state = self.smoother.update(raw_state, confidence=confidence)
        self.interval_tracker.update(stable_state, timestamp)
        self.current_state = stable_state
        self.last_timestamp = float(timestamp)
        if bbox is not None:
            if self.stable_bbox is None:
                self.stable_bbox = tuple(float(v) for v in bbox)
            else:
                a = self.bbox_ema_alpha
                self.stable_bbox = tuple(
                    a * float(new_v) + (1.0 - a) * float(old_v)
                    for new_v, old_v in zip(bbox, self.stable_bbox)
                )
        self._recent_states.append(stable_state)
        if len(self._recent_states) == 3 and self._recent_states[0] == self._recent_states[2] and self._recent_states[1] != self._recent_states[0]:
            self.flicker_count += 1
        return stable_state, self.stable_bbox

    def close(self, timestamp: float) -> list[dict[str, Any]]:
        return self.interval_tracker.close(timestamp)


class SignalIntervalTracker:
    """Track temporal signal intervals using timestamped smoothed states."""

    def __init__(self) -> None:
        self.intervals: list[dict[str, Any]] = []
        self.current_state = "unknown"
        self.current_start: float | None = None

    def update(self, state: str, timestamp: float) -> dict[str, Any]:
        state = state if state in {"red", "yellow", "green", "unknown"} else "unknown"
        if self.current_start is None:
            self.current_state = state
            self.current_start = timestamp
            return {"state": self.current_state, "start": self.current_start, "end": timestamp}
        if state != self.current_state:
            if self.current_start is not None:
                self.intervals.append({
                    "state": self.current_state,
                    "start": self.current_start,
                    "end": timestamp,
                })
            self.current_state = state
            self.current_start = timestamp
        return {
            "state": self.current_state,
            "start": self.current_start,
            "end": timestamp,
        }

    def close(self, timestamp: float) -> list[dict[str, Any]]:
        if self.current_start is not None:
            self.intervals.append({
                "state": self.current_state,
                "start": self.current_start,
                "end": timestamp,
            })
            self.current_start = None
        return list(self.intervals)
