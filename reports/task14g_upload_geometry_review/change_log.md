# TASK 14G — CHANGE LOG

## Files Modified (2 production files + 1 focused test file)

1. **`app.py`**
   - Added `_build_geometry_review_bundle(context)` producing the 10-component Geometry Review payload (`road_roi`, `road_topology`, `approaches`, `lane_roi`, `allowed_direction`, `signal_roi`, `signal_clusters`, `stop_line_candidate`, `stop_line_confirmed`, `crosswalks`, `post_line_violation_region`, `component_statuses`, `limitations`).
   - Added `_stop_line_overlaps_crosswalk(stop_line, context)` rejecting user-submitted stop-lines placed inside detected pedestrian crosswalks.
   - Added `_cleanup_job_reprocess_artifacts(job_id, clear_db=...)` removing stale evidence crops and prior DB rows for `session_id = job_id` before reprocessing from frame 0 (preventing duplicate violation records).
   - Added explicit 6-state `workflow_state` machine on upload jobs (`processing`, `geometry_review_required`, `awaiting_geometry_confirmation`, `ready_for_enforcement`, `completed`, `failed`), ensuring unconfirmed upload jobs are never marked `completed`.
   - Added `POST /api/jobs/<job_id>/geometry/confirm` (sharing validated core logic with `/api/jobs/<job_id>/confirm-geometry`) supporting both Admin and public session job owners (strictly scoped to their own job, never writing to DB on public analysis, never modifying Live Camera configuration), validating frame bounds & crosswalk exclusion, storing confirmed geometry per upload job, and reprocessing the original uploaded video from frame 0 with fresh ByteTrack, `VehicleTrackLedger`, `CrossingGateRegistry`, `SignalStateSmoother`, and `ViolationEngine` state.
   - Updated `process_video()` to stage session-scoped evidence bundles (`vehicle_crop`, `plate_crop`, `annotated`, `original_frame`) for confirmed upload runs even when `persist_events=False`, while keeping DB writes strictly gated by `persist_events=True`.
   - Updated `_public_job_payload()` and `/results/<path:filename>` to safely expose `workflow_state`, `geometry_review`, `reprocess_count`, full confirmed `violation_events` metadata, and session-owned `/results/evidence/<job_id>/*.jpg` images.

2. **`templates/index.html`**
   - Added interactive **Geometry Review UI** (`#uploadGeometryReview`, `#geometryReviewCanvas`) displaying Road ROI, Road Topology, Lane/Approach boundaries, Allowed Direction selector, Signal ROI, Crosswalks, Post-line Violation Region preview, and draggable Stop-line endpoints (solid orange `Đề xuất vạch dừng` before confirmation -> solid red `Vạch dừng` after confirmation).
   - Wired `#confirmUploadGeometryBtn` to call `POST /api/jobs/<job_id>/geometry/confirm` and automatically resume polling as the video reprocesses from frame 0, then render the confirmed video and Violation-Only Result Table (`Kết quả nhận diện giao thông`).

3. **`tests/test_task14g_upload_geometry_review.py`**
   - Added 3 focused tests covering Geometry Review UI HTML contract, `/api/jobs/<job_id>/geometry/confirm` access control / frame-bounds / crosswalk validation, and reprocess duplicate-prevention cleanup.

## Protected Assets Untouched
- All 13 YOLO checkpoints (`models/**/*.pt`), `data/traffic_evidence.db`, Live Camera DB configurations, `source/plate_validator.py`, and `source/violation_engine.py` remain untouched.
