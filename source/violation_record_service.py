"""Violation record lifecycle, deduplication, evidence storage, and DB reconciliation backend.

Reuses the existing `violations` SQLite table without changing production DB schema.
All evidence verification performs real OpenCV decode checks rather than trusting
path strings alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any, Callable
import uuid

import cv2
import numpy as np

LOGGER = logging.getLogger(__name__)

VALID_VIOLATION_STATUSES = frozenset({"ai_detected", "pending", "verified", "rejected", "processed"})
AI_RECORDABLE_STATUSES = frozenset({"ai_detected", "pending"})
REQUIRED_EVIDENCE_FIELDS = (
    ("evidence_path", "ảnh chứng cứ"),
    ("vehicle_crop_path", "crop phương tiện"),
)
OPTIONAL_EVIDENCE_FIELDS = (
    ("plate_crop_path", "crop biển số"),
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return None
    if isinstance(value, (np.integer, np.floating)):
        return value.item()
    return value


def _parse_iso_timestamp(raw: Any) -> float | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _normalize_relative_path(relative_path: str | None) -> str | None:
    if not relative_path:
        return None
    cleaned = str(relative_path).strip().replace("\\", "/")
    return cleaned or None


def verify_readable_image(path: Path) -> tuple[bool, tuple[int, int] | None, str | None]:
    """Verify an image file physically exists, is non-empty, and decodes via OpenCV."""
    try:
        if not path.is_file():
            return False, None, "file_not_found"
        size = path.stat().st_size
        if size <= 0:
            return False, None, "empty_file"
        raw = path.read_bytes()
        decoded = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        if decoded is None or decoded.size == 0:
            return False, None, "corrupt_or_undecodable_image"
        h, w = int(decoded.shape[0]), int(decoded.shape[1])
        return True, (w, h), None
    except OSError as exc:
        return False, None, f"os_error:{exc.__class__.__name__}"


def write_evidence_image_atomic(path: Path, image: np.ndarray) -> None:
    """Atomically write and OpenCV-verify an evidence image via a temp file + os.replace.

    Cleans up any temp file on failure and never leaves a half-written target file.
    """
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise RuntimeError(f"Ảnh chứng cứ rỗng: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix or ".jpg"
    tmp_path = path.parent / f".{path.stem}.{uuid.uuid4().hex[:10]}.tmp{suffix}"
    try:
        ok, encoded = cv2.imencode(suffix, image)
        if not ok or encoded is None or encoded.size == 0:
            raise RuntimeError(f"Không mã hóa được ảnh chứng cứ: {path.name}")
        tmp_path.write_bytes(encoded.tobytes())
        readable, _dims, reason = verify_readable_image(tmp_path)
        if not readable:
            raise RuntimeError(f"Ảnh chứng cứ không giải mã được ({reason}): {path.name}")
        os.replace(str(tmp_path), str(path))
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
    readable, _dims, reason = verify_readable_image(path)
    if not readable:
        raise RuntimeError(f"Không xác minh được ảnh chứng cứ sau khi ghi ({reason}): {path.name}")


def compute_event_dedup_key(record: dict[str, Any]) -> str | None:
    """Compute a deterministic cross-restart event fingerprint for deduplication.

    Does NOT depend solely on license plate because OCR may legitimately be UNKNOWN.
    Always scopes by `camera_id` so two cameras never collide on the same track ID.
    Returns `None` when neither an explicit idempotency key nor a track/journey entity
    identifier is present (so unrelated manual records without track/journey never collide).
    """
    raw_meta = record.get("raw_metadata") if isinstance(record.get("raw_metadata"), dict) else {}
    explicit = record.get("event_dedup_key") or record.get("idempotency_key") or raw_meta.get("event_dedup_key")
    if explicit:
        return str(explicit).strip()

    camera_id = str(record.get("camera_id") or "CAM-01").strip()
    journey_id = record.get("vehicle_journey_id")
    if journey_id is None:
        journey_id = raw_meta.get("vehicle_journey_id")
    track_id = record.get("track_id")
    if track_id is None:
        track_id = raw_meta.get("track_id")
    if journey_id in (None, "") and track_id in (None, ""):
        return None

    source_raw = str(record.get("source_path") or "").strip().replace("\\", "/")
    # Normalize source path by basename for uploaded files or camera:// URI for live streams.
    source_token = source_raw if source_raw.startswith("camera://") else (Path(source_raw).name if source_raw else "")

    crossing_ts = record.get("crossing_timestamp_seconds")
    if crossing_ts is None:
        crossing_ts = raw_meta.get("crossing_timestamp_seconds")
    if crossing_ts is None:
        crossing_ts = record.get("source_timestamp_seconds")

    crossing_frame = record.get("crossing_frame_index")
    if crossing_frame is None:
        crossing_frame = raw_meta.get("crossing_frame_index")
    if crossing_frame is None:
        crossing_frame = record.get("frame_index")

    if crossing_ts is not None:
        try:
            time_bucket = f"ts:{round(float(crossing_ts) * 2.0) / 2.0:.1f}"
        except (TypeError, ValueError):
            time_bucket = "ts:none"
    elif crossing_frame is not None:
        time_bucket = f"fr:{int(crossing_frame)}"
    else:
        parsed_vt = _parse_iso_timestamp(record.get("violation_time"))
        time_bucket = f"vt:{int(parsed_vt // 2)}" if parsed_vt is not None else "vt:none"

    entity_token = f"j:{journey_id}" if journey_id not in (None, "") else (
        f"t:{int(track_id)}" if track_id not in (None, "") else "t:none"
    )
    payload = "|".join([camera_id, source_token, entity_token, time_bucket])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _extract_vehicle_journey_id(record: dict[str, Any]) -> str | None:
    raw = record.get("vehicle_journey_id")
    if raw is None and isinstance(record.get("raw_metadata"), dict):
        raw = record["raw_metadata"].get("vehicle_journey_id")
    if raw is None or raw == "":
        return None
    return str(raw)


@dataclass(frozen=True, slots=True)
class StagedEvidenceBundle:
    """Paths staged on disk before DB commit, allowing safe compensation on failure."""

    evidence_rel: str
    vehicle_crop_rel: str
    plate_crop_rel: str | None
    created_paths: tuple[Path, ...]


class ViolationRecordService:
    """Thread-safe violation lifecycle, deduplication, evidence storage, and reconciliation service."""

    def __init__(
        self,
        *,
        db_connection_factory: Callable[[], Any],
        initialize_db: Callable[[], None],
        output_dir_getter: Callable[[], Path],
        safe_output_path_fn: Callable[[str | None], Path | None],
        normalize_plate_fn: Callable[[str | None], str],
        validate_plate_fn: Callable[..., Any],
        demo_mode_enabled_fn: Callable[[], bool],
        write_image_fn: Callable[[Path, np.ndarray], None] | None = None,
    ) -> None:
        self._get_db = db_connection_factory
        self._init_db = initialize_db
        self._get_output_dir = output_dir_getter
        self._safe_output_path = safe_output_path_fn
        self._normalize_plate = normalize_plate_fn
        self._validate_plate = validate_plate_fn
        self._demo_mode_enabled = demo_mode_enabled_fn
        self._write_image = write_image_fn or write_evidence_image_atomic
        self._write_lock = threading.RLock()

    def _safe_delete_unreferenced(self, connection: sqlite3.Connection, relative_paths: list[str | None]) -> list[str]:
        """Delete files ONLY if no remaining violation row references them."""
        deleted: list[str] = []
        for rel in relative_paths:
            norm = _normalize_relative_path(rel)
            if not norm:
                continue
            ref = connection.execute(
                """
                SELECT 1 FROM violations
                WHERE replace(coalesce(evidence_path, ''), '\\', '/') = ?
                   OR replace(coalesce(vehicle_crop_path, ''), '\\', '/') = ?
                   OR replace(coalesce(plate_crop_path, ''), '\\', '/') = ?
                LIMIT 1
                """,
                (norm, norm, norm),
            ).fetchone()
            if ref is not None:
                continue
            target = self._safe_output_path(rel)
            if target is not None and target.is_file():
                try:
                    target.unlink()
                    deleted.append(norm)
                except OSError:
                    pass
        return deleted

    def _validate_evidence_files(self, record: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Validate required and optional evidence artifacts physically via OpenCV decode."""
        report: dict[str, dict[str, Any]] = {}
        for field, label in REQUIRED_EVIDENCE_FIELDS:
            rel = record.get(field)
            artifact_path = self._safe_output_path(rel)
            if artifact_path is None:
                raise ValueError(f"Không thể lưu hồ sơ: thiếu {label} hợp lệ.")
            readable, dims, reason = verify_readable_image(artifact_path)
            if not readable:
                if reason in {"file_not_found", "empty_file"}:
                    raise ValueError(f"Không thể lưu hồ sơ: thiếu {label} hợp lệ.")
                raise ValueError(f"Không thể lưu hồ sơ: {label} không giải mã được ({reason}).")
            report[field] = {
                "path": _normalize_relative_path(rel),
                "exists": True,
                "readable": True,
                "size_bytes": int(artifact_path.stat().st_size),
                "dimensions": list(dims) if dims else None,
            }

        for field, label in OPTIONAL_EVIDENCE_FIELDS:
            rel = record.get(field)
            if not rel:
                report[field] = {"path": None, "exists": False, "readable": False, "size_bytes": 0, "dimensions": None}
                continue
            artifact_path = self._safe_output_path(rel)
            if artifact_path is None:
                raise ValueError(f"Không thể lưu hồ sơ: đường dẫn {label} không hợp lệ.")
            readable, dims, reason = verify_readable_image(artifact_path)
            if not readable:
                raise ValueError(f"Không thể lưu hồ sơ: {label} không hợp lệ hoặc không giải mã được ({reason}).")
            report[field] = {
                "path": _normalize_relative_path(rel),
                "exists": True,
                "readable": True,
                "size_bytes": int(artifact_path.stat().st_size),
                "dimensions": list(dims) if dims else None,
            }
        return report

    def _find_duplicate_locked(
        self,
        connection: sqlite3.Connection,
        *,
        session_id: str | None,
        journey_id: str | None,
        track_id: int | None,
        camera_id: str,
        dedup_key: str,
        test_only: bool,
    ) -> tuple[int, str] | None:
        # 1) Session + vehicle_journey_id (preserves Task 04B/07D journey dedup contract).
        if session_id and journey_id is not None:
            rows = connection.execute(
                "SELECT id, raw_metadata FROM violations WHERE session_id = ?",
                (str(session_id),),
            ).fetchall()
            for row in rows:
                try:
                    parsed = json.loads(row["raw_metadata"] or "{}")
                except Exception:
                    continue
                if isinstance(parsed, dict) and parsed.get("vehicle_journey_id") is not None:
                    if str(parsed.get("vehicle_journey_id")) == journey_id:
                        return int(row["id"]), "vehicle_journey_id"

        # 2) Session + track_id (preserves existing session track dedup contract).
        if session_id and track_id is not None:
            row = connection.execute(
                "SELECT id FROM violations WHERE session_id = ? AND track_id = ? LIMIT 1",
                (str(session_id), int(track_id)),
            ).fetchone()
            if row is not None:
                return int(row["id"]), "track_id"

        # 3) Cross-session / reconnect / retry / re-run fingerprint scoped by camera_id.
        if not test_only and dedup_key:
            rows = connection.execute(
                "SELECT id, raw_metadata FROM violations WHERE camera_id = ? AND test_only = 0 ORDER BY id DESC LIMIT 500",
                (camera_id,),
            ).fetchall()
            for row in rows:
                try:
                    parsed = json.loads(row["raw_metadata"] or "{}")
                except Exception:
                    continue
                if isinstance(parsed, dict) and parsed.get("event_dedup_key") == dedup_key:
                    return int(row["id"]), "event_dedup_key"
        return None

    def stage_evidence_bundle(
        self,
        *,
        session_id: str,
        camera_id: str,
        track_id: int | None,
        journey_id: str | None,
        frame_index: int,
        evidence_frame: np.ndarray,
        vehicle_crop: np.ndarray,
        plate_crop: np.ndarray | None = None,
    ) -> StagedEvidenceBundle:
        """Write unique, collision-free, OpenCV-verified evidence images atomically.

        Each bundle gets a unique, stable filename incorporating camera_id,
        track/journey, frame_index, and a collision-proof nonce so two violations
        never overwrite or share files.
        """
        if vehicle_crop is None or not isinstance(vehicle_crop, np.ndarray) or vehicle_crop.size == 0:
            raise RuntimeError("Không có crop phương tiện cho sự kiện; chưa lưu hồ sơ.")
        if evidence_frame is None or not isinstance(evidence_frame, np.ndarray) or evidence_frame.size == 0:
            raise RuntimeError("Không có ảnh khung hình chứng cứ cho sự kiện; chưa lưu hồ sơ.")

        output_dir = self._get_output_dir()
        safe_cam = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(camera_id or "CAM-01"))
        safe_session = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(session_id or "session"))
        evidence_dir = output_dir / "evidence" / safe_session
        evidence_dir.mkdir(parents=True, exist_ok=True)

        entity_tag = f"journey_{journey_id}" if journey_id not in (None, "") else f"track_{int(track_id or 0)}"
        nonce = uuid.uuid4().hex[:8]
        stem = f"{safe_cam}_{entity_tag}_frame_{int(frame_index)}_{nonce}"

        evidence_path = evidence_dir / f"{stem}.jpg"
        vehicle_path = evidence_dir / f"{stem}_vehicle.jpg"
        plate_path = evidence_dir / f"{stem}_plate.jpg"

        created: list[Path] = []
        try:
            self._write_image(evidence_path, evidence_frame)
            created.append(evidence_path)
            self._write_image(vehicle_path, vehicle_crop)
            created.append(vehicle_path)
            plate_rel: str | None = None
            if isinstance(plate_crop, np.ndarray) and plate_crop.size > 0:
                self._write_image(plate_path, plate_crop)
                created.append(plate_path)
                plate_rel = str(plate_path.relative_to(output_dir))
            return StagedEvidenceBundle(
                evidence_rel=str(evidence_path.relative_to(output_dir)),
                vehicle_crop_rel=str(vehicle_path.relative_to(output_dir)),
                plate_crop_rel=plate_rel,
                created_paths=tuple(created),
            )
        except Exception:
            for p in created:
                try:
                    if p.exists():
                        p.unlink()
                except OSError:
                    pass
            raise

    def cleanup_staged_bundle(self, bundle: StagedEvidenceBundle | None) -> None:
        """Compensation cleanup for staged files if DB commit fails or event is a duplicate."""
        if bundle is None:
            return
        for p in bundle.created_paths:
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass

    def record_violation(
        self,
        record: dict[str, Any],
        *,
        staged_bundle: StagedEvidenceBundle | None = None,
    ) -> dict[str, Any]:
        """Validate, deduplicate, and persist a violation record atomically.

        If `staged_bundle` is supplied and DB commit fails OR the event is a duplicate,
        the newly staged files are compensated (deleted) cleanly without touching any
        already-referenced evidence files.
        """
        try:
            self._init_db()
            test_only = bool(record.get("test_only", False))
            if test_only and not self._demo_mode_enabled():
                raise PermissionError("Dữ liệu test_only chỉ được ghi khi TRAFFIC_AI_DEMO_MODE=1.")

            raw_status = str(record.get("status") or "pending").strip().lower()
            if raw_status not in VALID_VIOLATION_STATUSES:
                raise ValueError(f"Trạng thái hồ sơ không hợp lệ: {raw_status}")
            if test_only and raw_status in {"verified", "processed"}:
                raise PermissionError("Hồ sơ mô phỏng không thể được xác minh như vi phạm thực tế.")

            camera_id = str(record.get("camera_id") or "CAM-01").strip() or "CAM-01"
            session_id = record.get("session_id")
            track_id = record.get("track_id")
            track_id_int = int(track_id) if track_id is not None else None
            journey_id = _extract_vehicle_journey_id(record)

            raw_plate_input = record.get("plate")
            normalized_record_plate = self._normalize_plate(raw_plate_input)
            plate_classification = "UNREADABLE" if normalized_record_plate == "UNKNOWN" else "UNKNOWN"
            plate_reason_code = "ocr_unreadable_or_unknown" if normalized_record_plate == "UNKNOWN" else "ok"
            if normalized_record_plate != "UNKNOWN":
                plate_check = self._validate_plate(
                    normalized_record_plate,
                    vehicle_type=record.get("vehicle_type"),
                    channel="lookup",
                )
                plate_classification = getattr(plate_check, "classification", plate_classification)
                plate_reason_code = getattr(plate_check, "reason_code", plate_reason_code)
                if not getattr(plate_check, "is_lookup_allowed", False):
                    normalized_record_plate = "UNKNOWN"

            now_iso = _utc_now_iso()
            dedup_key = compute_event_dedup_key({**record, "camera_id": camera_id})

            raw_meta = dict(record.get("raw_metadata") or {}) if isinstance(record.get("raw_metadata"), dict) else {}
            ocr_details = raw_meta.get("ocr_details") if isinstance(raw_meta.get("ocr_details"), dict) else {}
            raw_ocr_text = str(
                record.get("raw_ocr")
                or raw_meta.get("raw_ocr")
                or ocr_details.get("raw_ocr")
                or (raw_plate_input if raw_plate_input not in (None, "") else "UNKNOWN")
            )
            if not raw_meta.get("raw_ocr"):
                raw_meta["raw_ocr"] = raw_ocr_text
            raw_meta.setdefault("plate_classification", ocr_details.get("plate_classification") or plate_classification)
            raw_meta.setdefault("plate_reason_code", ocr_details.get("plate_reason_code") or plate_reason_code)
            raw_meta.setdefault("signal_state_at_crossing", record.get("light_state") or "red")
            raw_meta["event_dedup_key"] = dedup_key
            raw_meta.setdefault("created_at", now_iso)
            raw_meta["updated_at"] = now_iso
            if journey_id is not None:
                raw_meta.setdefault("vehicle_journey_id", journey_id)

            with self._write_lock:
                with self._get_db() as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    try:
                        dup = self._find_duplicate_locked(
                            connection,
                            session_id=str(session_id) if session_id else None,
                            journey_id=journey_id,
                            track_id=track_id_int,
                            camera_id=camera_id,
                            dedup_key=dedup_key,
                            test_only=test_only,
                        )
                        if dup is not None:
                            connection.rollback()
                            self.cleanup_staged_bundle(staged_bundle)
                            dup_id, matched_by = dup
                            return {
                                "id": dup_id,
                                **record,
                                "camera_id": camera_id,
                                "plate": normalized_record_plate,
                                "duplicate": True,
                                "dedup_key": matched_by,
                                "event_dedup_key": dedup_key,
                            }

                        if not test_only:
                            evidence_report = self._validate_evidence_files(record)
                            raw_meta["evidence_integrity_status"] = "verified"
                            raw_meta["evidence_files"] = evidence_report
                        else:
                            raw_meta["evidence_integrity_status"] = "demo_exempt"

                        cursor = connection.execute(
                            """
                            INSERT INTO violations (
                                plate, vehicle_type, camera_id, location, violation_time, reason, light_state,
                                confidence, source_path, result_path, status, raw_metadata, session_id,
                                frame_index, source_timestamp_seconds, crossing_timestamp_seconds,
                                confirmation_timestamp_seconds, crossing_frame_index, confirmation_frame_index,
                                track_id, evidence_path, vehicle_crop_path, plate_crop_path, test_only, demo_event_code
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                normalized_record_plate,
                                record.get("vehicle_type") or "car",
                                camera_id,
                                record.get("location") or "Ngã ba Lê Lợi - Võ Thị Sáu",
                                record.get("violation_time") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                record.get("reason") or "Vượt đèn đỏ",
                                record.get("light_state") or "red",
                                float(record.get("confidence") or 0.0),
                                record.get("source_path"),
                                record.get("result_path"),
                                raw_status,
                                json.dumps(_json_safe(raw_meta), ensure_ascii=False),
                                session_id,
                                record.get("frame_index"),
                                record.get("source_timestamp_seconds"),
                                record.get("crossing_timestamp_seconds"),
                                record.get("confirmation_timestamp_seconds"),
                                record.get("crossing_frame_index"),
                                record.get("confirmation_frame_index", record.get("frame_index")),
                                track_id_int,
                                record.get("evidence_path"),
                                record.get("vehicle_crop_path"),
                                record.get("plate_crop_path"),
                                1 if test_only else 0,
                                record.get("demo_event_code"),
                            ),
                        )
                        connection.commit()
                        return {
                            "id": int(cursor.lastrowid),
                            **record,
                            "camera_id": camera_id,
                            "plate": normalized_record_plate,
                            "status": raw_status,
                            "raw_ocr": raw_meta["raw_ocr"],
                            "plate_classification": raw_meta["plate_classification"],
                            "plate_reason_code": raw_meta["plate_reason_code"],
                            "event_dedup_key": dedup_key,
                            "created_at": raw_meta["created_at"],
                            "updated_at": raw_meta["updated_at"],
                            "test_only": test_only,
                            "duplicate": False,
                        }
                    except Exception:
                        connection.rollback()
                        raise
        except Exception:
            self.cleanup_staged_bundle(staged_bundle)
            raise

    def inspect_evidence_integrity(self, row: sqlite3.Row) -> dict[str, Any]:
        """Inspect actual disk files for a violation row via OpenCV decode (never exposes OS paths)."""
        result: dict[str, Any] = {
            "violation_id": int(row["id"]),
            "test_only": bool(row["test_only"]),
            "files": {},
            "missing_required": [],
            "corrupt_required": [],
            "missing_optional": [],
            "corrupt_optional": [],
        }
        for field, _ in REQUIRED_EVIDENCE_FIELDS:
            rel = _normalize_relative_path(row[field])
            target = self._safe_output_path(rel) if rel else None
            if target is None:
                result["files"][field] = {"path": rel, "exists": False, "readable": False, "reason": "missing_path"}
                result["missing_required"].append(field)
                continue
            readable, dims, reason = verify_readable_image(target)
            result["files"][field] = {
                "path": rel,
                "exists": target.is_file(),
                "readable": readable,
                "size_bytes": int(target.stat().st_size) if target.is_file() else 0,
                "dimensions": list(dims) if dims else None,
                "reason": reason,
            }
            if not readable:
                if reason in {"file_not_found", "empty_file"}:
                    result["missing_required"].append(field)
                else:
                    result["corrupt_required"].append(field)

        for field, _ in OPTIONAL_EVIDENCE_FIELDS:
            rel = _normalize_relative_path(row[field])
            if not rel:
                result["files"][field] = {"path": None, "exists": False, "readable": False, "reason": "not_provided"}
                continue
            target = self._safe_output_path(rel)
            if target is None:
                result["files"][field] = {"path": rel, "exists": False, "readable": False, "reason": "invalid_path"}
                result["missing_optional"].append(field)
                continue
            readable, dims, reason = verify_readable_image(target)
            result["files"][field] = {
                "path": rel,
                "exists": target.is_file(),
                "readable": readable,
                "size_bytes": int(target.stat().st_size) if target.is_file() else 0,
                "dimensions": list(dims) if dims else None,
                "reason": reason,
            }
            if not readable:
                if reason in {"file_not_found", "empty_file"}:
                    result["missing_optional"].append(field)
                else:
                    result["corrupt_optional"].append(field)

        # Inspect optional original_frame_path stored in raw_metadata (Task 14B Section IV)
        try:
            _meta = json.loads(row["raw_metadata"] or "{}")
            orig_rel = _normalize_relative_path(_meta.get("original_frame_path")) if isinstance(_meta, dict) else None
        except Exception:
            orig_rel = None
        if orig_rel:
            orig_target = self._safe_output_path(orig_rel)
            if orig_target is None:
                result["files"]["original_frame_path"] = {"path": orig_rel, "exists": False, "readable": False, "reason": "invalid_path"}
                result["missing_optional"].append("original_frame_path")
            else:
                readable, dims, reason = verify_readable_image(orig_target)
                result["files"]["original_frame_path"] = {
                    "path": orig_rel,
                    "exists": orig_target.is_file(),
                    "readable": readable,
                    "size_bytes": int(orig_target.stat().st_size) if orig_target.is_file() else 0,
                    "dimensions": list(dims) if dims else None,
                    "reason": reason,
                }
                if not readable:
                    if reason in {"file_not_found", "empty_file"}:
                        result["missing_optional"].append("original_frame_path")
                    else:
                        result["corrupt_optional"].append("original_frame_path")
        else:
            result["files"]["original_frame_path"] = {"path": None, "exists": False, "readable": False, "reason": "not_provided"}

        if bool(row["test_only"]):
            status = "demo_exempt"
            healthy = True
        elif result["corrupt_required"]:
            status = "corrupt_evidence"
            healthy = False
        elif result["missing_required"]:
            status = "missing_evidence"
            healthy = False
        elif result["corrupt_optional"] or result["missing_optional"]:
            status = "partial_optional_issue"
            healthy = True
        else:
            status = "verified"
            healthy = True

        result["integrity_status"] = status
        result["healthy"] = healthy
        return result

    def row_to_dict(
        self,
        row: sqlite3.Row,
        *,
        public: bool = False,
        include_evidence_check: bool = False,
    ) -> dict[str, Any]:
        """Serialize a `violations` row safely (strictly redacting internal fields for public callers)."""
        try:
            metadata = json.loads(row["raw_metadata"] or "{}")
            if not isinstance(metadata, dict):
                metadata = {}
        except Exception:
            metadata = {}

        ocr_details = metadata.get("ocr_details") if isinstance(metadata.get("ocr_details"), dict) else {}
        raw_ocr = metadata.get("raw_ocr") or ocr_details.get("raw_ocr") or row["plate"] or "UNKNOWN"
        plate_classification = metadata.get("plate_classification") or ocr_details.get("plate_classification")
        plate_reason_code = metadata.get("plate_reason_code") or ocr_details.get("plate_reason_code")
        created_at = metadata.get("created_at") or metadata.get("recorded_at") or row["violation_time"]
        updated_at = metadata.get("updated_at") or created_at
        signal_state_at_crossing = metadata.get("signal_state_at_crossing") or row["light_state"]

        if public:
            safe_metadata = (
                {"demo_illustration_url": metadata.get("demo_illustration_url")}
                if metadata.get("demo_illustration_url")
                else {}
            )
            return {
                "id": row["id"],
                "plate": row["plate"],
                "vehicle_type": row["vehicle_type"],
                "camera_id": row["camera_id"],
                "location": row["location"],
                "violation_time": row["violation_time"],
                "reason": row["reason"],
                "light_state": row["light_state"],
                "confidence": row["confidence"],
                "source_path": None,
                "result_path": None,
                "status": row["status"],
                "session_id": None,
                "frame_index": None,
                "source_timestamp_seconds": row["source_timestamp_seconds"],
                "crossing_timestamp_seconds": row["crossing_timestamp_seconds"],
                "confirmation_timestamp_seconds": row["confirmation_timestamp_seconds"],
                "crossing_frame_index": None,
                "confirmation_frame_index": None,
                "track_id": None,
                "evidence_path": None,
                "vehicle_crop_path": None,
                "plate_crop_path": None,
                "test_only": bool(row["test_only"]),
                "demo_event_code": row["demo_event_code"],
                "metadata": safe_metadata,
                "demo_illustration_url": metadata.get("demo_illustration_url"),
            }

        # Admin view: sanitize source/result paths so OS absolute prefixes are never leaked over API.
        raw_src = row["source_path"]
        safe_src = raw_src if (not raw_src or str(raw_src).startswith("camera://")) else Path(str(raw_src)).name
        raw_res = row["result_path"]
        safe_res = Path(str(raw_res)).name if raw_res else None

        payload: dict[str, Any] = {
            "id": row["id"],
            "plate": row["plate"],
            "raw_ocr": raw_ocr,
            "plate_classification": plate_classification,
            "plate_reason_code": plate_reason_code,
            "vehicle_type": row["vehicle_type"],
            "camera_id": row["camera_id"],
            "location": row["location"],
            "violation_time": row["violation_time"],
            "created_at": created_at,
            "updated_at": updated_at,
            "reason": row["reason"],
            "light_state": row["light_state"],
            "signal_state_at_crossing": signal_state_at_crossing,
            "confidence": row["confidence"],
            "source_path": safe_src,
            "result_path": safe_res,
            "status": row["status"],
            "session_id": row["session_id"],
            "frame_index": row["frame_index"],
            "source_timestamp_seconds": row["source_timestamp_seconds"],
            "crossing_timestamp_seconds": row["crossing_timestamp_seconds"],
            "confirmation_timestamp_seconds": row["confirmation_timestamp_seconds"],
            "crossing_frame_index": row["crossing_frame_index"],
            "confirmation_frame_index": row["confirmation_frame_index"],
            "track_id": row["track_id"],
            "evidence_path": _normalize_relative_path(row["evidence_path"]),
            "original_frame_path": _normalize_relative_path(metadata.get("original_frame_path")),
            "vehicle_crop_path": _normalize_relative_path(row["vehicle_crop_path"]),
            "plate_crop_path": _normalize_relative_path(row["plate_crop_path"]),
            "violation_video_path": safe_res,
            "corridor_id": metadata.get("corridor_id"),
            "stop_line_id": metadata.get("stop_line_id"),
            "signal_cluster_id": metadata.get("signal_cluster_id"),
            "ocr_confidence": metadata.get("ocr_confidence") if metadata.get("ocr_confidence") is not None else ocr_details.get("ocr_confidence"),
            "ocr_validation_status": metadata.get("ocr_validation_status") or ocr_details.get("validation_status"),
            "verification_status": row["status"],
            "evidence_integrity_status": metadata.get("evidence_integrity_status", "unknown"),
            "event_dedup_key": metadata.get("event_dedup_key"),
            "stop_line_coords": metadata.get("stop_line_coords"),
            "geometry_source": metadata.get("geometry_source"),
            "geometry_confirmation_state": metadata.get("geometry_confirmation_state"),
            "test_only": bool(row["test_only"]),
            "demo_event_code": row["demo_event_code"],
            "metadata": metadata,
            "demo_illustration_url": metadata.get("demo_illustration_url"),
        }
        if include_evidence_check:
            payload["evidence_check"] = self.inspect_evidence_integrity(row)
        return payload

    def query_admin_violations(
        self,
        *,
        plate: str | None = None,
        camera_id: str | None = None,
        status: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        include_demo: bool = True,
        include_evidence_check: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Query violation records for Admin with filtering by plate, camera, time range, status."""
        self._init_db()
        clauses: list[str] = []
        params: list[Any] = []
        if not include_demo:
            clauses.append("test_only = 0")
        if camera_id and str(camera_id).strip():
            clauses.append("camera_id = ?")
            params.append(str(camera_id).strip())
        if status and str(status).strip().lower() != "all":
            st = str(status).strip().lower()
            if st not in VALID_VIOLATION_STATUSES:
                raise ValueError(f"Trạng thái lọc không hợp lệ: {status}")
            clauses.append("lower(status) = ?")
            params.append(st)

        sql = "SELECT * FROM violations"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC"

        with self._get_db() as connection:
            rows = connection.execute(sql, params).fetchall()

        start_ts = _parse_iso_timestamp(start_time) if start_time else None
        end_ts = _parse_iso_timestamp(end_time) if end_time else None
        plate_query = str(plate or "").strip().upper()
        plate_norm = self._normalize_plate(plate_query) if plate_query else ""

        filtered: list[dict[str, Any]] = []
        for row in rows:
            if plate_query:
                row_plate = str(row["plate"] or "").upper()
                row_norm = self._normalize_plate(row_plate)
                if plate_query == "UNKNOWN":
                    if row_plate != "UNKNOWN":
                        continue
                else:
                    if plate_query not in row_plate and (plate_norm == "UNKNOWN" or row_norm != plate_norm):
                        continue
            if start_ts is not None or end_ts is not None:
                row_ts = _parse_iso_timestamp(row["violation_time"])
                if row_ts is None:
                    continue
                if start_ts is not None and row_ts < start_ts:
                    continue
                if end_ts is not None and row_ts > end_ts:
                    continue
            filtered.append(self.row_to_dict(row, public=False, include_evidence_check=include_evidence_check))

        safe_offset = max(0, int(offset))
        safe_limit = max(1, min(500, int(limit)))
        return filtered[safe_offset:safe_offset + safe_limit]

    def get_violation_by_id(
        self,
        violation_id: int,
        *,
        include_evidence_check: bool = True,
    ) -> dict[str, Any] | None:
        self._init_db()
        with self._get_db() as connection:
            row = connection.execute("SELECT * FROM violations WHERE id = ?", (int(violation_id),)).fetchone()
        if row is None:
            return None
        return self.row_to_dict(row, public=False, include_evidence_check=include_evidence_check)

    def get_violation_evidence(self, violation_id: int) -> dict[str, Any] | None:
        self._init_db()
        with self._get_db() as connection:
            row = connection.execute("SELECT * FROM violations WHERE id = ?", (int(violation_id),)).fetchone()
        if row is None:
            return None
        check = self.inspect_evidence_integrity(row)
        try:
            metadata = json.loads(row["raw_metadata"] or "{}")
        except Exception:
            metadata = {}
        return {
            **check,
            "camera_id": row["camera_id"],
            "track_id": row["track_id"],
            "plate": row["plate"],
            "vehicle_type": row["vehicle_type"],
            "status": row["status"],
            "frame_index": row["frame_index"],
            "crossing_frame_index": row["crossing_frame_index"],
            "confirmation_frame_index": row["confirmation_frame_index"],
            "violation_time": row["violation_time"],
            "signal_state_at_crossing": metadata.get("signal_state_at_crossing") if isinstance(metadata, dict) else row["light_state"],
            "corridor_id": metadata.get("corridor_id") if isinstance(metadata, dict) else None,
            "stop_line_id": metadata.get("stop_line_id") if isinstance(metadata, dict) else None,
            "signal_cluster_id": metadata.get("signal_cluster_id") if isinstance(metadata, dict) else None,
            "original_frame_path": _normalize_relative_path(metadata.get("original_frame_path")) if isinstance(metadata, dict) else None,
            "video_evidence": Path(str(row["result_path"])).name if row["result_path"] else None,
            "geometry_source": metadata.get("geometry_source") if isinstance(metadata, dict) else None,
        }

    def update_violation_status(self, violation_id: int, new_status: str) -> dict[str, Any]:
        status = str(new_status or "").strip().lower()
        if status not in VALID_VIOLATION_STATUSES:
            raise ValueError("Trạng thái phải là ai_detected, pending, verified, rejected hoặc processed.")
        self._init_db()
        with self._write_lock:
            with self._get_db() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    row = connection.execute("SELECT * FROM violations WHERE id = ?", (int(violation_id),)).fetchone()
                    if row is None:
                        connection.rollback()
                        raise KeyError("Không tìm thấy hồ sơ.")
                    if int(row["test_only"] or 0) == 1 and status in {"verified", "processed"}:
                        connection.rollback()
                        raise PermissionError("Hồ sơ mô phỏng không thể được xác minh như vi phạm thực tế.")
                    current_status = str(row["status"] or "pending").strip().lower()
                    if current_status == status:
                        connection.rollback()
                        raise ValueError(
                            f"Hồ sơ #{int(violation_id)} hiện đã ở trạng thái '{status}', không cần cập nhật trùng lặp."
                        )
                    if status in {"verified", "rejected"} and current_status not in {"pending", "ai_detected"}:
                        connection.rollback()
                        raise ValueError(
                            f"Không thể chuyển hồ sơ #{int(violation_id)} từ trạng thái '{current_status}' sang '{status}'. "
                            "Chỉ hồ sơ đang chờ xác minh (pending) mới được xác minh hoặc bác bỏ."
                        )
                    if status in {"verified", "processed"} and int(row["test_only"] or 0) == 0:
                        check = self.inspect_evidence_integrity(row)
                        if not check["healthy"]:
                            connection.rollback()
                            raise ValueError(
                                f"Không thể chuyển hồ sơ sang '{status}' khi bằng chứng bắt buộc bị thiếu hoặc hỏng ({check['integrity_status']})."
                            )
                    try:
                        meta = json.loads(row["raw_metadata"] or "{}")
                        if not isinstance(meta, dict):
                            meta = {}
                    except Exception:
                        meta = {}
                    meta["updated_at"] = _utc_now_iso()
                    connection.execute(
                        "UPDATE violations SET status = ?, raw_metadata = ? WHERE id = ?",
                        (status, json.dumps(_json_safe(meta), ensure_ascii=False), int(violation_id)),
                    )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
        return {"id": int(violation_id), "status": status, "updated_at": meta["updated_at"]}

    def delete_violation(self, violation_id: int) -> dict[str, Any]:
        """Delete a violation row and remove ONLY evidence files not referenced by any other record."""
        self._init_db()
        with self._write_lock:
            with self._get_db() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    row = connection.execute(
                        "SELECT evidence_path, vehicle_crop_path, plate_crop_path FROM violations WHERE id = ?",
                        (int(violation_id),),
                    ).fetchone()
                    if row is None:
                        connection.rollback()
                        raise KeyError("Không tìm thấy hồ sơ.")
                    connection.execute("DELETE FROM violations WHERE id = ?", (int(violation_id),))
                    deleted_files = self._safe_delete_unreferenced(
                        connection,
                        [row["evidence_path"], row["vehicle_crop_path"], row["plate_crop_path"]],
                    )
                    connection.commit()
                    return {"id": int(violation_id), "deleted_files": deleted_files}
                except Exception:
                    connection.rollback()
                    raise

    def reconcile_evidence(self, *, cleanup_tmp_files: bool = True) -> dict[str, Any]:
        """Reconcile DB violation rows against filesystem evidence and clean stale `.tmp` files.

        - Flags DB records whose required evidence files are missing or corrupt
          (`evidence_integrity_status = 'missing_evidence' | 'corrupt_evidence'`).
        - Never deletes any file referenced by an active DB violation row.
        - Safely removes leftover `.tmp*` staging files inside `OUTPUT_DIR/evidence/`.
        """
        self._init_db()
        checked = 0
        healthy = 0
        flagged: list[dict[str, Any]] = []
        cleaned_tmp: list[str] = []

        with self._write_lock:
            with self._get_db() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    rows = connection.execute("SELECT * FROM violations WHERE test_only = 0 ORDER BY id ASC").fetchall()
                    now_iso = _utc_now_iso()
                    for row in rows:
                        checked += 1
                        check = self.inspect_evidence_integrity(row)
                        try:
                            meta = json.loads(row["raw_metadata"] or "{}")
                            if not isinstance(meta, dict):
                                meta = {}
                        except Exception:
                            meta = {}
                        prev_status = meta.get("evidence_integrity_status")
                        new_integrity = check["integrity_status"]
                        if check["healthy"]:
                            healthy += 1
                        else:
                            flagged.append({
                                "violation_id": int(row["id"]),
                                "camera_id": row["camera_id"],
                                "integrity_status": new_integrity,
                                "missing_required": check["missing_required"],
                                "corrupt_required": check["corrupt_required"],
                            })
                        if prev_status != new_integrity:
                            meta["evidence_integrity_status"] = new_integrity
                            meta["last_reconciled_at"] = now_iso
                            meta["updated_at"] = now_iso
                            connection.execute(
                                "UPDATE violations SET raw_metadata = ? WHERE id = ?",
                                (json.dumps(_json_safe(meta), ensure_ascii=False), int(row["id"])),
                            )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise

            if cleanup_tmp_files:
                evidence_root = self._get_output_dir() / "evidence"
                if evidence_root.is_dir():
                    for candidate in evidence_root.rglob("*.tmp*"):
                        if candidate.is_file() and candidate.name.startswith("."):
                            try:
                                rel = str(candidate.relative_to(self._get_output_dir())).replace("\\", "/")
                                candidate.unlink()
                                cleaned_tmp.append(rel)
                            except OSError:
                                pass

        return {
            "checked_records": checked,
            "healthy_records": healthy,
            "flagged_records": flagged,
            "flagged_count": len(flagged),
            "cleaned_tmp_files": cleaned_tmp,
        }
