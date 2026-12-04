"""Live camera geometry configuration persistence, validation, and safe runtime loading.

Intentionally isolated from uploaded-video AutoGeometry (`MediaAnalysisContext` /
`UPLOAD_JOB_CONTEXTS`). Uses the existing `camera_zones` SQLite table without
altering production database schema.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import math
import re
import threading
import time
import uuid
from typing import Any, Callable

from source.track_ledger import VehicleTrackLedger
from source.vehicle_zones import (
    DetectionFilter,
    PreTrackByteTracker,
    VehicleZoneFilter,
)
from source.violation_engine import (
    SignalStateSmoother,
    StopLineConfig,
    ViolationEngine,
)

DEFAULT_STOP_LINE_RATIO = 0.74

LOGGER = logging.getLogger(__name__)

CAMERA_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
RESERVED_CAMERA_IDS = frozenset({"PUBLIC-UPLOAD"})
VALID_DIRECTIONS = frozenset({"up", "down", "left", "right"})


def validate_camera_id(camera_id: Any) -> str:
    """Validate and normalize a live camera identifier."""
    cleaned = str(camera_id or "").strip()
    if not cleaned or not CAMERA_ID_PATTERN.fullmatch(cleaned):
        raise ValueError("Mã camera không hợp lệ (chỉ gồm chữ, số, '_', '.', '-', dài 1–64 ký tự).")
    if cleaned.upper() in RESERVED_CAMERA_IDS:
        raise ValueError(f"Mã camera '{cleaned}' là tên dành riêng cho luồng upload công khai.")
    return cleaned


def _parse_finite_float(value: Any, field_name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field_name} phải là số hữu hạn hợp lệ.")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} phải là số hữu hạn hợp lệ.") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{field_name} không được là NaN hoặc Infinity.")
    return parsed


def _parse_finite_int(value: Any, field_name: str) -> int:
    parsed = _parse_finite_float(value, field_name)
    return int(round(parsed))


def _segments_properly_intersect(
    a1: tuple[int, int],
    a2: tuple[int, int],
    b1: tuple[int, int],
    b2: tuple[int, int],
) -> bool:
    """Return True if two non-adjacent polygon edges properly cross each other."""
    def _orient(p: tuple[int, int], q: tuple[int, int], r: tuple[int, int]) -> int:
        val = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        if val > 0:
            return 1
        if val < 0:
            return -1
        return 0

    o1 = _orient(a1, a2, b1)
    o2 = _orient(a1, a2, b2)
    o3 = _orient(b1, b2, a1)
    o4 = _orient(b1, b2, a2)
    return (o1 * o2 < 0) and (o3 * o4 < 0)


def _validate_polygon_points(points: list[tuple[int, int]], field_name: str) -> None:
    if len(points) < 3 or len(set(points)) < 3:
        raise ValueError(f"{field_name} cần ít nhất ba đỉnh khác nhau.")
    n = len(points)
    area_twice = abs(
        sum(
            points[i][0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * points[i][1]
            for i in range(n)
        )
    )
    if area_twice == 0:
        raise ValueError(f"{field_name} bị suy biến (diện tích bằng 0).")
    if n >= 4:
        for i in range(n):
            a1, a2 = points[i], points[(i + 1) % n]
            for j in range(i + 2, n):
                if i == 0 and j == n - 1:
                    continue
                b1, b2 = points[j], points[(j + 1) % n]
                if _segments_properly_intersect(a1, a2, b1, b2):
                    raise ValueError(f"{field_name} tự cắt nhau (self-intersecting polygon).")


def _validate_box(
    raw: Any,
    field_name: str,
    reference_width: int,
    reference_height: int,
) -> list[int]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ValueError(f"{field_name} phải có dạng [x1, y1, x2, y2].")
    coords = [_parse_finite_int(value, f"{field_name}[{idx}]") for idx, value in enumerate(raw)]
    if not (0 <= coords[0] < coords[2] <= reference_width and 0 <= coords[1] < coords[3] <= reference_height):
        raise ValueError(f"{field_name} phải nằm trong frame tham chiếu và có diện tích dương.")
    return coords


def validate_camera_geometry_payload(
    camera_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Validate a camera geometry configuration payload strictly before DB persistence.

    Rejects NaN/Infinity, booleans, degenerate/self-intersecting polygons,
    out-of-bounds coordinates, invalid stop-line format, invalid directions,
    and stop-lines parallel to traffic direction.
    """
    if not isinstance(payload, dict):
        raise ValueError("Payload cấu hình camera phải là JSON object.")
    cleaned_camera_id = validate_camera_id(camera_id)

    ref_w_raw = payload.get("reference_width")
    ref_h_raw = payload.get("reference_height")
    if ref_w_raw is None or ref_h_raw is None:
        raise ValueError("Cần frame tham chiếu có chiều rộng và chiều cao.")
    reference_width = _parse_finite_int(ref_w_raw, "reference_width")
    reference_height = _parse_finite_int(ref_h_raw, "reference_height")
    if reference_width <= 0 or reference_height <= 0:
        raise ValueError("Cần frame tham chiếu có chiều rộng và chiều cao dương.")

    ratio_raw = payload.get("stop_line_ratio")
    if ratio_raw is None:
        stop_line_ratio = DEFAULT_STOP_LINE_RATIO
    else:
        ratio_parsed = _parse_finite_float(ratio_raw, "stop_line_ratio")
        if not (0.0 < ratio_parsed < 1.0):
            raise ValueError("stop_line_ratio phải nằm trong khoảng (0, 1).")
        stop_line_ratio = max(0.05, min(0.95, ratio_parsed))

    # Support either explicit `stop_line: [x1, y1, x2, y2]` or `stop_line_x1/y1/x2/y2`.
    stop_line_raw = payload.get("stop_line")
    if stop_line_raw is not None:
        if not isinstance(stop_line_raw, (list, tuple)) or len(stop_line_raw) != 4:
            raise ValueError("stop_line phải có dạng [x1, y1, x2, y2].")
        x1 = _parse_finite_int(stop_line_raw[0], "stop_line[0]")
        y1 = _parse_finite_int(stop_line_raw[1], "stop_line[1]")
        x2 = _parse_finite_int(stop_line_raw[2], "stop_line[2]")
        y2 = _parse_finite_int(stop_line_raw[3], "stop_line[3]")
        if math.hypot(x2 - x1, y2 - y1) < 5.0:
            raise ValueError("Vạch dừng stop_line cần có độ dài tối thiểu 5 pixel.")
        stop_line_ratio = max(0.05, min(0.95, ((y1 + y2) / 2.0) / reference_height))
    else:
        x1_raw = payload.get("stop_line_x1", 0)
        x2_raw = payload.get("stop_line_x2", 0)
        x1 = _parse_finite_int(x1_raw, "stop_line_x1")
        x2 = _parse_finite_int(x2_raw, "stop_line_x2")
        fallback_y = int(round(stop_line_ratio * reference_height))
        y1_raw = payload.get("stop_line_y1")
        y2_raw = payload.get("stop_line_y2")
        y1 = _parse_finite_int(y1_raw, "stop_line_y1") if y1_raw is not None else fallback_y
        y2 = _parse_finite_int(y2_raw, "stop_line_y2") if y2_raw is not None else fallback_y

    if (
        any(value < 0 or value > reference_width for value in (x1, x2))
        or any(value < 0 or value > reference_height for value in (y1, y2))
    ):
        raise ValueError("Vạch dừng nằm ngoài frame tham chiếu.")

    line_length = math.hypot(x2 - x1, y2 - y1)
    has_stop_line = line_length >= 5.0

    direction_raw = payload.get("direction")
    direction = "down" if direction_raw is None else str(direction_raw).strip().lower()
    if direction == "straight":
        direction = "down"
    if direction not in VALID_DIRECTIONS:
        raise ValueError("Chiều crossing qua vạch dừng phải là up, down, left hoặc right.")

    allowed_direction_raw = payload.get("allowed_direction")
    allowed_direction: str | None = None
    if allowed_direction_raw is not None:
        allowed_direction = str(allowed_direction_raw).strip().lower()
        if allowed_direction not in VALID_DIRECTIONS:
            raise ValueError("allowed_direction phải là up, down, left hoặc right.")

    signal_roi_raw = payload.get("signal_roi")
    signal_roi = (
        _validate_box(signal_roi_raw, "ROI đèn", reference_width, reference_height)
        if signal_roi_raw is not None
        else None
    )

    vehicle_roi_raw = payload.get("vehicle_detection_roi")
    if vehicle_roi_raw is None and "road_roi" in payload:
        vehicle_roi_raw = payload.get("road_roi")
    vehicle_detection_roi = (
        _validate_box(vehicle_roi_raw, "Vehicle Detection ROI", reference_width, reference_height)
        if vehicle_roi_raw is not None
        else None
    )

    lane_roi_raw = payload.get("lane_roi")
    lane_roi: list[int] | None = None
    if lane_roi_raw is not None:
        if not isinstance(lane_roi_raw, (list, tuple)) or len(lane_roi_raw) < 4 or len(lane_roi_raw) % 2:
            raise ValueError("ROI làn cần ít nhất 2 điểm tọa độ (hoặc đa giác >= 3 đỉnh).")
        lane_roi = [_parse_finite_int(value, f"lane_roi[{idx}]") for idx, value in enumerate(lane_roi_raw)]
        if (
            any(value < 0 or value > reference_width for value in lane_roi[::2])
            or any(value < 0 or value > reference_height for value in lane_roi[1::2])
        ):
            raise ValueError("ROI làn phải nằm trong frame tham chiếu.")
        if len(lane_roi) == 4:
            if lane_roi[0] >= lane_roi[2] or lane_roi[1] >= lane_roi[3]:
                raise ValueError("ROI làn hình chữ nhật phải có chiều rộng và chiều cao dương.")
        else:
            points = list(zip(lane_roi[::2], lane_roi[1::2]))
            _validate_polygon_points(points, "ROI làn")

    direction_vector_raw = payload.get("direction_vector")
    direction_vector: list[int] | None = None
    if direction_vector_raw is not None:
        if not isinstance(direction_vector_raw, (list, tuple)) or len(direction_vector_raw) != 4:
            raise ValueError("Vector hướng cần có hai điểm [x1, y1, x2, y2].")
        direction_vector = [
            _parse_finite_int(value, f"direction_vector[{idx}]")
            for idx, value in enumerate(direction_vector_raw)
        ]
        if (
            any(value < 0 or value > reference_width for value in direction_vector[::2])
            or any(value < 0 or value > reference_height for value in direction_vector[1::2])
        ):
            raise ValueError("Vector hướng phải nằm trong frame tham chiếu.")
        dx = direction_vector[2] - direction_vector[0]
        dy = direction_vector[3] - direction_vector[1]
        if math.hypot(dx, dy) < 5.0:
            raise ValueError("Vector hướng xe quá ngắn.")
        # Preserve existing contract: drawn direction vector determines canonical allowed_direction.
        allowed_direction = (
            ("right" if dx > 0 else "left")
            if abs(dx) >= abs(dy)
            else ("down" if dy > 0 else "up")
        )

    if allowed_direction is not None:
        direction = allowed_direction
        if has_stop_line:
            stop_config = StopLineConfig(
                stop_line_ratio=stop_line_ratio,
                stop_line_x1=x1,
                stop_line_x2=x2,
                stop_line_y1=y1,
                stop_line_y2=y2,
                direction=direction,
                enabled=True,
            )
            midpoint = ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
            if stop_config.oriented_distance(midpoint, reference_height) is None:
                raise ValueError("Vạch dừng gần song song với hướng xe; hãy vẽ vạch cắt ngang làn.")

    stop_line_configured = bool(has_stop_line and signal_roi and lane_roi and allowed_direction)
    location = str(payload.get("location") or "").strip()

    return {
        "camera_id": cleaned_camera_id,
        "stop_line_ratio": stop_line_ratio,
        "stop_line_x1": x1,
        "stop_line_x2": x2,
        "stop_line_y1": y1 if has_stop_line else None,
        "stop_line_y2": y2 if has_stop_line else None,
        "stop_line_configured": stop_line_configured,
        "direction": direction,
        "allowed_direction": allowed_direction,
        "location": location,
        "signal_roi": signal_roi,
        "vehicle_detection_roi": vehicle_detection_roi,
        "lane_roi": lane_roi,
        "direction_vector": direction_vector,
        "reference_width": reference_width,
        "reference_height": reference_height,
    }


def _compute_geometry_metadata(
    *,
    exists: bool,
    stop_line_configured: bool,
    has_stop_line: bool,
    vehicle_detection_roi: list[int] | None,
    lane_roi: list[int] | None,
    signal_roi: list[int] | None,
    allowed_direction: str | None,
) -> tuple[str, dict[str, float]]:
    if not exists:
        status = "UNCONFIGURED"
    elif stop_line_configured:
        status = "CONFIRMED"
    else:
        status = "INCOMPLETE"

    confidence = {
        "vehicle_detection_roi": 1.0 if vehicle_detection_roi is not None else 0.0,
        "lane_roi": 1.0 if lane_roi is not None else 0.0,
        "signal_roi": 1.0 if signal_roi is not None else 0.0,
        "stop_line": 1.0 if has_stop_line else 0.0,
        "allowed_direction": 1.0 if allowed_direction in VALID_DIRECTIONS else 0.0,
        "overall": 1.0 if status == "CONFIRMED" else 0.0,
    }
    return status, confidence


def row_to_camera_config(row: Any | None, camera_id: str) -> dict[str, Any]:
    """Convert a `camera_zones` SQLite row into the canonical camera config dictionary."""
    if row is None:
        status, confidence = _compute_geometry_metadata(
            exists=False,
            stop_line_configured=False,
            has_stop_line=False,
            vehicle_detection_roi=None,
            lane_roi=None,
            signal_roi=None,
            allowed_direction=None,
        )
        return {
            "camera_id": camera_id,
            "exists": False,
            "config_version": 0,
            "updated_at": None,
            "stop_line_ratio": DEFAULT_STOP_LINE_RATIO,
            "stop_line_x1": 0,
            "stop_line_x2": 0,
            "stop_line_y1": None,
            "stop_line_y2": None,
            "stop_line": None,
            "stop_line_configured": False,
            "direction": "down",
            "location": "",
            "signal_roi": None,
            "vehicle_detection_roi": None,
            "road_roi": None,
            "lane_roi": None,
            "direction_vector": None,
            "allowed_direction": None,
            "reference_width": None,
            "reference_height": None,
            "geometry_status": status,
            "geometry_confidence": confidence,
        }

    row_keys = set(row.keys())
    reference_height = row["reference_height"] or 0
    fallback_y = (
        int(float(row["stop_line_ratio"] or DEFAULT_STOP_LINE_RATIO) * reference_height)
        if reference_height
        else None
    )
    y1 = row["stop_line_y1"] if row["stop_line_y1"] is not None else fallback_y
    y2 = row["stop_line_y2"] if row["stop_line_y2"] is not None else fallback_y
    x1 = row["stop_line_x1"]
    x2 = row["stop_line_x2"]
    has_stop_line = bool(
        x1 is not None and x2 is not None and y1 is not None and y2 is not None
        and math.hypot(float(x2) - float(x1), float(y2) - float(y1)) >= 5.0
    )
    stop_line = [int(x1), int(y1), int(x2), int(y2)] if has_stop_line else None
    signal_roi = json.loads(row["signal_roi_json"]) if row["signal_roi_json"] else None
    vehicle_roi = (
        json.loads(row["vehicle_detection_roi_json"])
        if "vehicle_detection_roi_json" in row_keys and row["vehicle_detection_roi_json"]
        else None
    )
    lane_roi = json.loads(row["lane_roi_json"]) if row["lane_roi_json"] else None
    direction_vector = (
        json.loads(row["direction_vector_json"])
        if "direction_vector_json" in row_keys and row["direction_vector_json"]
        else None
    )
    allowed_direction = row["allowed_direction"] if "allowed_direction" in row_keys else None
    stop_line_configured = bool(row["stop_line_configured"])
    status, confidence = _compute_geometry_metadata(
        exists=True,
        stop_line_configured=stop_line_configured,
        has_stop_line=has_stop_line,
        vehicle_detection_roi=vehicle_roi,
        lane_roi=lane_roi,
        signal_roi=signal_roi,
        allowed_direction=allowed_direction,
    )
    return {
        "camera_id": row["camera_id"],
        "exists": True,
        "config_version": int(row["id"]),
        "updated_at": row["established_at"] if "established_at" in row_keys else None,
        "stop_line_ratio": row["stop_line_ratio"],
        "stop_line_x1": x1,
        "stop_line_x2": x2,
        "stop_line_y1": y1,
        "stop_line_y2": y2,
        "stop_line": stop_line,
        "stop_line_configured": stop_line_configured,
        "direction": "down" if row["direction"] in {None, "straight"} else row["direction"],
        "location": row["location"] or "",
        "signal_roi": signal_roi,
        "vehicle_detection_roi": vehicle_roi,
        "road_roi": vehicle_roi,
        "lane_roi": lane_roi,
        "direction_vector": direction_vector,
        "allowed_direction": allowed_direction,
        "reference_width": row["reference_width"],
        "reference_height": row["reference_height"],
        "geometry_status": status,
        "geometry_confidence": confidence,
    }


def validate_loaded_camera_config(zone: dict[str, Any], camera_id: str) -> bool:
    """Validate a camera zone dictionary loaded at runtime.

    Returns True if the loaded config is confirmed and safe to activate for
    violation monitoring; returns False if incomplete/unconfigured (fail-closed);
    raises ValueError if coordinates or geometry fields are corrupted/invalid.
    """
    if not isinstance(zone, dict):
        raise ValueError("Cấu hình camera tải lên không phải dict hợp lệ.")
    loaded_cam_id = zone.get("camera_id")
    if loaded_cam_id is not None and str(loaded_cam_id).strip() != camera_id:
        raise ValueError(
            f"Rò rỉ cấu hình camera: yêu cầu '{camera_id}' nhưng nhận '{loaded_cam_id}'."
        )
    if not zone.get("stop_line_configured"):
        return False

    ref_w = zone.get("reference_width")
    ref_h = zone.get("reference_height")
    if ref_w is not None and ref_h is not None:
        # Full strict re-validation against the stored reference frame.
        validated = validate_camera_geometry_payload(camera_id, zone)
        return bool(validated["stop_line_configured"])

    # Legacy test fixtures may omit reference_width/height; still validate finite coordinates & direction.
    allowed_dir = str(zone.get("allowed_direction") or "").strip().lower()
    if allowed_dir not in VALID_DIRECTIONS:
        raise ValueError(f"Camera '{camera_id}' có allowed_direction không hợp lệ: {allowed_dir!r}.")
    for key in ("signal_roi", "lane_roi", "vehicle_detection_roi"):
        val = zone.get(key)
        if val is None:
            continue
        if not isinstance(val, (list, tuple)) or len(val) < 4 or len(val) % 2:
            raise ValueError(f"Camera '{camera_id}' có {key} sai định dạng.")
        for idx, item in enumerate(val):
            _parse_finite_float(item, f"{key}[{idx}]")
    return bool(zone.get("signal_roi") and zone.get("lane_roi"))


class CameraConfigService:
    """SQLite-backed CRUD & validation service for per-camera geometry configurations."""

    def __init__(
        self,
        *,
        db_connection_factory: Callable[[], Any],
        initialize_db: Callable[[], None],
        on_config_saved: Callable[[str], None] | None = None,
    ) -> None:
        self._get_db = db_connection_factory
        self._init_db = initialize_db
        self._on_config_saved = on_config_saved

    def list_cameras(self) -> list[dict[str, Any]]:
        self._init_db()
        with self._get_db() as connection:
            rows = connection.execute(
                """
                SELECT cz.*
                FROM camera_zones cz
                INNER JOIN (
                    SELECT camera_id, MAX(id) AS max_id
                    FROM camera_zones
                    GROUP BY camera_id
                ) latest
                    ON cz.camera_id = latest.camera_id AND cz.id = latest.max_id
                ORDER BY cz.camera_id ASC
                """
            ).fetchall()
        return [row_to_camera_config(row, str(row["camera_id"])) for row in rows]

    def camera_exists(self, camera_id: str) -> bool:
        cleaned = str(camera_id or "").strip()
        if not cleaned:
            return False
        self._init_db()
        with self._get_db() as connection:
            row = connection.execute(
                "SELECT 1 FROM camera_zones WHERE camera_id = ? LIMIT 1",
                (cleaned,),
            ).fetchone()
        return row is not None

    def get_camera_config(self, camera_id: str, *, require_exists: bool = False) -> dict[str, Any]:
        cleaned = str(camera_id or "").strip()
        self._init_db()
        with self._get_db() as connection:
            row = connection.execute(
                "SELECT * FROM camera_zones WHERE camera_id = ? ORDER BY id DESC LIMIT 1",
                (cleaned,),
            ).fetchone()
        if row is None and require_exists:
            raise KeyError(f"Camera '{cleaned}' không tồn tại.")
        return row_to_camera_config(row, cleaned)

    def _insert_validated(self, validated: dict[str, Any]) -> dict[str, Any]:
        self._init_db()
        with self._get_db() as connection:
            try:
                connection.execute(
                    """
                    INSERT INTO camera_zones
                        (camera_id, stop_line_ratio, stop_line_x1, stop_line_x2, stop_line_y1, stop_line_y2,
                         stop_line_configured, direction, location, signal_roi_json, vehicle_detection_roi_json,
                         lane_roi_json, reference_width, reference_height, allowed_direction, direction_vector_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        validated["camera_id"],
                        validated["stop_line_ratio"],
                        validated["stop_line_x1"],
                        validated["stop_line_x2"],
                        validated["stop_line_y1"],
                        validated["stop_line_y2"],
                        int(bool(validated["stop_line_configured"])),
                        validated["direction"],
                        validated["location"],
                        json.dumps(validated["signal_roi"], ensure_ascii=False) if validated["signal_roi"] else None,
                        json.dumps(validated["vehicle_detection_roi"], ensure_ascii=False) if validated["vehicle_detection_roi"] else None,
                        json.dumps(validated["lane_roi"], ensure_ascii=False) if validated["lane_roi"] else None,
                        validated["reference_width"],
                        validated["reference_height"],
                        validated["allowed_direction"],
                        json.dumps(validated["direction_vector"], ensure_ascii=False) if validated["direction_vector"] else None,
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        if self._on_config_saved is not None:
            self._on_config_saved(validated["camera_id"])
        return self.get_camera_config(validated["camera_id"])

    def create_camera_config(self, camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        cleaned = validate_camera_id(camera_id)
        if self.camera_exists(cleaned):
            raise FileExistsError(f"Camera '{cleaned}' đã tồn tại.")
        validated = validate_camera_geometry_payload(cleaned, payload)
        return self._insert_validated(validated)

    def update_camera_config(self, camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        cleaned = validate_camera_id(camera_id)
        if not self.camera_exists(cleaned):
            raise KeyError(f"Camera '{cleaned}' không tồn tại.")
        validated = validate_camera_geometry_payload(cleaned, payload)
        return self._insert_validated(validated)

    def save_camera_config(self, camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Backward-compatible upsert used by save_camera_zone()."""
        validated = validate_camera_geometry_payload(camera_id, payload)
        return self._insert_validated(validated)

    def delete_camera_config(self, camera_id: str) -> bool:
        cleaned = validate_camera_id(camera_id)
        if not self.camera_exists(cleaned):
            raise KeyError(f"Camera '{cleaned}' không tồn tại.")
        self._init_db()
        with self._get_db() as connection:
            try:
                connection.execute("DELETE FROM camera_zones WHERE camera_id = ?", (cleaned,))
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        if self._on_config_saved is not None:
            self._on_config_saved(cleaned)
        return True


@dataclass(frozen=True, slots=True)
class CameraRuntimeSnapshot:
    """Immutable per-camera geometry snapshot consumed atomically by a frame."""

    camera_id: str
    frame_shape: tuple[int, int]
    config_version: int
    reload_generation: int
    geometry_status: str
    confirmed: bool
    zone: dict[str, Any]
    stop_line: StopLineConfig
    signal_roi: tuple[int, int, int, int] | None
    signal_roi_confirmed: bool
    lane_roi: tuple[int, ...] | None
    vehicle_detection_roi: tuple[int, int, int, int] | None
    allowed_direction: str | None


@dataclass(slots=True)
class CameraRuntimeBundle:
    """Per-camera runtime state bound strictly to one camera_id."""

    camera_id: str
    session_id: str
    snapshot: CameraRuntimeSnapshot
    detection_filter: DetectionFilter
    vehicle_tracker: PreTrackByteTracker
    zone_filter: VehicleZoneFilter
    ledger: VehicleTrackLedger
    engine: ViolationEngine
    crop_buffer: Any
    smoother: SignalStateSmoother
    track_history: dict[int, dict[str, Any]]
    frame_index: int
    started_monotonic: float


class LiveCameraRuntimeManager:
    """Thread-safe per-camera runtime registry with atomic, isolated config reloads.

    Guarantees:
    - Each `camera_id` keeps its own immutable `CameraRuntimeSnapshot` and
      processing components (`DetectionFilter`, `VehicleZoneFilter`, `ViolationEngine`).
    - Updating or reloading `CAM-A` NEVER affects `CAM-B`.
    - In-flight frames finish on the immutable snapshot they acquired; the next
      frame picks up the new snapshot atomically.
    - If a reload fails validation, the last known valid snapshot is preserved
      and the error is recorded (`last_reload_error`). If no valid snapshot ever
      existed, the camera stays fail-closed (`StopLineConfig(enabled=False)`).
    - Completely isolated from uploaded-video AutoGeometry (`UPLOAD_JOB_CONTEXTS`).
    """

    def __init__(
        self,
        *,
        scale_zone_fn: Callable[[dict[str, Any], int, int], tuple[StopLineConfig, tuple[int, int, int, int] | None]],
        scale_roi_fn: Callable[[Any, dict[str, Any], int, int], tuple[int, ...] | None],
        crop_buffer_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._scale_zone = scale_zone_fn
        self._scale_roi = scale_roi_fn
        self._crop_buffer_factory = crop_buffer_factory
        self._lock = threading.RLock()
        self._bundles: dict[str, CameraRuntimeBundle] = {}
        self._generations: dict[str, int] = {}
        self._last_errors: dict[str, str | None] = {}

    def notify_config_updated(self, camera_id: str) -> int:
        """Increment reload generation for ONLY the specified camera_id."""
        with self._lock:
            next_gen = self._generations.get(camera_id, 0) + 1
            self._generations[camera_id] = next_gen
            return next_gen

    def clear_camera(self, camera_id: str) -> None:
        with self._lock:
            self._bundles.pop(camera_id, None)
            self._last_errors.pop(camera_id, None)

    def reset_all(self) -> None:
        with self._lock:
            self._bundles.clear()
            self._generations.clear()
            self._last_errors.clear()

    def get_camera_runtime_status(self, camera_id: str) -> dict[str, Any]:
        with self._lock:
            bundle = self._bundles.get(camera_id)
            return {
                "camera_id": camera_id,
                "active": bundle is not None,
                "config_version": bundle.snapshot.config_version if bundle else 0,
                "reload_generation": self._generations.get(camera_id, 0),
                "geometry_status": bundle.snapshot.geometry_status if bundle else "UNLOADED",
                "confirmed": bundle.snapshot.confirmed if bundle else False,
                "stop_line_enabled": bool(bundle.snapshot.stop_line.enabled) if bundle else False,
                "signal_roi_confirmed": bool(bundle.snapshot.signal_roi_confirmed) if bundle else False,
                "last_reload_error": self._last_errors.get(camera_id),
            }

    def _build_snapshot(
        self,
        camera_id: str,
        frame_shape: tuple[int, int],
        zone: dict[str, Any],
        generation: int,
    ) -> CameraRuntimeSnapshot:
        height, width = int(frame_shape[0]), int(frame_shape[1])
        is_confirmed = validate_loaded_camera_config(zone, camera_id)
        if is_confirmed:
            stop_line, signal_roi = self._scale_zone(zone, width, height)
            lane_roi = self._scale_roi(zone.get("lane_roi"), zone, width, height)
            detection_roi = self._scale_roi(zone.get("vehicle_detection_roi"), zone, width, height)
            allowed_direction = str(zone.get("allowed_direction") or zone.get("direction") or "").strip().lower() or None
            # Re-verify scaled geometry is actually usable.
            fully_confirmed = bool(
                stop_line.enabled and signal_roi is not None and lane_roi is not None and allowed_direction in VALID_DIRECTIONS
            )
            if not fully_confirmed:
                stop_line = StopLineConfig(enabled=False)
                signal_roi = None
                lane_roi = None
                detection_roi = None
                allowed_direction = None
            geometry_status = "CONFIRMED" if fully_confirmed else "INCOMPLETE"
        else:
            fully_confirmed = False
            stop_line = StopLineConfig(enabled=False)
            signal_roi = None
            lane_roi = None
            detection_roi = None
            allowed_direction = None
            geometry_status = str(zone.get("geometry_status") or ("INCOMPLETE" if zone.get("exists") else "UNCONFIGURED"))

        return CameraRuntimeSnapshot(
            camera_id=camera_id,
            frame_shape=(height, width),
            config_version=int(zone.get("config_version") or 0),
            reload_generation=generation,
            geometry_status=geometry_status,
            confirmed=fully_confirmed,
            zone=dict(zone),
            stop_line=stop_line,
            signal_roi=signal_roi,
            signal_roi_confirmed=bool(fully_confirmed and signal_roi is not None),
            lane_roi=lane_roi,
            vehicle_detection_roi=detection_roi,
            allowed_direction=allowed_direction,
        )

    def _build_fail_closed_snapshot(
        self,
        camera_id: str,
        frame_shape: tuple[int, int],
        generation: int,
    ) -> CameraRuntimeSnapshot:
        return CameraRuntimeSnapshot(
            camera_id=camera_id,
            frame_shape=(int(frame_shape[0]), int(frame_shape[1])),
            config_version=0,
            reload_generation=generation,
            geometry_status="INVALID_FAIL_CLOSED",
            confirmed=False,
            zone={"camera_id": camera_id, "stop_line_configured": False},
            stop_line=StopLineConfig(enabled=False),
            signal_roi=None,
            signal_roi_confirmed=False,
            lane_roi=None,
            vehicle_detection_roi=None,
            allowed_direction=None,
        )

    def _create_bundle(
        self,
        camera_id: str,
        snapshot: CameraRuntimeSnapshot,
        *,
        session_id: str | None = None,
        frame_index: int = 0,
        started_monotonic: float | None = None,
    ) -> CameraRuntimeBundle:
        return CameraRuntimeBundle(
            camera_id=camera_id,
            session_id=session_id or f"live_{camera_id}_{uuid.uuid4().hex[:10]}",
            snapshot=snapshot,
            detection_filter=DetectionFilter(
                lane_roi=snapshot.lane_roi,
                detection_roi=snapshot.vehicle_detection_roi,
                enable_perspective_filter=True,
            ),
            vehicle_tracker=PreTrackByteTracker(frame_rate=25.0),
            zone_filter=VehicleZoneFilter(snapshot.lane_roi, snapshot.allowed_direction),
            ledger=VehicleTrackLedger(fps=25.0),
            engine=ViolationEngine(snapshot.stop_line),
            crop_buffer=self._crop_buffer_factory() if self._crop_buffer_factory is not None else None,
            smoother=SignalStateSmoother(window_size=3, minimum_votes=2),
            track_history={},
            frame_index=frame_index,
            started_monotonic=started_monotonic if started_monotonic is not None else time.monotonic(),
        )

    def reload_camera(
        self,
        camera_id: str,
        *,
        zone_loader: Callable[[str], dict[str, Any]],
        frame_shape: tuple[int, int] | None = None,
    ) -> dict[str, Any]:
        """Explicitly reload and validate one camera's runtime config without disturbing others.

        If the new configuration is invalid, preserves the existing valid bundle
        (if any) and returns `ok=False` with the error message.
        """
        with self._lock:
            existing = self._bundles.get(camera_id)
            target_shape = frame_shape or (existing.snapshot.frame_shape if existing else None)
            next_gen = self.notify_config_updated(camera_id)
            if target_shape is None:
                # Camera has no active frame shape yet; still validate DB config immediately.
                try:
                    zone = zone_loader(camera_id)
                    confirmed = validate_loaded_camera_config(zone, camera_id)
                    self._last_errors[camera_id] = None
                    return {
                        "ok": True,
                        "camera_id": camera_id,
                        "reloaded": False,
                        "confirmed": confirmed,
                        "reload_generation": next_gen,
                        "message": "Đã xác thực cấu hình; camera chưa chạy nên sẽ nạp cấu hình mới khi khởi động.",
                    }
                except Exception as exc:  # noqa: BLE001
                    self._last_errors[camera_id] = str(exc)
                    LOGGER.error("Reload validation failed for camera %s: %s", camera_id, exc)
                    return {
                        "ok": False,
                        "camera_id": camera_id,
                        "reloaded": False,
                        "error": str(exc),
                    }
            try:
                zone = zone_loader(camera_id)
                new_snapshot = self._build_snapshot(camera_id, target_shape, zone, next_gen)
                new_bundle = self._create_bundle(
                    camera_id,
                    new_snapshot,
                    session_id=existing.session_id if existing else None,
                    frame_index=existing.frame_index if existing else 0,
                    started_monotonic=existing.started_monotonic if existing else None,
                )
                self._bundles[camera_id] = new_bundle
                self._last_errors[camera_id] = None
                return {
                    "ok": True,
                    "camera_id": camera_id,
                    "reloaded": True,
                    "confirmed": new_snapshot.confirmed,
                    "config_version": new_snapshot.config_version,
                    "reload_generation": next_gen,
                }
            except Exception as exc:  # noqa: BLE001
                self._last_errors[camera_id] = str(exc)
                LOGGER.error(
                    "Safe reload failed for camera %s; keeping previous valid snapshot: %s",
                    camera_id,
                    exc,
                )
                if existing is not None:
                    # Keep previous valid snapshot intact!
                    return {
                        "ok": False,
                        "camera_id": camera_id,
                        "reloaded": False,
                        "kept_previous_valid": True,
                        "config_version": existing.snapshot.config_version,
                        "error": str(exc),
                    }
                # No valid snapshot existed: stay fail-closed.
                fail_closed = self._build_fail_closed_snapshot(camera_id, target_shape, next_gen)
                self._bundles[camera_id] = self._create_bundle(camera_id, fail_closed)
                return {
                    "ok": False,
                    "camera_id": camera_id,
                    "reloaded": False,
                    "kept_previous_valid": False,
                    "error": str(exc),
                }

    def acquire_runtime_bundle(
        self,
        camera_id: str,
        frame_shape: tuple[int, int],
        *,
        zone_loader: Callable[[str], dict[str, Any]],
        session_id: str | None = None,
    ) -> CameraRuntimeBundle:
        """Atomically return a consistent runtime bundle for the current frame.

        Rebuilds ONLY when the camera has not been loaded yet, frame shape changed,
        or `notify_config_updated(camera_id)` bumped this camera's generation.
        If reload encounters an invalid configuration, preserves the previous valid
        bundle (when frame shape matches) or falls back to fail-closed disabled state.
        """
        shape = (int(frame_shape[0]), int(frame_shape[1]))
        with self._lock:
            existing = self._bundles.get(camera_id)
            target_gen = self._generations.get(camera_id, 0)
            if (
                existing is not None
                and existing.snapshot.frame_shape == shape
                and existing.snapshot.reload_generation == target_gen
            ):
                return existing

            try:
                zone = zone_loader(camera_id)
                snapshot = self._build_snapshot(camera_id, shape, zone, target_gen)
                bundle = self._create_bundle(
                    camera_id,
                    snapshot,
                    session_id=session_id or (existing.session_id if existing else None),
                    frame_index=existing.frame_index if existing else 0,
                    started_monotonic=existing.started_monotonic if existing else None,
                )
                self._bundles[camera_id] = bundle
                self._last_errors[camera_id] = None
                return bundle
            except Exception as exc:  # noqa: BLE001
                self._last_errors[camera_id] = str(exc)
                LOGGER.error(
                    "Invalid runtime config for camera %s (%s); keeping previous valid config if available",
                    camera_id,
                    exc,
                )
                if existing is not None and existing.snapshot.frame_shape == shape and existing.snapshot.confirmed:
                    # Keep previous valid snapshot intact & stamp generation so we don't thrash every frame.
                    preserved = CameraRuntimeSnapshot(
                        camera_id=existing.snapshot.camera_id,
                        frame_shape=existing.snapshot.frame_shape,
                        config_version=existing.snapshot.config_version,
                        reload_generation=target_gen,
                        geometry_status=existing.snapshot.geometry_status,
                        confirmed=existing.snapshot.confirmed,
                        zone=existing.snapshot.zone,
                        stop_line=existing.snapshot.stop_line,
                        signal_roi=existing.snapshot.signal_roi,
                        signal_roi_confirmed=existing.snapshot.signal_roi_confirmed,
                        lane_roi=existing.snapshot.lane_roi,
                        vehicle_detection_roi=existing.snapshot.vehicle_detection_roi,
                        allowed_direction=existing.snapshot.allowed_direction,
                    )
                    existing.snapshot = preserved
                    return existing
                fail_closed = self._build_fail_closed_snapshot(camera_id, shape, target_gen)
                bundle = self._create_bundle(
                    camera_id,
                    fail_closed,
                    session_id=session_id or (existing.session_id if existing else None),
                    frame_index=existing.frame_index if existing else 0,
                    started_monotonic=existing.started_monotonic if existing else None,
                )
                self._bundles[camera_id] = bundle
                return bundle
