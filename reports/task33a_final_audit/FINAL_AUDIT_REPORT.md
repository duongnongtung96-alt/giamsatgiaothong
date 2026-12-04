# FINAL TASK 33A — PROJECT-WIDE FINAL AUDIT & ACCEPTANCE READINESS REPORT
## Hybrid YOLO11n + CBAM Red-Light Violation Detection System

- **Audit Date:** 2026-11-28
- **Audit Mode:** Read-only, evidence-based audit (0 source edits, 0 checkpoint changes, 0 fabricated results).
- **Runtime Inspected:** `.venv` Python `3.11.9` (`device=cpu`), Live Flask Server `http://127.0.0.1:5000` (`GET / -> 200`, `/favicon.ico -> 204`, `/api/violations/search -> 200`), `MAX_ACTIVE_JOBS=2`, `STALE_JOB_TIMEOUT_SECONDS=600`, `DB_PATH=data/traffic_evidence.db`, `OUTPUT_DIR=results/web_outputs`.

---

## 1. Overall Project Status

**VERDICT: `READY FOR FINAL FREEZE AFTER MINOR P1/P2 CLOSURE` (`READY WITH MANUAL GEOMETRY REVIEW`)**

- The core **Hybrid YOLO11n + CBAM** pipeline (vehicle detection, 4-boundary Monitoring Region, pre-ByteTrack spatial filtering, finite stop-line `CrossingGate`, 7-state `ViolationEngine`, event-gated YOLO-C/OCR, evidence persistence, and clean overlay) is **architecturally complete, verified on all 6 official videos, and stable**.
- **0 P0 blockers** remain in the core AI/violation pipeline.
- **3 concrete P1 items** must be closed before final freeze:
  1. Fix 2 skipped regression tests caused by a stale hardcoded `uploads/` filename prefix (so regression runs `360/360 PASS, 0 Skipped`).
  2. Complete manual Chrome browser upload & authenticated Admin UI acceptance (cannot be automated via Chrome MCP due to local-path sandbox & no default admin password).
  3. Explicitly document/accept the **Official Dataset Video OCR** limitation (3/3 `AUTO_CONFIRMED` official CCTV 720p videos have `42×27–49×38 px` blurry plates returning `UNKNOWN`; no official video has sufficient resolution for Tesseract exact match).

---

## 2. Actual Architecture Verification (Code & Runtime Inspected)

| Subsystem | Verified Implementation (Source & Functions) | Verified Runtime Behavior | Status |
| :--- | :--- | :--- | :---: |
| **YOLO-A + CBAM** | `models/yoloA/best.pt` (`5.23 MB`, CBAM Layer 17), `app.py:process_traffic_frame`, `source/vehicle_zones.py:DetectionFilter`, `PreTrackByteTracker` | Filters out-of-corridor boxes **before** ByteTrack (`364/922` on `398`, `65/582` on `410`, `320/528` on `428`); unified `bottom-center = ((x1+x2)/2, y2)` | **PASS** |
| **YOLO-B + CBAM** | `models/yoloB/best.pt` (`5.23 MB`, CBAM Layer 17), `source/violation_engine.py:SignalStateSmoother(w=5, min=2, hold=4)`, `app.py:verify_signal_roi_lamp_state` | Confirmed `RED` on `145/146` (`398`), `132/133` (`410`), `103/104` (`428`); `99.34%` 3-state `G→Y→R` accuracy on `Download.mp4`, `0` flicker | **PASS** |
| **YOLO-C + CBAM & OCR** | `models/yoloC/best.pt` (`5.23 MB`, CBAM Layer 17), `app.py:TrackCropBuffer`, `resolve_violation_plate_from_crops`, `ocr_plate_details`, `source/plate_validator.py` | **Strictly event-gated:** `yoloC_analysis=0` on 6/6 official videos; `yoloC_event=1` ONLY on confirmed violators (`398`, `410`, `428`) and `0` on `388/420/Download`; gated OFF on static intersection images (`GATED_OFF_REQUIRES_VIOLATION_CONFIRMED`) | **PASS (Gating) / PARTIAL (OCR)** |
| **Road ROI, Monitoring Region & Stop-line** | `models/yoloD/best.pt` (`5.74 MB`, CBAM Layer 17), `source/media_analysis.py:estimate_image_geometry`, `evaluate_geometry_decision`, `source/spatial_intelligence.py` | 4-boundary `Monitoring Region` (`MON-1`), `CLOSEUP_VEHICLE_PHOTO` vs `INTERSECTION_SCENE`, fail-closed `NEEDS_CONFIRMATION` when geometry lacks evidence | **PASS** |
| **CrossingGate & ViolationEngine** | `source/crossing_gate.py:CrossingGate`, `source/violation_engine.py:ViolationEngine`, `source/track_ledger.py:VehicleTrackLedger` | Finite segment `s ∈ [0,1]`, unified linearly interpolated `crossing_timestamp` (`|diff|=0.00000000` across Gate/Engine/DB), 3-frame trace (`before/crossing/after`), 7-state machine, `0` duplicate events | **PASS** |
| **Evidence & SQLite Persistence** | `app.py:record_violation`, `source/violation_record_service.py`, `data/traffic_evidence.db` (4 tables) | Isolated 6-video DB: `3` rows, `0` duplicates, per-component `evidence_completeness` (`4/4` on `398` & `428`, `3/4` + `plate_crop_reason` on `410`). Production DB intact (`3` rows: `1` real pending + `2` `test_only=1` demo seeds, `1` hashed admin account) | **PASS** |
| **Web Backend & Frontend** | `app.py` (Flask, RBAC, `_prune_stale_active_jobs_locked`, `active_job_count`), `templates/index.html` (`renderRecognitionResults`, `renderImageAnalysisResults`) | Live server up (`HTTP 200`); idle `needs_confirmation` jobs no longer exhaust CPU capacity; clean 5-column video table + static image assessment card; clean video overlay (no giant red `"Vùng vi phạm"` box, no `"OCR: UNKNOWN"` card over car) | **PASS (Backend/Public UI) / NOT VERIFIED (Chrome Upload)** |

---

## 3. Six-Video Official Acceptance Matrix (`datasets/test_videos/` ONLY)

Evidence source: `reports/task32c_integrated_acceptance/official_6videos_integrated_e2e.json` & `isolated_official_6videos.db`.

| # | Actual Filename | Input Properties | Completion & FPS | Traffic Light | Vehicle Det & Pre-Track Filter | Geometry & Stop-line | Confirmed Violations | False Positives | Evidence Images | OCR Result | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| 1 | `1795532625388_213613169602811173_4786259612591525823.mp4` | `1280×720`, `119f`, `27.40fps`, `4.34s` | Done (`6.24 FPS`, `32.03s`, MP4 OK) | `unknown:119` (unconfirmed) | `864` raw, `14` dup filtered, `3` tracks | `NEEDS_CONFIRMATION` (fail-closed) | `0` (awaits Admin Review) | `0` | `0` rows | N/A (`yoloC=0`) | **PASS (Fail-Closed)** |
| 2 | `1795532625398_213613169602811173_4786259612591525823.mp4` | `1280×720`, `146f`, `27.67fps`, `5.28s` | Done (`5.12 FPS`, `39.16s`, MP4 OK) | `red:145`, `unk:1` (`red` at f70) | `922` raw, **`364` filtered**, `2` tracks | `AUTO_CONFIRMED`, `[273,675,813,675]` | **`1`** (`T5`, `f69→f70→f71`, `s=0.391`, `t=2.505s`) | `0` | **4/4** (orig, ann, veh, plate) | `UNKNOWN` (`49×38 px` blurry) | **PASS (Behavior) / OCR Blocked by Res** |
| 3 | `1795532625410_213613169602811173_4786259612591525823.mp4` | `1280×720`, `133f`, `28.50fps`, `4.67s` | Done (`5.67 FPS`, `33.11s`, **WebM fallback**) | `red:132`, `unk:1` (`red` at f70) | `582` raw, **`65` filtered**, `1` track | `AUTO_CONFIRMED`, `[632,642,1052,642]` | **`1`** (`T2`, `f69→f70→f71`, `s=0.291`, `t=2.437s`) | `0` | **3/4** (`plate_crop=False` + reason) | `UNKNOWN` (YOLO-C `0` box `f65..76`) | **PASS (Behavior) / OCR Blocked by Res** |
| 4 | `1795532625420_213613169602811173_4786259612591525823.mp4` | `1280×720`, `131f`, `26.94fps`, `4.86s` | Done (`7.07 FPS`, `27.89s`, MP4 OK) | `unknown:131` (unconfirmed) | `1090` raw, `9` tracks | `NEEDS_CONFIRMATION` (fail-closed) | `0` (`1` after Admin Review in Task 14G) | `0` | `0` rows | N/A (`yoloC=0`) | **PASS (Fail-Closed)** |
| 5 | `1795532625428_213613169602811173_4786259612591525823 - Copy.mp4` | `1280×720`, `104f`, `27.17fps`, `3.83s` | Done (`4.24 FPS`, `30.50s`, MP4 OK) | `red:103`, `unk:1` (`red` at f13) | `528` raw, **`320` filtered**, `1` track | `AUTO_CONFIRMED`, `[452,680,1120,680]` | **`1`** (`T1`, `f12→f13→f14`, `s=0.517`, `t=0.446s`) | `0` | **4/4** (orig, ann, veh, plate) | `UNKNOWN` (`42×27 px` blurry) | **PASS (Behavior) / OCR Blocked by Res** |
| 6 | `Download.mp4` | `768×576`, `452f`, `29.93fps`, `15.10s` | Done (`7.91 FPS`, `67.65s`, MP4 OK) | `unknown:452` (`99.34%` in confirmed ROI) | `7218` raw, `4` dup filtered, `62` tracks | `NEEDS_CONFIRMATION` | **`0`** | **`0`** | `0` rows | N/A (`yoloC=0`) | **PASS (0 FP)** |

---

## 4. Website Acceptance Matrix (Automated vs. Real Browser Strictly Separated)

| Workflow Area | Automated API / Unit Evidence | Real Chrome Browser Evidence | Final Status |
| :--- | :--- | :--- | :---: |
| Application startup (`http://127.0.0.1:5000`) | `GET / -> 200`, `/favicon.ico -> 204` | Loaded cleanly, `0` Console errors, `0` Network 4xx/5xx | **PASS** |
| Login & RBAC permissions | `test_admin_features.py` PASS | Public hides Admin controls; wrong password `admin/admin123` rejected cleanly | **PASS (Public & Auth Guard) / NOT VERIFIED (Authenticated Admin Session)** |
| Violation lookup & search | `test_plate_lookup_accepts_all_required_written_formats` PASS | `GET /api/violations/search?plate=30A-123.45` -> HTTP 200, clean UI render | **PASS** |
| Video & Image Upload + Processing | `test_video_delivery.py` & `test_task32c_recovery.py` PASS | Blocked by Chrome MCP local file sandbox | **NOT VERIFIED (Manual Browser Test Required)** |
| Result visualization, Violation display, Evidence thumbnails & OCR display | `test_task18_runtime_ui_closure.py`, `test_task32c_recovery.py` PASS | Exact 5-column AI table template verified; live post-upload render unverified in Chrome | **NOT VERIFIED (Manual Browser Test Required)** |

---

## 5. OCR Acceptance Results

- **Official 6-Video Dataset (`datasets/test_videos/`):** **`0/3` Exact Match (`BLOCKED BY SOURCE RESOLUTION`)** — plates in `398` (`49×38 px`), `410` (washed-out white plate next to blue `"TẬP LÁI"` placard, `0` YOLO-C hits across `f65..76`), and `428` (`42×27 px`) fall below Tesseract's legible character height. Returning `UNKNOWN` with explicit `plate_crop_reason` is honest and safe.
- **Controlled Non-Train Plate GT Set (`N=5` readable + `4` negatives):** **`4/5 (80.0%)` Exact Match**, `42/43 (97.7%)` Char Acc, `0%` False Alarm (`pad=0%`, `PSM 6/7/11`, dict-off). Marked **`PARTIAL`** due to small GT sample size (`N=5`).
- **Event-Gating Proof:** `yoloC_analysis = 0` on 6/6 official videos; `yoloC_event = 1` ONLY after `VIOLATION_CONFIRMED` on `398/410/428`.

---

## 6. Test Results Summary (`PASS / FAIL / SKIPPED / NOT VERIFIED`)

Source: `reports/task32c_integrated_acceptance/final_test_results.txt` (`ACTUAL_EXIT_CODE: 0`, `24.498s`).

- **PASS:** **`358`** tests
- **FAIL:** **`0`** tests
- **ERRORS:** **`0`** tests
- **SKIPPED:** **`2`** tests *(NOT reported as PASS!)*:
  1. `tests/test_critical_image_geometry.py::test_ad_banner_outside_vehicle_or_upper_wall_never_drawn_as_plate` — *Root cause:* hardcoded stale filename `uploads/3ae23d4d76f24a548661497f2765a4fc_...94a446f7e031dcb1c8336c4dc3c19c40.jpg` (actual file on disk has prefix `1395a000aff14e1ea01e74bc7513db97_...94a446f7e031dcb1c8336c4dc3c19c40.jpg`). **Fixture-path bug, NOT a code defect.**
  2. `tests/test_task31_monitoring_region.py::test_diagnostic_image_filters_far_upstream_motorbikes_from_monitoring_output` — *Root cause:* identical stale hardcoded upload prefix. **Fixture-path bug, NOT a code defect.**
- **NOT VERIFIED:**
  1. Live Chrome Browser local file upload (image & video) & post-upload result/evidence rendering.
  2. Live Chrome Authenticated Admin UI (`Hồ sơ vi phạm`, Geometry Review, PDF report download).
  3. Live RTSP physical camera stream (`source/live_camera.py` unit-tested with mocks only).

---

## 7. Outstanding Defects (P0 / P1 / P2)

- **P0 (Critical Blockers):** **None (`0`)**.
- **P1 (Must Close Before Final Freeze):**
  1. **2 Skipped Regression Tests:** Hardcoded stale upload prefix in `tests/test_critical_image_geometry.py` and `tests/test_task31_monitoring_region.py` causes 2 real-image integration tests to skip silently.
  2. **Manual Browser Acceptance Gap:** Chrome upload of `61K-102.75`, `398.mp4`, and Authenticated Admin `Hồ sơ vi phạm` / `Geometry Review` remain `NOT VERIFIED` in a real browser.
  3. **Official Video OCR Source Limitation:** Document explicitly in thesis Chapter 3 that `398/410/428` CCTV 720p plates (`42×27–49×38 px`) are below Tesseract legibility threshold (do not overclaim video OCR on official CCTV).
- **P2 (Minor / Non-Blocking):**
  1. **Windows FFmpeg Rename `WinError 5` on `410`:** In `app.py:transcode_video_for_web`, replacing `.mp4` with `_h264.mp4` occasionally hits `WinError 5: Access is denied` on Windows, causing fallback to `.webm` (which is still readable, but retry-with-short-backoff or returning `_h264.mp4` directly is cleaner).
  2. **Production DB Housekeeping:** `data/traffic_evidence.db` has `131` accumulated `camera_zones` rows and `1` old `pending` violation row (`id=1`, `30-H89234`) from earlier tests.
  3. **Host `C:` Drive Disk Space:** `C:` drive ran low on free space during Task 32 (non-code host environment risk during demo).

---

## 8. Exact Files & Functions Requiring Modification (Minimal Closure Only)

| Priority | File | Exact Function / Line | Minimal Change Required |
| :---: | :--- | :--- | :--- |
| **P1** | `tests/test_critical_image_geometry.py` | `test_ad_banner_outside_vehicle_or_upper_wall_never_drawn_as_plate` (`L49–L60`) | Replace hardcoded `3ae23d4d...` filename with glob `*94a446f7e031dcb1c8336c4dc3c19c40.jpg` (matching `test_task32c_recovery.py`) |
| **P1** | `tests/test_task31_monitoring_region.py` | `test_diagnostic_image_filters_far_upstream_motorbikes_from_monitoring_output` (`L50–L60`) | Replace hardcoded `3ae23d4d...` filename with glob `*94a446f7e031dcb1c8336c4dc3c19c40.jpg` |
| **P2** | `app.py` | `transcode_video_for_web` (`L4540–L4615`) | On `PermissionError` (`WinError 5`) during `os.replace(converted_path, video_path)`, retry briefly or return `converted_path` (`_h264.mp4`) directly so H.264 playback is preserved instead of falling back to WebM |

*(No changes required to YOLO-A/B/C/D checkpoints, `ViolationEngine`, `CrossingGate`, `VehicleTrackLedger`, `media_analysis.py`, or SQLite schema.)*

---

## 9. Recommended Final Closure Sequence (To Freeze the Graduation Project)

1. **Step 1 (2 min — P1 Test Fix):** Apply the 2 glob fixes in `tests/test_critical_image_geometry.py` and `tests/test_task31_monitoring_region.py` (+ optional P2 `WinError 5` fallback in `app.py:transcode_video_for_web`).
2. **Step 2 (1 min — Final Regression):** Run `.\.venv\Scripts\python.exe scripts\run_regression.py` once to confirm **`360/360 PASS, 0 Failed, 0 Errors, 0 Skipped`**.
3. **Step 3 (5 min — Manual Browser Acceptance by User):** Free space on `C:` drive, open `http://127.0.0.1:5000` in Chrome (`Ctrl+F5`), and manually verify:
   - Upload `61K-102.75` → confirm clean overlay + `NEEDS_GEOMETRY_REVIEW` card + `GATED_OFF` OCR.
   - Upload `datasets/test_videos/1795532625398_...mp4` (`398`) → confirm smooth processing (no HTTP 429), clean orange-red stop-line, padded red violation box, 5-column table with 1 violation.
   - Log in with CLI-created Admin account → verify `Hồ sơ vi phạm`, evidence images, and `Geometry Review` on `388`/`420`.
4. **Step 4 — Freeze Release:** Tag/freeze the Hybrid YOLO11n + CBAM repository for graduation defense; only after freezing, proceed to any separate YOLO11n baseline comparison experiments for Thesis Chapter 3.
