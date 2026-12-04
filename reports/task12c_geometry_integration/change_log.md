# TASK 12C — CHANGE LOG

## Scope
- **Modified production files (2):**
  1. `source/media_analysis.py`
  2. `app.py`
- **Added test file (1):** `tests/test_task12c_geometry_integration.py` (15 mandatory unit & integration seam tests)
- **Backups before edit:** `.codex_backups/task12c_before/app.py`, `.codex_backups/task12c_before/source/media_analysis.py` (plus untouched snapshots of `stop_line_geometry.py`, `vehicle_zones.py`, `violation_engine.py`)
- **Protected files untouched (`43/43` SHA-256 unchanged):** YOLO-A/B/C/D checkpoints (`models/yoloA..D/best.pt`), production DB (`data/traffic_evidence.db`), OCR & Validator (`source/plate_validator.py`), Task 10A (`source/camera_config_service.py`), Task 11A (`source/violation_record_service.py`), `source/violation_engine.py`, `source/vehicle_zones.py`, `source/track_ledger.py`, `source/stop_line_geometry.py`, UI (`templates/index.html`), and all Task 12A/12B algorithms & tests.

---

## Detailed Changes

### 1. `source/media_analysis.py` — Single-Source Geometry Decision Gate Contract
- Added frozen dataclass `GeometryDecision` and authoritative evaluator `evaluate_geometry_decision(context: MediaAnalysisContext) -> GeometryDecision`:
  - Separates per-component statuses (`component_statuses`: `vehicle_detection_roi`, `signal_roi`, `lane_roi`, `allowed_direction`, `stop_line`) from overall confirmation state (`decision_state`: `AUTO_CONFIRMED`, `ADMIN_CONFIRMED`, `NEEDS_CONFIRMATION`, `INSUFFICIENT_DATA`) and `confirmation_source` (`auto_geometry`, `admin_upload_confirmation`, `unconfirmed`).
  - Explicitly computes independent runtime gates:
    - `geometry_confirmed`
    - `signal_roi_confirmed` (strictly requires `geometry_confirmed`, concrete `signal_roi`, `validated`/`confirmed` status, and zero signal cluster / corridor-association ambiguity)
    - `detection_roi_enforced` (strictly requires `geometry_confirmed` and validated/confirmed `vehicle_detection_roi`)
    - `lane_roi_enforced` (strictly requires `geometry_confirmed` and validated/confirmed `lane_roi`)
    - `stop_line_ready` (strictly requires `geometry_confirmed`, validated/confirmed `stop_line`, non-parallel/non-degenerate segment, and not crosswalk/ambiguous)
    - `direction_ready` (strictly requires `geometry_confirmed`, valid `allowed_direction`, non-missing auto-geometry `direction_vector`, consistent vector direction, and no opposing corridor conflict)
    - `is_violation_ready` (conjunction of all gates + zero conflicts)
    - `blocking_reasons` (explicit machine-readable list explaining why readiness is blocked)
- Wired `MediaAnalysisContext.decision_gate`, `MediaAnalysisContext.decision_state`, and `MediaAnalysisContext.is_violation_ready` directly to `evaluate_geometry_decision(self)` so there is zero divergence across callers.
- Serialized `"geometry_decision": gate.as_dict()` in `MediaAnalysisContext.as_dict()` (fully backward compatible with existing keys).

### 2. `app.py` — Pipeline Integration Fixes (`process_video`)
- Imported `evaluate_geometry_decision` from `source.media_analysis`.
- **Upload / Public Analysis path (`source_mode == "upload"`):**
  - Consumes `gate = evaluate_geometry_decision(media_context)` as the single source of truth for `violation_ready`, `geometry_confirmed`, `signal_roi_confirmed`, `StopLineConfig.enabled`, and `persist_events`.
  - **Fixed unconfirmed Vehicle Detection ROI / perspective drop bug:** Previously, even when `geometry_confirmed` was `False`, `app.py` still passed unconfirmed 24-frame `road_y_min_ratio` and `enable_perspective_filter=True` into `DetectionFilter`, causing valid vehicles in the upper 45% of Public Analysis videos to be rejected as `"above_road_surface"` or `"far_background_perspective"` before ByteTrack. Now, when `not (geometry_confirmed and gate.detection_roi_enforced and gate.lane_roi_enforced)`, `app.py` explicitly sets `vehicle_detection_roi=None`, `lane_roi=None`, `corridor_rois=()`, `road_y_min_ratio=None`, and `enable_perspective_filter=False` — preserving valid vehicle detections in Public Analysis while keeping `ViolationEngine` disabled (`StopLineConfig.enabled=False`).
  - When `geometry_confirmed` (`AUTO_CONFIRMED` or `ADMIN_CONFIRMED`), full spatial ROI & perspective filtering remains enforced.
- **Live Camera path (`source_mode == "camera"`):**
  - Tightened `signal_roi_confirmed` so a partially configured camera zone (e.g., `signal_roi` present while `stop_line_configured=False` or `lane_roi`/`allowed_direction` missing) can no longer claim `signal_roi_confirmed=True` — stays fail-closed while preserving 100% of Admin-confirmed Live Camera behavior and Task 10A `LiveCameraRuntimeManager` snapshots.
- Exposed `"geometry_decision"` in the returned `process_video` result dictionary for full auditability.

### 3. `tests/test_task12c_geometry_integration.py` — 15 Mandatory Unit & Seam Integration Tests
Added 15 tests verifying every required decision state, signal confirmation gate, unconfirmed detection ROI retention seam (`process_video` + `DetectionFilter`), direction vector / conflict blocking, missing signal state blocking (`ViolationEngine`), bidirectional Upload ↔ Live Camera isolation on real temporary SQLite DB, and partial-camera fail-closed gating.
