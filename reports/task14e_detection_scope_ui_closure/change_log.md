# TASK 14E — CHANGE LOG

## Files Modified (4 production files)

1. **`source/media_analysis.py`**
   - Added `road_topology: str = "unknown"` and `active_content_bbox: tuple[int, int, int, int] | None = None` fields to `MediaAnalysisContext`, `as_dict()`, and `confirm_media_context()`.
   - Added `classify_road_topology(tracks, corridor_directions=())` classifying observed traffic geometry into `one_way`, `two_way`, `multi_approach`, or `unknown` without forcing topology when moving-track evidence is insufficient.
   - Updated `_estimate_road_y_min()` to prefer moving tracks over stationary sidewalk/horizon clutter.
   - Updated `estimate_upload_context()` to compute consensus `active_content_bbox` and `road_topology`.

2. **`source/spatial_intelligence.py`**
   - Added `road_topology`, `candidate_stop_line`, and `candidate_post_line_region` to `UnifiedSpatialModel` and `as_dict()` (propagated in both `build_spatial_model_from_upload_context()` and `build_spatial_model_from_camera_zone()`).
   - Rebuilt unconfirmed `road_roi` as a perspective road-surface trapezoid (for `height >= 420`) stripping pillarbox borders, far-horizon background (`y < max(road_y_top, 0.36*H)`), and left/right sidewalk/shopfront margins; anchored confirmed `road_roi` tightly to `lane_roi` with modest shoulder padding.
   - Attached candidate stop-line and candidate post-line Zone 3 polygon on unconfirmed uploads when a non-crosswalk candidate exists.
   - Updated `assess_vehicle_spatial_context()` to classify far-background vehicles outside monitored corridors as `off_road_or_sidewalk` (`distant_beyond_monitoring_scope`) and set `keep_for_tracking = False` for `noise_box`, `off_road_or_sidewalk`, and `unstable_detection` on both unconfirmed and confirmed flows, while preserving `distant_valid` vehicles inside confirmed corridors.

3. **`app.py`**
   - Added `_draw_dashed_line()` and `_draw_dashed_polygon()` OpenCV helpers.
   - Updated `process_traffic_frame()` to render:
     - Confirmed mode (`zone.enabled`): solid RED Stop-line (`"Vạch dừng"`) + translucent RED Zone 3 (`post_line_violation_region`, labeled `"Vùng vi phạm"`).
     - Unconfirmed mode (`not zone.enabled`): subtle dashed Road ROI trapezoid + yellow/orange dashed `STOP-LINE CANDIDATE` & candidate Zone 3 if available, or `"Vạch dừng: CHƯA XÁC ĐỊNH"` HUD status (preserving `stop_line_overlay=None` fail-closed contract).
   - Updated `process_video()` to enrich `stats["violation_events"]` with `id`, `violation_id`, `event_type="RED_LIGHT_VIOLATION"`, `reason="Vượt đèn đỏ"`, `evidence_path`, `original_frame_path`, `vehicle_crop_path`, `plate_crop_path`, `violation_video_path`, `corridor_id`, `ocr_confidence`, `ocr_validation_status`, `raw_ocr`.

4. **`templates/index.html`**
   - Added exact result section heading `<h3 class="heading" id="resultSectionTitle">Kết quả nhận diện giao thông</h3>`.
   - Removed the `"Trạng thái nhận dạng"` column and generic normal-vehicle listing (`"Chưa đọc được"` / `"Chưa phát hiện biển số"`).
   - Rewrote `renderRecognitionResults()` to consume `job.stats?.violation_events || []` filtered strictly by `isConfirmedRedLightViolation()`:
     - 0 confirmed violations -> renders `<div class="alert-info" id="noViolationNotice">Không phát hiện phương tiện vượt đèn đỏ.</div>` (no table).
     - >= 1 confirmed violations -> renders 6-column table `STT | Thời gian | Loại phương tiện | Biển số | Ảnh chứng cứ | Chi tiết` with clickable vehicle crop thumbnail (`img.evidence-thumb`) and `Xem hồ sơ` modal button (`openViolationDetailFromEvent`) displaying all 4 evidence images + video.

## Files Added (1 focused test suite + Task 14E report artifacts)

5. **`tests/test_task14e_scope_stopline_ui.py`**
   - 10 focused tests covering `classify_road_topology`, perspective Road ROI sidewalk/horizon exclusion, confirmed corridor `distant_valid` retention, dashed overlay helpers & candidate stop-line attachment, and the Violation-Only Result UI HTML contract.

## Protected Assets Untouched (Verified via SHA-256)
- All 13 YOLO checkpoints (`models/**/*.pt`): unchanged.
- Production SQLite database (`data/traffic_evidence.db`) and DB schema: unchanged.
- `source/plate_validator.py`: unchanged.
- `source/violation_engine.py`, `source/traffic_signal.py`, `source/detection_filter.py`, `source/vehicle_tracker.py`: unchanged.
