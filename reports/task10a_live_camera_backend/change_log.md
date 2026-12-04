# TASK 10A — CHANGE LOG (LIVE CAMERA CONFIGURATION BACKEND)

**Date:** 2026-11-23  
**Backup Location:** `.codex_backups/task10a_before/`  
**Scope:** Backend-only implementation for per-camera geometry persistence, strict validation, Admin authorization, and thread-safe Live Camera runtime loading/reloading. Zero UI/HTML/CSS/JS changes, zero model/checkpoint changes, zero DB schema migrations on production DB, zero OCR/Validator/Upload AutoGeometry changes.

---

## 1. New Production Module Added

### `source/camera_config_service.py`
- **Validation (`validate_camera_id`, `validate_camera_geometry_payload`, `validate_loaded_camera_config`):**
  - Strictly validates `camera_id` regex (`^[A-Za-z0-9_.-]{1,64}$`), blocks reserved `PUBLIC-UPLOAD`.
  - Rejects `NaN`, `+Infinity`, `-Infinity`, booleans, and non-numeric values on every coordinate/ratio field (`stop_line_ratio`, `stop_line`, `stop_line_x1/y1/x2/y2`, `signal_roi`, `vehicle_detection_roi`/`road_roi`, `lane_roi`, `direction_vector`, `reference_width`, `reference_height`).
  - Rejects degenerate polygons (`< 3` distinct vertices, zero shoelace area), inverted rectangles, out-of-frame coordinates, and self-intersecting polygons (edge-crossing check).
  - Validates `direction` and `allowed_direction` strictly against `{"up", "down", "left", "right"}` BEFORE `direction_vector` applies canonical direction, and rejects stop-lines parallel to traffic direction via `StopLineConfig.oriented_distance()`.
  - Supports both explicit `stop_line: [x1, y1, x2, y2]` and legacy `stop_line_x1/y1/x2/y2` fields, plus `road_roi` alias for `vehicle_detection_roi`.
- **Persistence Service (`CameraConfigService`):**
  - Reuses the existing `camera_zones` SQLite table cleanly (no schema change needed).
  - Provides `list_cameras()`, `camera_exists()`, `get_camera_config(require_exists=...)`, `create_camera_config()`, `update_camera_config()`, `save_camera_config()`, `delete_camera_config()`.
  - Wraps every write in an explicit SQLite transaction with `rollback()` on any error — zero partial writes.
  - Enriches returned camera configs with `exists`, `config_version`, `updated_at` (from `established_at`), `stop_line`, `road_roi`, `geometry_status` (`CONFIRMED`/`INCOMPLETE`/`UNCONFIGURED`), and `geometry_confidence`.
- **Safe Runtime Manager (`LiveCameraRuntimeManager`, `CameraRuntimeSnapshot`, `CameraRuntimeBundle`):**
  - Maintains per-camera immutable `CameraRuntimeSnapshot` and isolated `DetectionFilter`, `VehicleZoneFilter`, `PreTrackByteTracker`, `VehicleTrackLedger`, `ViolationEngine`, `SignalStateSmoother`, `TrackCropBuffer` keyed strictly by `camera_id`.
  - Enforces confirmed geometry contract (`CONFIRMED` / `stop_line_configured=True`): incomplete or unconfigured cameras fail closed (`StopLineConfig(enabled=False)`, `signal_roi_confirmed=False`) so zero violations can occur.
  - Atomic reload (`notify_config_updated(camera_id)`, `reload_camera(camera_id)`): updates ONLY the target camera without touching other active cameras, never tears in-flight frames, and preserves the last known valid snapshot if a reload fails validation (recording `last_reload_error`).
  - Completely isolated from `UPLOAD_JOB_CONTEXTS` / upload AutoGeometry.

---

## 2. Modified Production File

### `app.py`
- Imported `CameraConfigService`, `LiveCameraRuntimeManager`, `validate_camera_id` from `source.camera_config_service`.
- Added `LIVE_CAMERA_STREAMS`, `LIVE_CAMERA_RUNTIME_MANAGER`, and `CAMERA_CONFIG_SERVICE` wired cleanly to `get_db_connection()`, `initialize_evidence_db()`, `scale_camera_zone()`, `scale_camera_roi()`, and `TrackCropBuffer()`.
- Replaced inline `get_camera_zone()` / `save_camera_zone()` with thin wrappers delegating to `CAMERA_CONFIG_SERVICE`, plus `list_camera_zones()`, `camera_zone_exists()`, `create_camera_zone()`, `update_camera_zone()`, `delete_camera_zone()`.
- Updated `_live_camera_processor(camera_id)` to acquire per-frame atomic `CameraRuntimeBundle` / immutable `CameraRuntimeSnapshot` from `LIVE_CAMERA_RUNTIME_MANAGER` (fixing stale-config and unconfirmed `signal_roi_confirmed` issues in live camera runtime).
- Added/enhanced Admin-protected REST endpoints:
  - `GET /api/camera-zones` (list all cameras)
  - `POST /api/camera-zones` (create new camera, `201` / `409` duplicate / `400` invalid)
  - `GET /api/camera-zones/<camera_id>` (`200` / `404` if not found)
  - `POST /api/camera-zones/<camera_id>` (backward-compatible upsert, `200` / `400`)
  - `PUT /api/camera-zones/<camera_id>` (strict update existing camera, `200` / `404` if not found / `400` invalid)
  - `DELETE /api/camera-zones/<camera_id>` (`200` / `404` if not found)
  - `POST /api/live-camera/reload` (Admin explicit safe runtime reload per camera, `200` / `404` / `400`)
- Updated `start_live_camera()` / `stop_live_camera()` to cleanly reset per-camera runtime bundles in `LIVE_CAMERA_RUNTIME_MANAGER` and track `LIVE_CAMERA_STREAMS[camera_id]`.

---

## 3. New Test File Added

- `tests/test_task10a_live_camera_backend.py` — Covers all 14 mandatory persistence, validation, authorization, multi-camera isolation, restart/reload, in-flight snapshot safety, corrupted-reload recovery, and upload-isolation scenarios against a real isolated temporary SQLite DB.

## 4. Protected Files Confirmed Unchanged

- `source/media_analysis.py`, `source/stop_line_geometry.py`, `source/plate_validator.py`, `source/vehicle_zones.py`, `source/violation_engine.py`, `source/track_ledger.py`, `source/live_camera.py`, `templates/index.html`, `models/yoloA..D/best.pt`, `data/traffic_evidence.db`, and all Task 08A/08B reports.
