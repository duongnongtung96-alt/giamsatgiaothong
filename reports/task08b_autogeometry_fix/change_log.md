# TASK 08B — CHANGE LOG (CONTROLLED AUTOGEOMETRY FIX)

**Date:** 2026-11-23  
**Backup Location:** `.codex_backups/task08b_before/`  
**Scope:** Narrow, independently rollbackable patches across **2 production files** (`source/media_analysis.py`, `app.py`) and **1 new test file** (`tests/test_task08b_autogeometry_fixes.py`). Zero changes to YOLO checkpoints, DB schema, production DB, Validator (`source/plate_validator.py`), OCR, tracking, ViolationEngine, RBAC, or UI templates.

---

## 1. Modified Production Files

### A. `source/media_analysis.py`

| Change Area | Functions / Symbols | Reason (Task 08B Item) | Callers Affected |
|---|---|---|---|
| **Context schema & serialization** | `MediaAnalysisContext.corridor_directions`, `MediaAnalysisContext.as_dict()`, `confirm_media_context()` | **P0-2 / P0-3:** Expose all primary and secondary corridors (`direction`, `direction_vector`, `confidence`, `track_count`, `frame_count`, `corridor_agreement`, `status`) consistently between runtime context and JSON artifacts. | `estimate_upload_context()`, `write_geometry_artifacts()`, `app.py` upload status payload |
| **Partial-validated `decision_state` bugfix** | `MediaAnalysisContext.decision_state` | **P0-1:** Previously, if some components reached `validated` while remaining components were `unknown` (with no `estimated`/`candidate`), `decision_state` erroneously fell through to `INSUFFICIENT_DATA` instead of `NEEDS_CONFIRMATION`. Now any partial `confirmed`/`validated`/`estimated`/`candidate` state cleanly yields `NEEDS_CONFIRMATION`, while `AUTO_CONFIRMED` still requires ALL 5 components `>= 0.85`. | `MediaAnalysisContext.is_violation_ready`, `app.py` (`process_video`, `_enqueue_upload_job`) |
| **Multi-frame `direction_vector` generator** | `_compute_direction_vector_from_tracks()` | **P0-3:** Computes source-frame pixel segment `[x1, y1, x2, y2]` + normalized unit vector `(ux, uy)` + consistency `R` strictly from multi-frame trajectories (`>= 3` tracks, `>= 3` obs, straightness `>= 0.65`, consistency `>= 0.70`, matches cardinal label). Returns `None` on static, zero-displacement, insufficient, or noisy tracks (never fabricates). | `_build_corridors_for_direction()`, `estimate_upload_context()` |
| **Per-corridor grouping & local agreement** | `_track_in_polygon_bounds()`, `_build_corridors_for_direction()`, `_candidate_lane_geometry()` | **P0-2:** Groups multi-frame tracks into corridors across ALL directional families (`up`, `down`, `left`, `right`) without dropping secondary branches. Computes corridor-local agreement against tracks inside each corridor's spatial footprint; assigns independent per-corridor `status` (`validated`/`candidate`/`pending`/`unknown`) so strong corridors never auto-confirm weak corridors. | `estimate_upload_context()` |
| **Independent Signal ROI evaluation** | `estimate_upload_context()` (signal clustering & scoring block) | **P0-1:** Adds `position_stability`, `state_stability`, `observed_classes`, `size_position_plausibility`, and `cluster_separation` (`ambiguous_competing_clusters`). Allows `signal_roi` to validate independently when `lane_candidate is None` under strict multi-frame/state/plausibility/non-ambiguity gates while still enforcing lane alignment whenever `lane_candidate` exists. | `estimate_upload_context()` |
| **Independent Stop-line evaluation & YOLO-D protection** | `_cluster_horizontal_lines()`, `_cluster_vertical_lines()`, `_merge_double_edge_lines()`, `_evaluate_stop_line_candidate()`, `estimate_upload_context()` | **P0-1 / Section H:** Adds `position_stability`, `orientation_stability`, `vehicle_region_overlap`, and `frame_border_edge` rejection (`y <= 0.03` or `>= 0.97`). Removes `lane_roi` as sole mandatory gate when `allowed_direction` + trajectory crossing + vehicle-region overlap + stability hold, while strictly keeping `candidate` (never `validated`) whenever movement-direction correlation is absent. Ensures rejected/noisy YOLO-D proposals never override eligible Hough candidates. | `estimate_upload_context()`, `test_media_analysis_context.py` |

### B. `app.py`

| Change Area | Functions / Symbols | Reason (Task 08B Item) | Callers Affected |
|---|---|---|---|
| **Tighten `signal_roi_confirmed` on upload** | `process_video()` (`source_mode == "upload"` branch, ~L3404-3455) | **P0-4:** Removes the `or geometry_status["signal_roi"] in {"confirmed", "validated"}` bypass. Now `signal_roi_confirmed` is `True` for uploads **only** when `media_context.decision_state in {"AUTO_CONFIRMED", "ADMIN_CONFIRMED"}` AND `signal_roi` is `confirmed`/`validated`. Unconfirmed uploads pass `signal_roi_confirmed=False, signal_roi=None`. Live Camera (`source_mode="camera"`, `_live_camera_processor`) is untouched. | `process_video()`, `_enqueue_upload_job()`, `confirm_upload_geometry()` |
| **Gate unconfirmed `vehicle_detection_roi` / corridors in `DetectionFilter`** | `process_video()` (`source_mode == "upload"` branch, ~L3430-3455) | **P1:** When `decision_state not in {"AUTO_CONFIRMED", "ADMIN_CONFIRMED"}`, passes `vehicle_detection_roi=None, lane_roi=None, corridor_rois=()` to `DetectionFilter` and `VehicleZoneFilter` (safe full-frame + perspective road-surface fallback) so narrow 24-frame envelopes never drop valid edge vehicles during Public Analysis, while `StopLineConfig.enabled=False` prevents any violation. Confirmed uploads (`ADMIN_CONFIRMED`/`AUTO_CONFIRMED`) and Live Camera Admin zones remain strictly enforced. | `process_video()` → `DetectionFilter`, `VehicleZoneFilter` |

---

## 2. New Test File Added

- `tests/test_task08b_autogeometry_fixes.py` — `8` focused unit & integration tests covering both positive (valid promotion/generation) and negative (rejection/safety) paths for P0-1, P0-2, P0-3, P0-4, P1, and YOLO-D/Hough fallback.

## 3. Protected Files Confirmed Unchanged

- `source/stop_line_geometry.py`, `source/plate_validator.py`, `tests/test_plate_validator.py`, `tests/test_media_analysis_context.py`, `tests/test_stop_line_geometry.py`, `tests/test_phase4b_pipeline.py`, `templates/index.html`, `models/yoloA..D/best.pt`, `data/traffic_evidence.db`, and all `reports/task08a_autogeometry_audit/*` artifacts.
