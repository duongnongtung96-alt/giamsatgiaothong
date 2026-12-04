# TASK 12B — CHANGE LOG

## Scope
- **Modified production files (2):**
  1. `source/stop_line_geometry.py`
  2. `source/media_analysis.py`
- **Added test file (1):** `tests/test_task12b_signal_stopline.py` (14 mandatory scenarios)
- **Backups before edit:** `.codex_backups/task12b_before/source/media_analysis.py` and `.codex_backups/task12b_before/source/stop_line_geometry.py`
- **Protected files untouched (`42/42` SHA-256 unchanged):** `app.py`, YOLO-A/B/C/D checkpoints (`models/yoloA..D/best.pt`), `data/traffic_evidence.db`, OCR/Validator (`source/plate_validator.py`), Live Camera Backend (`source/camera_config_service.py`), Violation/Evidence Backend (`source/violation_record_service.py`), `source/violation_engine.py`, `source/track_ledger.py`, UI (`templates/index.html`), and all Task 12A tests/direction/lane logic.

---

## Detailed Changes

### 1. `source/stop_line_geometry.py` (YOLO-D Mask Quality & Temporal Consistency)
- Added `solidity`, `orientation_deg`, and `temporal_consistency` fields to `StopLineGeometry` and `as_dict()` (preserving all existing fields and backward compatibility).
- Hardened `_candidate_from_polygon()` to reject giant non-stop-line blob masks covering `> 20%` of frame area and severely fragmented masks with convex-hull `solidity < 0.30`.
- Upgraded `StopLineStabilizer.geometry` to compute multi-frame `temporal_consistency` from consecutive endpoint displacements and require `temporal_consistency >= 0.55` before marking a YOLO-D mask `validated`.

### 2. `source/media_analysis.py` (Traffic Signal ROI, Multi-Signal, Corridor Linking & Stop-Line/Crosswalk)

#### A. Traffic Signal ROI Clustering, Independent Validation & Multi-Signal Support
- Added `signal_clusters: tuple[dict[str, Any], ...] = ()` to `MediaAnalysisContext` and serialized it in `as_dict()`.
- Added **per-frame spatial deduplication** before cross-frame temporal clustering so overlapping sub-boxes of the SAME traffic-light housing in the same frame (e.g., upper + lower lamp on `cctv_6s_h264.mp4`'s pole) merge into one per-frame representative box instead of creating artificial frame-to-frame centroid jitter (`position_stability` on `cctv_6s_h264.mp4` improved from `0.457` → `0.982`).
- Tightened cross-frame temporal clustering (`IoU >= 0.20` or center distance `<= 0.065`) so two distinct traffic-light heads stay cleanly separated (`signal_01`, `signal_02`, ...).
- Separated **independent signal detection quality** (`signal_quality_score`, `position_stability`, `state_stability`, `detector_confidence`, `size_position_plausibility`) from **corridor association** (`associated_corridor_ids`, `corridor_association_status`):
  - Signal ROI validates independently even when `lane_roi` is absent or traffic is sparse/stationary (`cctv_6s_h264.mp4`: `estimated 0.727` → **`validated 0.968`**; `giao_thong_nga_tu.mp4`: **`validated 0.989`**).
  - Never guesses signal color when YOLO-B has no detection; retains raw `observed_states` / `observed_classes`.
  - Explicitly marks single-frame noise, implausible boxes (sky/buildings/logos/motorbikes), unstable jumps, and weak detections as `geometry_status = "rejected"` (cleaning up all 8 false clusters on `test_traffic.mp4`, both false motorbike clusters on `Download.mp4`, and `signal_02` on `giao_thong_nga_tu.mp4`). When no valid cluster exists, `signal_roi` cleanly reports **`unknown (0.0)`**.
  - Links each valid signal cluster to compatible non-noise corridors from Task 12A without ever assigning a single signal arbitrarily to opposing traffic directions (`ambiguous` if opposing tie or competing signals on same corridor).

#### B. Stop-Line Detection, Multi-Feature Crosswalk Rejection & Rich Metadata
- Added `_zebra_stripe_likelihood()` (continuous `[0, 1]` score preserving `_is_zebra_stripe_pattern()`) and `_solid_stop_bar_paint_score()` (measures continuous bright painted bar vs dark asphalt in `median_gray`).
- Upgraded `_evaluate_stop_line_candidate()`:
  - Computes continuous `crosswalk_likelihood` from multi-stripe cluster membership, periodic zebra texture, solid-paint distinction, and nearby parallel-line density.
  - Protects genuine solid white stop bars sitting just upstream of a crosswalk by tightening crosswalk band padding from `0.04` to `0.015` when continuous solid paint is confirmed.
  - Distinguishes hard `outside_lane_roi` (`lane_overlap < 0.25`) from `partial_corridor_overlap` (`0.25 <= lane_overlap < 0.50` inside `lane_span` and not crosswalk), surfacing vehicle-occluded real stop bars (such as `Download.mp4`'s painted stop bar at `y=508px`, `14/24` frames) as honest `stop_line_candidate` (`sufficient_geometry_support=False`, never falsely promoted to `validated`).
  - Explicitly classifies every evaluated line (`line_classification`: `stop_line`, `crosswalk`, `lane_marking`, `road_edge`, `shadow_or_texture_noise`) and attaches all required Task 12B metadata: `stop_line_id`, `endpoints_px`, `orientation`, `orientation_deg`, `position_relative_to_corridor`, `detection_method`, `frame_support`, `presence_ratio`, `temporal_consistency`, `crosswalk_likelihood`, `confidence`, `geometry_status`.

#### C. Multi-State Color-Coded Diagnostic Overlay (`draw_geometry_overlay`)
- Draws distinct visual styles/labels for:
  - Signal clusters: green (`validated`), orange (`estimated`/`candidate`), muted gray-red (`rejected`), showing `signal_cluster_id`, `geometry_status`, observed states, and confidence.
  - Stop-lines: thick red (`validated`), magenta (`candidate` with `stop_line_id`, method, and `cw` likelihood), muted gray-red (`rejected` with classification).
  - Crosswalks: purple boxes labeled `[crosswalk_rejected]`.
  - Task 12A multi-corridor polygons and direction vectors preserved intact.
  - HUD bar updated to display `signal=<status>` alongside `lane`, `dir`, `stop`, `decision`, and `ready`.
