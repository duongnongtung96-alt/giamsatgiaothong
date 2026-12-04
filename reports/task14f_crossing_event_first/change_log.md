# TASK 14F — CHANGE LOG

## New Modules Added (3 production modules + 1 focused test file)

1. **`source/crossing_gate.py`**
   - Implemented `CrossingCandidate`, `CrossingGate`, and `CrossingGateRegistry` (one local crossing gate per confirmed approach).
   - Uses signed distance + segment projection parameter along arbitrary-angle stop-line segments (no global Y).
   - Maintains local pre-line / post-line observation strips, rejects tracks that start after the stop-line, requires `pre_count >= 2` and motion aligned with `allowed_direction`, and queries the per-frame signal timeline strictly at `crossing_frame_index`.
2. **`source/event_classifier.py`**
   - Implemented `verify_vehicle_class_on_crops()` (YOLO-A re-classification on event vehicle crops weighted by centrality and area) and `decide_event_vehicle()`.
   - Added non-motor / bicycle protection: because YOLO-A checkpoint classes are `{bus, car, motorbike, truck}` with no `bicycle` class, two-wheelers without YOLO-C plate evidence are marked `EXCLUDED_NON_MOTOR_UNVERIFIED` and excluded from motor-vehicle violation records.
3. **`source/stop_line_background.py`**
   - Implemented `estimate_stop_line_candidates(median_gray, ...)` using temporal-median road background + vertical top-hat + horizontal morphological opening + column solidity (`>= 0.80`) & slope filtering to propose solid stop-bar candidates while rejecting dashed crosswalk stripes.
4. **`tests/test_task14f_crossing_gate.py`**
   - Added 16 focused unit tests verifying `CrossingGate` geometry, slanted lines, started-after-line rejection, signal-at-crossing lookup, green-to-red transition protection, approach isolation, and `decide_event_vehicle` bicycle/non-motor protection.

## Existing Files Updated (3 production files)

5. **`source/media_analysis.py`**
   - Wired `estimate_stop_line_candidates()` from `source/stop_line_background.py` into `estimate_upload_context()` right after temporal `median_gray` computation, passing background-paint candidates through `_evaluate_stop_line_candidate()` so crosswalk/road/corridor gates apply uniformly.
6. **`app.py`**
   - Integrated `CrossingGateRegistry` into `process_traffic_frame()`, `process_video()`, and live camera runtime (`_LIVE_GATE_CACHE`).
   - Enforced local crossing-gate scope: vehicles outside an active approach's local gate (`not gate.in_zone(contact)`) are excluded (`outside_local_crossing_gate`) before `TrackLedger`, `CropBuffer`, and `ViolationEngine`.
   - Enforced event-first confirmation: `ViolationEngine` events must also be backed by `gate_candidate.is_red_light_crossing` and pass `verify_vehicle_class_on_crops()` + `decide_event_vehicle()`.
   - Fixed HUD signal contradiction (`display_signal_state`): when YOLO-B detects clear illuminated lamps of one consistent color (`conf >= 0.45`) on unconfirmed uploads, HUD displays that color instead of contradictory `UNKNOWN`, while keeping `ViolationEngine` strictly fail-closed.
   - Suppressed unconfirmed Road ROI / dashed candidate overlays from normal output video (moved strictly behind `show_debug_overlay=True`).
   - Added `crossing_gate` and `geometry_review` summaries to `process_video()` return payload.
   - Resolved static analyzer "possibly unbound" diagnostics around event verification variables.
7. **`templates/index.html`**
   - Hid technical debug summary (`Pipeline / OCR / Frame / Detection counts`) from public view (`#analysisSummary` renders technical debug only when `adminView === true`, showing only a concise geometry status notice on public unconfirmed uploads).

## Protected Assets Untouched
- All 13 YOLO checkpoints (`models/**/*.pt`), `data/traffic_evidence.db`, DB schema, `source/plate_validator.py`, and `source/violation_engine.py` remain untouched.
