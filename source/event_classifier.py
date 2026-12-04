"""Event-first vehicle verification (Task 14F).

YOLO-A is NOT required to classify every vehicle along the whole road.  Once a red-light crossing
is validated by the local crossing gate, the best event crops are (re-)classified here and a
non-motor guard decides whether the track may become a motor-vehicle violation record.

The deployed YOLO-A checkpoint has classes ``bus, car, motorbike, truck`` -- it has NO ``bicycle``
class, therefore a bicycle can only be recognised as ``motorbike`` by the detector.  Rather than
guessing with a weak shape heuristic, the guard demands *positive evidence of a motor vehicle* for
two-wheelers: a licence plate must have been detected on the same track during the event
(YOLO-C).  Without it the track is reported as ``EXCLUDED_NON_MOTOR_UNVERIFIED`` and no violation
record is created.
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np

MOTOR_CLASSES = {"car", "bus", "truck", "motorcycle"}
TWO_WHEELER_CLASSES = {"motorcycle", "motorbike"}


def _canon(name: str, aliases: dict[str, str] | None) -> str:
    name = str(name)
    return (aliases or {}).get(name, name)


def verify_vehicle_class_on_crops(
    vehicle_detector: Any,
    crops: Sequence[np.ndarray | None],
    *,
    aliases: dict[str, str] | None,
    device: str = "cpu",
    imgsz: int = 320,
    conf: float = 0.25,
    pad_ratio: float = 0.12,
) -> dict[str, Any]:
    """Run YOLO-A on the event crops and vote (confidence-weighted, area-weighted)."""
    votes: dict[str, float] = {}
    runs = 0
    for crop in crops:
        if crop is None or not isinstance(crop, np.ndarray) or crop.size == 0:
            continue
        h, w = crop.shape[:2]
        if min(h, w) < 24:
            continue
        py, px = int(h * pad_ratio), int(w * pad_ratio)
        padded = np.pad(crop, ((py, py), (px, px), (0, 0)), mode="edge") if crop.ndim == 3 else crop
        try:
            res = vehicle_detector.predict(source=padded, imgsz=imgsz, conf=conf, verbose=False, device=device)[0]
        except Exception:  # pragma: no cover - detector failures must never create violations
            continue
        runs += 1
        names = getattr(res, "names", None) or getattr(vehicle_detector, "names", {}) or {}
        ph, pw = padded.shape[:2]
        cx0, cy0 = pw / 2.0, ph / 2.0
        for box in getattr(res, "boxes", None) or []:
            try:
                cls_name = _canon(names.get(int(box.cls[0]), ""), aliases)
                if cls_name not in MOTOR_CLASSES:
                    continue
                x1, y1, x2, y2 = (float(v) for v in box.xyxy[0].tolist())
                bx, by = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                centrality = 1.0 - min(1.0, (abs(bx - cx0) / pw + abs(by - cy0) / ph))
                area = max(1.0, (x2 - x1) * (y2 - y1)) / float(pw * ph)
                votes[cls_name] = votes.get(cls_name, 0.0) + float(box.conf[0]) * (0.4 + 0.6 * centrality) * (0.5 + area)
            except (AttributeError, IndexError, TypeError, ValueError):
                continue
    if not votes:
        return {"class_name": None, "confidence": 0.0, "votes": {}, "runs": runs}
    total = sum(votes.values())
    best = max(votes, key=lambda k: votes[k])
    return {"class_name": best, "confidence": round(votes[best] / total, 3), "votes": {k: round(v, 3) for k, v in votes.items()}, "runs": runs}


def decide_event_vehicle(
    track_class: str,
    verification: dict[str, Any],
    *,
    plate_evidence: bool,
) -> dict[str, Any]:
    """Final class + non-motor guard.  Returns ``{"vehicle_class", "status", "excluded", "reason"}``."""
    track_class = "motorcycle" if track_class in TWO_WHEELER_CLASSES else track_class
    verified = verification.get("class_name")
    vconf = float(verification.get("confidence") or 0.0)
    if verified and verified != track_class and vconf >= 0.60:
        final, basis = verified, "event_crop_reclassified"
    else:
        final, basis = track_class, "track_class_confirmed" if verified == track_class else "track_class_unverified"
    if final == "motorcycle" and not plate_evidence:
        return {
            "vehicle_class": final,
            "status": "EXCLUDED_NON_MOTOR_UNVERIFIED",
            "excluded": True,
            "reason": "two_wheeler_without_licence_plate_evidence_possible_bicycle",
            "basis": basis,
        }
    return {"vehicle_class": final, "status": "VERIFIED_MOTOR_VEHICLE", "excluded": False, "reason": basis, "basis": basis}
