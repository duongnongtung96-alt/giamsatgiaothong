# TASK 12A — CHANGE LOG

## Scope
- **Modified production file (1):** `source/media_analysis.py`
- **Added test file (1):** `tests/test_task12a_lane_corridor.py`
- **Backup before edit:** `.codex_backups/task12a_before/source/media_analysis.py`
- **Protected files untouched (`42/42` SHA-256 unchanged):** `app.py`, YOLO-A/B/C/D checkpoints (`models/yoloA..D/best.pt`), `data/traffic_evidence.db`, `source/plate_validator.py`, `source/camera_config_service.py`, `source/violation_record_service.py`, `source/violation_engine.py`, `source/track_ledger.py`, `templates/index.html`, and all prior baseline tests.

---

## Detailed Changes in `source/media_analysis.py`

### 1. Robust Multi-Frame Trajectory Displacement & Direction Vector
- Added `_track_footpoints()` to consistently extract road-contact footpoints `(cx, y2)` per observation.
- Added `_track_robust_displacement()` to compute full displacement `full_dist`, true path straightness `full_dist / path_len` (without biasing 3–4 frame tracks), and two-point endpoint smoothing when `len(pts) >= 5` to damp per-frame detection jitter.
- Updated `_trajectory_direction()` to reject short/noisy/oscillating tracks (`full_dist < 0.035` or `straightness < 0.45`).
- Upgraded `_compute_direction_vector_from_tracks()` to use `_track_robust_displacement()` and require `min_straightness >= 0.65`, `min_consistency >= 0.70`, `min_tracks >= 3`, and directional alignment with the corridor label. Stationary, noisy, or opposing-conflict corridors cleanly return `None`.

### 2. Perspective-Tapered Road-Surface Lane Polygon & ROI Semantic Distinction
- Added `_percentile()` and `_build_perspective_lane_polygon()`:
  - Builds a perspective-tapered trapezoid directly from road-contact footpoints `(cx, y2)` rather than raw bounding-box top-of-roof envelopes.
  - Separately estimates far-end (top 35% longitudinal slice) and near-end (bottom 35% longitudinal slice) lateral widths using 5th–95th percentiles + vehicle-width padding (when `>= 10` footpoints) so edge vehicles are not clipped while roof/sky/sidewalk outliers are excluded.
  - Clamps top edge to `y >= road_y_min`.
- Added explicit `roi_definitions` metadata in `MediaAnalysisContext.as_dict()` separating:
  - `road_roi` (drivable road surface bound `road_y_min`),
  - `lane_roi` (active validated lane corridor polygon),
  - `vehicle_detection_roi` (detection envelope).

### 3. Continuous Trajectory Grouping (Eliminating Artificial Fragmentation)
- Added `_group_continuous_direction_tracks()`:
  - Replaces median-cluster distance splitting with single-linkage lateral continuity (`adjacent_gap_limit = min(0.14, max(0.085, vehicle_extent * 1.85))`) plus angular cosine similarity (`>= 0.72`).
  - Preserves genuinely separated parallel lanes (e.g., separated truck/bus lanes with gap `> max(0.11, vehicle_extent * 2.0)` or parallel lanes separated by `> 0.14`), while unifying continuous adjacent streams (fixing `Download.mp4`'s `up` fragmentation from `6+5+5+2+1` down to `15+1`).

### 4. Multi-Corridor Direction & Crossing-Branch Awareness
- Upgraded `_build_corridors_for_direction()` and `_candidate_lane_geometry()`:
  - Assigns deterministic `corridor_id` (`corridor_{dir}_{rank:02d}`), `corridor_role` (`primary` / `secondary` / `crossing` / `noise_or_insufficient`), `direction_label`, `agreement`, `opposing_tracks_in_corridor`, `crossing_branch_tracks`, `spatial_region`, `status`, and `direction_vector`.
  - Distinguishes three conflict regimes:
    - **Opposing traffic (`opposite_dir`) inside corridor:** weight `1.0` (strict penalty on bidirectional/chaotic overlap such as `test_traffic.mp4`).
    - **Localized perpendicular intersection band (`perp_band_ratio <= 0.30`):** weight `0.15`.
    - **Clean unidirectional crossing branch (`opposing_conflict == 0` and single perpendicular direction):** weight `0.25`.
  - Preserves primary (`up`, `n=15`, `validated`), crossing (`left`, `n=8`, `validated`), and noise (`n=1`, `pending`) corridors independently — a strong corridor never auto-confirms a weak or noisy corridor.

### 5. Multi-Corridor Color-Coded Diagnostic Overlay
- Upgraded `draw_geometry_overlay()` to render each corridor (`track_count >= 2` or non-pending) in distinct direction colors (`up`=cyan, `down`=amber, `left`=lime, `right`=magenta, `pending`=gray), labeled with `corridor_id`, `corridor_role`, `status`, `n`, `ag`, and its own `direction_vector` arrow.

---

## Added Test Suite: `tests/test_task12a_lane_corridor.py`
Added 9 focused unit & integration tests covering all 9 mandatory Task 12A scenarios:
1. `test_01_single_corridor_unfragmented_lane_and_direction`
2. `test_02_two_parallel_same_direction_lanes_stay_separate`
3. `test_03_perpendicular_crossing_corridors_preserve_both_and_primary_validates`
4. `test_04_chaotic_opposing_traffic_stays_unvalidated_with_no_vector`
5. `test_05_sparse_or_stopped_traffic_stays_pending_without_fabricated_geometry`
6. `test_06_direction_vector_accuracy_and_noise_rejection`
7. `test_07_perspective_lane_polygon_tapers_on_road_surface_without_sky`
8. `test_08_multi_frame_resolution_stability_for_corridors_and_vectors`
9. `test_09_json_schema_and_roi_definitions_and_overlay_rendering`
