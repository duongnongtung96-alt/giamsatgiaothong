> **ẢNH CHỤP LỊCH SỬ (17/11/2026):** Nội dung bên dưới mô tả trạng thái và kiểm thử tại thời điểm ghi báo cáo; các số liệu 86/86 và kết quả inference lịch sử không phải kết quả kiểm thử của bản ZIP hiện tại. Xem [kiểm toán hiện trạng 19/11/2026](CURRENT_PROJECT_AUDIT_20261119.md) để biết trạng thái mới nhất.

# Implementation status

## Upload analysis, live camera, and Admin recovery (2026-11-17)

- Upload videos now create an independent `MediaAnalysisContext`; up to 24 evenly spaced frames across the complete clip estimate a vehicle-detection ROI and a spatially clustered signal ROI. Per-component status, temporal-support confidence and OpenCV horizontal-line candidates are reported. Line candidates are not promoted to a stop line without lane/direction evidence. Upload processing never reads saved camera zones. Lane ROI, allowed direction and confirmed stop line remain unknown when evidence is insufficient, so violation creation stays blocked.
- Camera calibration now has a separate, editable Vehicle Detection ROI stored per camera with reference dimensions and scale support; a distinct lane ROI uses the vehicle bottom-center for downstream tracking records and drawings. Ultralytics still receives the full frame before the spatial filters.
- Journey ID re-association now requires at least 0.50 bounding-box IoU, avoiding proximity-only merges. An adjacent same-class vehicle regression case passes.
- Confirmed crossings keep the target box red with a Vietnamese violation label while the track remains visible; completed analysis also shows a prominent confirmed-event banner. Event evidence records the Vehicle Journey ID.
- Admin-only live controls accept webcam or an explicitly supplied RTSP URL. The stream uses a one-frame latest-value buffer, shows input and annotated output side by side, reports source/AI FPS, latency, and reconnects, and resets tracker state when switching the single active source. Live monitoring and upload inference are mutually exclusive to protect tracker state.
- Live webcam smoke test with real A/B/C inference: 640x480 capture, 24.12 source FPS, 1.28 processed FPS, 155.9 ms measured latest-frame latency, 0 reconnects; this CPU run is not real-time at model throughput. RTSP was not available to verify.
- Real upload inference ran two different videos sequentially in one process: CCTV 96/96 frames and real_sky 300/300 frames. Their media contexts were independent; first estimated 6 multi-observation vehicle journeys from 7 track IDs, second estimated 1 from 1 ID. No ground truth was available. Neither created a violation because stop line/lane/direction were unconfigured. Annotated output: `results/media_context_sequence/outputs/upload_job_1.mp4`.
- The active DB was confirmed as `data/traffic_evidence.db`; `admin_local` remained an active Admin. `flask --app app admin-reset --username admin_local` backed it up to `.codex_backups/admin_recovery/`, rotated a random password, and verified login, Admin access, and logout on `127.0.0.1:5000`. The password was shown once in the terminal only.
- Verification: 86/86 unittest cases pass; Python compilation and inline JavaScript syntax checks pass. Flask UI returned HTTP 200 and the Camera tab was inspected; Admin-only live actions were checked via authenticated route tests. Isolated webcam test records are in `results/live_camera_test/`.

## AutoGeometry and upload pipeline check (2026-11-17)

- `source/media_analysis.py` now analyzes up to 24 frames distributed from start to end, clusters repeated traffic-light detections spatially, and exposes per-component status/confidence plus up to five recurring OpenCV horizontal-line candidates. Candidate markings remain unconfirmed; no upload receives a guessed lane, direction or stop line.
- Real pre-analysis: `cctv_6s_h264.mp4` (96 frames) took 6.01 s; vehicle and signal regions had temporal support, but lane/direction/stop line were unresolved. `real_sky_5s.mp4` (300 frames) took 2.51 s; evidence was insufficient for vehicle/signal regions and all road geometry remained unknown.
- Real upload pipeline on the CCTV clip completed 96/96 frames at 1.57 AI FPS in 61.255 s, with YOLO-A/B V2/C and ByteTrack active. It observed 304 vehicle detections, 9 track IDs and 7 multi-observation journey estimates; lane filtering remained unconfigured, and no violation was persisted. No ground truth was supplied, so this is a runtime check, not validation of violation accuracy.
- Regression: `python -m unittest discover -s tests -v` passed 86/86. The focused AutoGeometry test now checks full-clip sampling and unknown geometry safety. Hough output shape variation was fixed after a real inference repro. OpenH264 was unavailable; the existing codec fallback handled the run.
- Remaining: automatic lane grouping, allowed-direction inference and stop-line confirmation are not yet reliable enough to enable violations. The existing clips do not establish labeled red-light crossings, opposing-lane ground truth, or a confirmed stop line. Until that evidence exists, upload analysis detects/tracks vehicles and lights but intentionally does not create violation events.

## AutoGeometry visual diagnosis (2026-11-17)

- Added a standalone diagnostic harness at `results/auto_geometry_debug/generate_debug.py`. It uses the existing YOLO-A, ByteTrack, YOLO-B V2 and upload-only `MediaAnalysisContext`; it does not persist events or read camera-zone configuration. Six SHA-256-distinct local videos were processed. YOLO overlays/Track IDs in the outputs are diagnostic only. Debug output for the 4K input is resized to 1280x720; inference weights and production pipeline are unchanged.
- Outputs are in `results/auto_geometry_debug/`: one `*_debug.mp4`, `*_contact_sheet.jpg` and `*_summary.json` per video, plus `index.json`. All six MP4s were decoded and matched their source frame counts: 96, 300, 96, 281, 52 and 497. The two requested videos are `cctv_6s_h264_*` and `real_sky_5s_*`.
- Requested CCTV 96-frame video: 9 diagnostic track IDs; raw/smoothed signal output was red in 95 frames and unknown in 1. Vehicle ROI was estimated as `[0,0,576,576]`, signal ROI `[665,73,707,216]`. Hough produced five recurring line candidates, including lines near the top of the image and one lower road-area line. The view contains pedestrian-crossing stripes and other transverse marks, but no distinct stop bar could be safely separated from them. Its input image also contains previously burned-in text/boxes/lines, which contaminates both detector input and Hough edges.
- `real_sky_5s.mp4`: 300 frames, 1 track ID, no usable Vehicle ROI or Signal ROI, and UNKNOWN light state for all frames. A green-light box appeared in an isolated sampled frame, but repeated spatial support was insufficient to create a stable signal ROI. The frames show mostly sky/pole rather than a usable road scene; lane, direction and stop line cannot be evaluated.
- Other distinct local clips: `cctv_6s.mp4` (96 frames) resembles the requested CCTV and has the same lack of verified stop-line/lane relation; uploaded `videoTest (1)` (281 frames) has 31 track IDs and mixed left/right/up/pending per-track vectors, with burned-in overlays; uploaded `giao_thong_nga_tu` (52 frames) visibly has a red signal and zebra crossing, but no clear separate stop bar, and produced 22 track IDs in 1.73 seconds of source video; uploaded 4K/497-frame traffic clip has multiple approaches and mixed directions, 110 track IDs, UNKNOWN signal state in every processed frame, and only 0.125 temporal support for its estimated signal ROI. In the 4K contact sheet, YOLO-B's selected ROI appears around a building sign rather than confidently around the small overhead signal heads. This suggests limited small/distant-light detection at the current inference size; it is not a labeled model-quality result.
- Geometry findings: Hough currently returns horizontal image edges without road-plane or lane semantics; recurring lines include overhead wires, overlays and pedestrian-crossing marks. ByteTrack provides trajectories, but track fragmentation, multiple directions and short clips prevent selecting one allowed lane from these examples. No robust evidence links a detected signal head to a specific lane and crossing line. Therefore no Lane ROI, Direction Vector or confirmed Stop Line is drawn or enabled. A visible zebra crossing is not treated as a stop line.
- Cause classification: constrained OpenCV line filtering and temporal aggregation can improve candidate visualization; selecting the correct lane/direction and linking a stop line to the relevant signal needs added geometry/trajectory association logic. A lane-marking/stop-line model and labeled data may help with occlusion, oblique views and distant marks later. The present videos do not establish ground truth, so whether the remaining errors are primarily viewpoint, image quality or detector quality cannot be conclusively separated.
- Safety/regression: fail-safe remains intact; no violation was created or written. Camera configuration and production source code were not changed in this diagnostic task. `py_compile` passed for the harness and relevant Python files; regression suite passed 86/86. Debug MP4s are viewable with ordinary players; no changes were made to model weights or packages.

## Controlled signal multi-scale/tile benchmark (2026-11-17)

- Added reusable `overlapping_tile_windows`, tile-to-frame coordinate mapping and class-aware NMS helpers in `source/media_analysis.py`; added the three-state geometry decision (`AUTO_CONFIRMED`, `NEEDS_CONFIRMATION`, `INSUFFICIENT_DATA`) to the per-upload context. Upload summary now displays that decision and missing evidence. It still cannot enable the ViolationEngine from estimated/candidate geometry. No tile inference was added to the runtime because the comparison did not justify the false-positive and latency cost.
- Added `results/auto_geometry_debug/benchmark_signal_inference.py` and `signal_inference_benchmark.json`. All six content-distinct debug videos were sampled at the same 24 evenly spaced frames, YOLO-B V2 confidence remained 0.25, and outputs used class-aware NMS at IoU 0.50. `*_signal_benchmark.jpg` files show identical frames for full-frame 640, full-frame 640/960/1280 aggregation and 2x2 20%-overlap tiles at 640. RSS is process high-water (includes loaded models), not a per-method delta.

| Video | Post-NMS boxes full / multi / tile | Stable frames in existing signal ROI full / multi / tile | Sampled FPS full / multi / tile |
|---|---:|---:|---:|
| CCTV H264, 96 frames | 48 / 109 / 72 | 23 / 23 / 23 | 7.01 / 2.53 / 4.32 |
| Real sky, 300 frames | 2 / 7 / 5 | 0 / 0 / 0 | 25.51 / 4.80 / 6.46 |
| CCTV MP4, 96 frames | 48 / 93 / 84 | 23 / 23 / 23 | 16.91 / 2.60 / 4.03 |
| videoTest, 281 frames | 48 / 128 / 106 | 23 / 23 / 23 | 16.93 / 2.69 / 4.43 |
| giao_thong_nga_tu, 52 frames | 28 / 75 / 68 | 23 / 23 / 23 | 14.51 / 2.37 / 3.85 |
| 4K traffic, 497 frames | 13 / 34 / 21 | 0 / 2 / 0 | 18.98 / 3.22 / 4.81 |

- On the 4K clip, global frames with any light detection rose 10/24 → 18/24 with multi-scale and 14/24 with tiles; however only 3/24, 5/24 and 0/24 detections respectively fell inside the existing estimated signal ROI. Multi-scale visually recovered an apparent overhead green signal in a sampled frame, while also producing boxes on signs/vehicles. Tile results included conflicting light classes on a signal head and false red/green boxes on a rider in the 52-frame clip. For the other five clips, stable-frame count inside the pre-existing ROI did not improve; detection-box counts rose substantially, mostly outside that ROI. These are descriptive counts, not precision/recall (there is no labeled ground truth).
- Decision: do not activate multi-scale or tiled B inference in upload runtime yet. It is a possible 4K small-light recovery path, but the ROI association remains wrong/weak, false positives rise, and sampled throughput falls to about 2.4–4.8 FPS versus 7.0–25.5 FPS for the 640 baseline. Across the benchmark process, RSS high-water ranged about 508–1,402 MB; method-specific memory deltas were not isolated. No model thresholds, weights, or camera settings changed.
- Trajectory review: the debug runs kept per-video ByteTrack state, processed frames sequentially with `persist=True`, and reset before/after each source. They produced 9/10 IDs for the two 96-frame CCTV variants, 31 IDs for the 281-frame clip, 22 for the 52-frame clip, and 110 for the 4K clip. Direction vectors were mixed among left/right/up/down/pending in multi-approach scenes; short/fragmented IDs and baked-in overlays prevent safe lane grouping. Same class is not used to merge identities. Existing `VehicleTrackLedger` remains the only journey estimate; it does not infer lanes.
- Geometry result remains conservative: all six contexts have 0 confirmed Lane ROI, 0 confirmed Direction and 0 confirmed Stop Line. Hough candidates are still only candidates; no road-plane/vehicle-approach validation is strong enough to promote one. The three-state status is exposed to the upload summary, but interactive selection of candidate signals/lines and confirmation-triggered video reprocessing are not implemented. Unknown/estimated geometry continues to keep the upload ViolationEngine disabled.
- Tests added for tile coverage/mapping, class-aware NMS, the three geometry states, and the disabled-engine safety gate; signal temporal smoothing and track fragmentation cases remain covered by existing tests. Full regression: 91/91 unittest cases pass. `py_compile` passed for changed Python files. No real violation claim is made; there is no independently verified crossing ground truth in these clips.

### Remaining blockers

- Automatic lane/direction/stop-line estimation is intentionally not asserted from weak geometry; a configured camera or reliable source-specific calibration is still required before real violations can be evaluated.
- Spatial detection ROI currently gates downstream records after Ultralytics tracking, so detections outside it can still influence the internal track assignment.
- Live capture is limited to one active source to keep the shared model tracker isolated. RTSP reconnect behavior is implemented but has not been exercised against a real IP camera; CPU inference throughput is below source FPS.

## Camera zone calibration (2026-11-17)

- Admin editor supports drawing/editing a signal rectangle, lane polygon, two-point stop line, and two-point travel vector. Camera/source configurations persist reference dimensions and reload per source; legacy rectangular lane ROIs remain readable.
- `stop_line_configured` is enabled only when the stop line, signal ROI, lane ROI, allowed direction, and frame reference are valid. Partial configurations remain saved but cannot enable violation decisions.
- Verification: 80/80 regression tests pass; Python compilation and Node syntax check pass. Flask Admin UI was opened and exercised in a browser; a complete test-only configuration was saved and reloaded for `TEST-CAMERA-CALIBRATION`.
- Test data is isolated in `results/camera_zone_calibration_test/calibration_test.db` and `camera_zone_test_config.json`; it is explicitly synthetic and is not a live-camera calibration. Production DB was not used. Real camera enforcement still needs an operator-calibrated frame.

## Scope

The project keeps the existing YOLO11-A + CBAM and YOLO11-B + CBAM weights and Flask workflow. The current work improves the runtime pipeline without retraining or changing either model:

- stable normalized detections;
- isolated ByteTrack state per image/video job;
- configurable stop line, signal ROI, and lane ROI;
- temporal traffic-light state smoothing;
- conservative red-light violation events;
- YOLO-B plate crops, multi-variant Tesseract OCR, and format validation;
- evidence files and SQLite session/track/frame/timestamp records;
- one upload flow with public image/video analysis and Admin-only monitoring/debug controls;
- geometry-based plate-to-vehicle association, public-safe summary rows, OCR garbage rejection, and video aggregation by ByteTrack ID;
- four-tab public Web UI plus a protected `/admin` workspace;
- hashed local Admin accounts and opt-in test-only demo records.

## Status by area

| Area | Status | Evidence | Notes |
|---|---|---|---|
| Model configuration | UPDATED | `source/model_config.py`, `app.py` | Three-model runtime selects YOLO-A, YOLO-B V2 at `models/yoloB/best.pt`, and YOLO-C; model mapping and CBAM compatibility checks are active. |
| Detection contract | DONE | `source/detection_types.py` | YOLO results are normalized into stable records; missing/non-positive track IDs are not treated as valid IDs. |
| ByteTrack/job isolation | UPDATED / VIDEO TESTED | `app.py`, `source/track_ledger.py` | Video jobs use one persistent tracker through each source, reset at start/end, and report detections, active tracks, track identities, estimated unique journeys, ID returns, and short-gap merges separately. |
| Stop line and ROI | UPDATED / CALIBRATION REQUIRED | `app.py`, `source/vehicle_zones.py`, `/api/camera-zones/<camera_id>`, `templates/index.html` | Stop line, signal ROI, lane ROI, and allowed direction are source-configurable. Without both lane ROI and allowed direction, violation evaluation is blocked until camera calibration. |
| Traffic-light state | DONE | `app.py`, `source/violation_engine.py` | Temporal agreement is required; unknown state is never promoted to red. |
| Violation logic | DONE / UNIT TESTED | `source/violation_engine.py`, `tests/test_pipeline_components.py` | Requires red state, directional crossing, a valid track, and deduplication. |
| YOLO-C plate detection and OCR | OPERATIONAL / PARTIAL | `app.py` | YOLO-C plate detection and Tesseract remain in the pipeline; OCR accuracy has no labeled benchmark. |
| OCR | OPERATIONAL / PARTIAL | `app.py`, `tests/test_pipeline_components.py` | Multi-variant OCR, agreement, strict one/two-line-compatible compact format validation, raw OCR retention for Admin, separate detection/OCR status, and UNKNOWN fallback are implemented. A labeled accuracy benchmark is still missing. |
| Evidence and SQLite | DONE / VALIDATION PENDING | `app.py` | Session, frame, source timestamp, track, evidence, vehicle crop, plate crop, test-only and demo-event fields are stored. |
| Web UI | DONE / LIVE SMOKE TESTED | `templates/index.html`, `app.py` | Public four tabs keep lookup/layout; public AI accepts image/video analysis and exposes a four-column summary. Admin retains video upload, track/debug rows, crop links and codec warnings. |
| Authentication and authorization | DONE / CLI INITIALIZATION REQUIRED | `app.py` | `admin-create` stores Werkzeug hashes; `/admin`, camera zones, review, delete and overview APIs require an active Admin session. |
| Demo data | DONE / OPT-IN | `app.py`, `tests/test_admin_features.py` | `demo-seed` is idempotent, marks `test_only`, and public queries hide demo rows when the mode is off. |
| Public lookup policy | DONE / TESTED | `app.py`, `templates/index.html`, `tests/test_admin_features.py` | Public API exposes demo rows only in demo mode and real rows only after `verified`; separators are normalized and demo evidence uses an independent illustration. |
| Stop-line safety gate | DONE / TESTED | `app.py`, `source/violation_engine.py`, `tests/test_pipeline_components.py` | The 74% placeholder is not a crossing condition until an Admin saves a source/camera line. |
| Video output | PARTIAL / DIAGNOSED | `app.py` | `VideoWriter.release`, frame count, dimensions, FPS, MIME and byte ranges are verified. FFmpeg/OpenH264 is unavailable for H.264 conversion on this machine. |
| Media validation and limits | DONE / TESTED | `app.py`, `tests/test_pipeline_components.py` | Extension/MIME/content checks, image pixel limits, video duration/frame limits, and active-job limits are enforced before inference. Public monitoring is rejected before any file processing. |
| Result association | DONE / TESTED | `app.py`, `tests/test_pipeline_components.py` | Plate boxes are linked to vehicle boxes by geometry; unmatched plates remain explicitly unassigned; video rows aggregate by track ID and select the best OCR/crop sample. |
| YOLO-A fine-tune preparation | PREPARED / BLOCKED | `docs/YOLO_A_FINETUNE_PLAN.md`, `training_results/yolo_A/finetune_colab_t4.yaml` | Original checkpoint is preserved. Reviewed source labels and Colab/T4 are not available, so no training or model replacement was claimed. |
| Camera / RTSP | PARTIAL | `app.py` | Camera configuration and zone APIs exist; no external RTSP source was deployed in this validation. |
| YOLO-A quality | BASELINE / LIMITED | diagnostic outputs in `results/diagnostic_yolo_a/` | Inference configuration was compared without changing weights. Missed small/distant or difficult vehicles may require data improvements. |
| Regression/integration | UPDATED | `tests/`, `tests/integration_three_models/` | See the 2026-11-16 YOLO-B V2 and tracking results below; historical 35-test result is retained for its original date. |

## Verification

```powershell
.\\.venv\\Scripts\\python.exe -m unittest discover -s tests -v
.\\.venv\\Scripts\\python.exe source/test_two_models.py
```

The latest integration run processed 281 frames at 768x576/16 FPS with CPU inference and produced `results/web_outputs/master_scope_video.mp4`. The file is readable/downloadable, but `web_ready=false` because FFmpeg/OpenH264 is absent; the application reports that warning instead of claiming Chrome playback. The image run produced `results/web_outputs/master_scope_image.png`; observed raw OCR candidates such as `HA` and `X D` remained UNKNOWN and were not displayed as public plates. Browser smoke confirmed that the public analysis tab accepts video and retains a downloadable result. Public lookup returned both demo plates without login when demo mode was enabled, and hid them when disabled.

## Remaining constraints

- CPU-only execution was used; CUDA was not tested or enabled.
- RTSP/live-camera acceptance remains pending.
- Accuracy claims require a labeled, independent evaluation set, especially for YOLO-A vehicle recall, red-light recall, and OCR.

## Controlled cleanup and three-model preparation (2026-11-14)

> Historical snapshot; the runtime decision below supersedes its model-default statements.

- The current default remains `legacy`: the existing seven-class YOLO-A baseline and the existing one-class plate checkpoint at `models/yolo-B/best.pt` are still the only runtime models.
- `source/model_config.py` now exposes named roles `vehicle_detector`, `traffic_light_detector`, and `plate_detector`, with four vehicle classes, three traffic-light classes, and one plate class. The future `three_models` mode is disabled and accepts only explicitly configured, existing checkpoint files.
- `source/detection_types.py` now carries `source_id`, `frame_index`, `timestamp`, `model_type`, `class_name`, `confidence`, `bbox`, and `track_id` without breaking existing constructors.
- The current pipeline propagates frame timestamps and detector role metadata while preserving the existing Flask, ByteTrack, ROI, stop-line, OCR, SQLite, and evidence flow.
- YOLO-C protection copy: `.codex_backups/20261114_yolo_c_protection/models/yolo-B/best.pt`. Original and copy SHA256: `41652FC8A0C83E675DF6F29F60E3F63746FB841C0BBA65F72BFCFD6045E9077D`.
- Checkpoint inventory: `models/yolo-A/best.pt` is the retained seven-class YOLO-A baseline (`car`, `motorcycle`, `truck`, `bus`, `red_light`, `yellow_light`, `green_light`); `models/yolo-B/best.pt` is the retained YOLO-C plate detector, 5,481,035 bytes, with class `license_plate`.
- Project-scoped size excluding `.venv*` and `.codex_backups`: 1,425.43 MiB before cleanup and 1,425.27 MiB after cleanup. Only 174,666 bytes of generated Python cache were removed; media, checkpoints, database, evidence, uploads, results, training artifacts, tests, and backups were retained.
- The source-level smoke checks passed and 11 project Python files compile with the existing UTF-8 BOM handled. The full 35-test suite and Ultralytics model-load smoke test could not run in this workspace because neither `.venv` nor `.venv-cuda` contains `pytest` or `ultralytics`; no packages were installed.

## YOLO-B V2 runtime and tracking update (2026-11-16)

- YOLO-B V2 is now the three-model runtime default at `models/yoloB/best.pt`; class IDs are `0=green`, `1=red`, `2=yellow`. Internal output aliases remain `green_light`, `red_light`, `yellow_light`, with class ID, source class name, confidence, and box retained. Confidence stays at 0.25; no profile environment variable is required and no V1 fallback is configured.
- Pre-migration checkpoints: V1 `models/yoloB/best.pt`, 5,483,659 bytes, SHA256 `90b8f439fa2d08bd485cd4713a58161876a9a1385de337f51308cca2a93f52b1`; V2 `models/yoloB/yoloB_finetuned_v2.pt`, 5,482,699 bytes, SHA256 `e1a3490112b73544aaad8d0960c1c7d46185338b0a1fcaeed24d6caa3a44c2f0`. Runtime `best.pt` now matches V2. V1 was moved to `.codex_backups/20261116_yoloB_v1_retired/best_v1.pt` and is not referenced by runtime configuration.
- Runtime environment: Python 3.11.9, PyTorch 2.15.0+cpu, Ultralytics 8.4.208. YOLO-A, YOLO-B V2, and YOLO-C load together; each checkpoint exposes CBAM at layer 17. CPU was used.
- The existing 24-frame sample was run with real models: 28 signal detections, 106 vehicle detections, 22 plate detections. ROI raw signal states: 12 `unknown`, 12 `red`; smoothed: 13 `unknown`, 11 `red`. Full-frame diagnostic states included 3 `green` and 13 `red`. These samples are unlabelled and do not establish accuracy.
- Existing `results/video_repair/inputs/cctv_6s_h264.mp4` ran through real A + ByteTrack + B V2 + C + OCR for 96/96 frames. It produced 304 vehicle detections, 192 signal detections, and 223 plate detections. Tracking reported up to 5 active IDs, 9 distinct track IDs, 9 candidate track entities, 7 multi-observation estimated journeys, 2 single-frame entities left unconfirmed, 6 track ID returns, no long-gap ID reuse, and no short-gap ID merges. There is no ground truth, so 7 is a tracking-derived estimate, not a verified true vehicle count.
- The test-only zone fixture has a stop line and signal ROI but no lane ROI or allowed direction. The runtime marked the source `needs_calibration`, gated all 304 tracked vehicle observations from violation evaluation, and persisted 0 events. Correct lane coverage, travel direction, and true unique vehicle counts still require per-camera calibration and labeled video review.
- Added source-level tests cover one-vehicle multi-frame counting, one-frame suppression, short-gap ID merge, long-gap ID reuse, lane/direction eligibility, stale-state cleanup, and unconfigured-zone safety. Final regression: 76/76 tests pass. Real V2 inference ran on the existing 24-frame sample and the 96-frame three-model test video; the annotated video is readable after the available codec fallback.
- Updated the older three-model integration harness and YOLO-B sample-preparation class map to use V2 IDs/names and the internal signal aliases. The harness now blocks violation evaluation when lane ROI or allowed direction is missing; its older output folder was not rerun or overwritten.

## Upload geometry confirmation workflow (2026-11-17)

- Video upload now stops after preliminary AutoGeometry estimation. It samples the existing detector workflow, creates a source-resolution preview, and waits for per-job geometry confirmation; it does not invoke `process_video`, OCR, Evidence, or SQLite writes in this phase.
- Added a Vietnamese canvas workflow for reviewing/selecting proposed signal regions and Stop Line candidates, or drawing signal ROI, vehicle ROI, stop line, lane polygon, and direction vector. Geometry coordinates are validated against the original frame dimensions. A click on “Xác nhận” creates a confirmed per-upload context and queues a full run from frame 0 with a fresh tracker and the existing pipeline. Upload geometry is not written to camera zones.
- Missing vehicle ROI remains a hard confirmation requirement. An auto-review rejected silently substituting the full frame because it would mark unreviewed geometry as confirmed; the UI therefore asks the user to draw that ROI when AutoGeometry could not estimate it. Stop Line candidates remain unconfirmed until explicitly selected.
- Current `ViolationEngine` crossing implementation supports vertical image travel (up/down) against its Y-based stop-line calculation. Horizontal direction vectors are rejected by server validation for safety. This is a known geometry limitation that needs a separately reviewed crossing-engine change before supporting side-to-side camera views.
- Job/context state is in-memory, matching the current job architecture. The browser stores the active job ID and can restore a pending confirmation or poll a running job after page reload while the Flask process remains alive; a server restart still loses job state.
- Files changed: `app.py` (preliminary/official phases and job APIs), `source/media_analysis.py` (geometry validation/context confirmation and signal candidates), `templates/index.html` (Vietnamese selection/drawing/restore UI), `tests/test_media_analysis_context.py`, and `tests/test_video_delivery.py`. No weights, camera-zone settings, database schema, or model configuration changed.
- Verification: `py_compile` passed; inline browser JavaScript passed `node --check`; regression suite passed 97/97 tests. Tests cover coordinate bounds, safe direction restrictions, confirmed context isolation, preliminary phase with no result output, confirmation validation, official-run queueing, cancellation, and UI controls.
- UI/inference smoke: started a separate Flask process on port 5001 with temporary SQLite/uploads/outputs, then uploaded the existing `results/video_repair/inputs/cctv_6s_h264.mp4` (96 frames) through the browser. Real YOLO preliminary analysis completed and displayed one signal-region suggestion and five unconfirmed Stop Line candidates; Vehicle ROI was estimated, Lane ROI and direction remained unknown. The confirmation panel displayed the frame and selection/drawing controls. No official output video or violation record was created. The already-running shared server on port 5000 continued to serve the older page.
- A full video has not yet been re-run after user confirmation; selection of lane/direction/Stop Line requires a human decision from the displayed preview. No actual violation or evidence was created. Confirmed job state is currently process-local and is lost if Flask restarts; browser reload recovery works only while that process stays alive. Horizontal (left/right) crossing remains unsupported by the existing Y-oriented ViolationEngine and is rejected instead of guessed.
