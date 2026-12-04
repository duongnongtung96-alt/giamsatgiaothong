# TASK 11A — CHANGE LOG (VIOLATION RECORD & EVIDENCE MANAGEMENT BACKEND)

**Date:** 2026-11-23  
**Backup Location:** `.codex_backups/task11a_before/`  
**Scope:** Backend-only implementation for violation record lifecycle, P0 cross-session/reconnect/retry deduplication, atomic evidence staging & compensation, DB↔filesystem reconciliation, and Admin retrieval/filtering APIs. Zero UI/HTML/CSS/JS edits, zero YOLO/checkpoint/Validator/AutoGeometry/production-DB schema changes.

---

## 1. New Production Module Added

### `source/violation_record_service.py`
- **Atomic Evidence Writing & Real OpenCV Verification (`verify_readable_image`, `write_evidence_image_atomic`):**
  - Writes image bytes to a unique hidden `.tmp` file in the target directory, verifies non-empty decode via `cv2.imdecode`, then atomically promotes via `os.replace()`. Cleans up temp files on any failure.
- **Deterministic Cross-Session Deduplication (`compute_event_dedup_key`, `_find_duplicate_locked`):**
  - Serializes check-then-insert under `threading.RLock()` + SQLite `BEGIN IMMEDIATE` transaction.
  - Checks 3 layers in order: `(session_id, vehicle_journey_id)`, `(session_id, track_id)`, and cross-session/reconnect/re-run `event_dedup_key` scoped strictly by `camera_id` + source + entity (`journey_id` or `track_id`) + crossing timestamp/frame bucket (works reliably even when OCR is `UNKNOWN` and never collides across `CAM-A` vs `CAM-B`).
- **Staged Evidence Bundle & Compensation (`stage_evidence_bundle`, `cleanup_staged_bundle`):**
  - Generates collision-free filenames (`{camera_id}_{entity}_frame_{frame}_{nonce}.jpg`) so two violations never overwrite or share files.
  - Compensates (deletes) newly staged files automatically if DB write fails OR if the event deduplicates against an existing DB row.
  - Validates BOTH required artifacts (`evidence_path`, `vehicle_crop_path`) AND optional `plate_crop_path` via real OpenCV decode before DB commit.
- **Status Lifecycle & Metadata (`record_violation`, `update_violation_status`, `row_to_dict`):**
  - Reuses the existing `violations` table (no schema change on production DB).
  - Persists `raw_ocr`, `plate_classification`, `plate_reason_code`, `signal_state_at_crossing`, `event_dedup_key`, `created_at`, `updated_at`, `evidence_integrity_status`, and geometry metadata cleanly inside `raw_metadata` and exposes them in Admin responses (while strictly redacting internal fields for public callers and sanitizing OS absolute paths).
  - Supports lifecycle statuses `ai_detected`, `pending`, `verified`, `rejected`, `processed`; blocks promoting demo records (`403`) or records with missing/corrupt evidence (`400`) to `verified`/`processed`.
- **Reconciliation & Safe Delete (`inspect_evidence_integrity`, `reconcile_evidence`, `delete_violation`):**
  - Reconciles DB rows against disk via real OpenCV decode, flagging missing/corrupt required evidence (`missing_evidence` / `corrupt_evidence`), safely deleting only stale `.tmp*` staging files, and NEVER deleting files still referenced by any DB violation row.
- **Admin Retrieval & Filtering (`query_admin_violations`, `get_violation_by_id`, `get_violation_evidence`):**
  - Filters by `plate` (including `UNKNOWN`), `camera_id`, `status`, `start_time` / `end_time`, `include_demo`, `limit`, `offset`, with optional live OpenCV evidence integrity checks.

---

## 2. Modified Production File

### `app.py`
- Imported `ViolationRecordService` and `write_evidence_image_atomic` from `source.violation_record_service`.
- Added `VIOLATION_RECORD_SERVICE` wired to `get_db_connection`, `initialize_evidence_db`, `OUTPUT_DIR`, `safe_output_path`, `normalize_plate`, `validate_vietnamese_plate`, `demo_mode_enabled`, and `write_evidence_image`.
- Delegated `_violation_row_to_dict`, `record_violation`, `write_evidence_image`, `admin_review_violation`, and `admin_delete_violation` cleanly to `VIOLATION_RECORD_SERVICE`.
- Updated `_live_camera_processor` and `process_video` to use `stage_evidence_bundle()` + `record_violation(..., staged_bundle=staged)` for atomic collision-free evidence storage and automatic DB-failure/duplicate compensation.
- Added Admin-protected retrieval & reconciliation endpoints (`403` for Guest/Customer):
  - `GET /api/admin/violations` (filter by plate, camera_id, status, start_time, end_time)
  - `GET /api/admin/violations/<int:violation_id>`
  - `GET /api/admin/violations/<int:violation_id>/evidence`
  - `POST /api/admin/violations/reconcile`
- Updated `get_admin_overview()` to also track `ai_detected` and `processed` counts.

---

## 3. New Test File Added

- `tests/test_task11a_violation_evidence_backend.py` — Covers all 15 mandatory scenarios + real `ViolationEngine → ViolationRecordService → Evidence Storage → SQLite → Retrieval API` integration on isolated temp DB and temp evidence dir.

## 4. Protected Files Confirmed Unchanged

- `source/plate_validator.py`, `source/media_analysis.py`, `source/stop_line_geometry.py`, `source/camera_config_service.py`, `source/violation_engine.py`, `source/track_ledger.py`, `source/vehicle_zones.py`, `templates/index.html`, `models/yoloA..D/best.pt`, `data/traffic_evidence.db`, and all Task 08A/08B/10A reports.
