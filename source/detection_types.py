"""Shared detection contracts used between models and downstream pipeline code."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(slots=True)
class Detection:
    """A model-agnostic detection record.

    Downstream code must consume this record instead of reaching into an
    Ultralytics ``Boxes`` object.  ``frame_index`` and ``source_id`` make the
    record traceable across video jobs and evidence files.
    """

    class_id: int
    class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]
    frame_index: int | None = None
    source_id: str | None = None
    track_id: int | None = None
    timestamp: float | None = None
    model_type: str | None = None
    raw_class_name: str | None = None
    coordinate_space: str = "source_frame_pixels_xyxy"

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["bbox"] = list(self.bbox)
        return payload


def _optional_track_id(box: Any) -> int | None:
    raw_id = getattr(box, "id", None)
    if raw_id is None:
        return None
    try:
        if len(raw_id) == 0:
            return None
        track_id = int(raw_id[0])
    except (TypeError, ValueError, IndexError):
        return None
    return track_id if track_id > 0 else None


def normalize_result_boxes(
    result: Any,
    *,
    frame_index: int | None = None,
    source_id: str | None = None,
    timestamp: float | None = None,
    model_type: str | None = None,
    class_aliases: dict[str, str] | None = None,
) -> list[Detection]:
    """Convert one Ultralytics result into stable downstream records."""

    names = getattr(result, "names", {}) or {}
    normalized: list[Detection] = []
    for box in getattr(result, "boxes", []) or []:
        try:
            class_id = int(box.cls[0])
            confidence = float(box.conf[0])
            bbox = tuple(float(value) for value in box.xyxy[0].tolist())
        except (AttributeError, IndexError, TypeError, ValueError):
            continue
        if len(bbox) != 4:
            continue
        class_name = names.get(class_id, str(class_id)) if hasattr(names, "get") else str(class_id)
        normalized.append(
            Detection(
                class_id=class_id,
                class_name=(class_aliases or {}).get(str(class_name), str(class_name)),
                confidence=confidence,
                bbox=bbox,  # type: ignore[arg-type]
                frame_index=frame_index,
                source_id=source_id,
                track_id=_optional_track_id(box),
                timestamp=timestamp,
                model_type=model_type,
                raw_class_name=str(class_name),
            )
        )
    return normalized
