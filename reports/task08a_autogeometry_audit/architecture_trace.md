# TASK 08A — ARCHITECTURE TRACE & MODE SEPARATION AUDIT
## AutoGeometry Pipeline & Uploaded Video vs Live Camera Separation

**Audit Date:** 2026-11-23  
**Scope:** 100% READ-ONLY code trace against `source/media_analysis.py`, `source/stop_line_geometry.py`, and `app.py`.

---

## 1. End-to-End Uploaded Video AutoGeometry Call Graph

```mermaid
flowchart TD
    U1["POST /api/analyze hoặc /api/monitoring/upload (app.py:4201-4288)"] --> U2["_enqueue_upload_job() (app.py:4012-4119)"]
    U2 --> U3["Job thread: process_video(..., source_mode='upload', media_context_override=None) (app.py:4024)"]
    U3 --> U4["estimate_upload_context() (source/media_analysis.py:1303-1992)"]
    U4 --> S1["Sample <= 24 uniform frames (sample_count = min(24, total_frames))"]
    S1 --> S2["YOLO-A: vehicle detections + bottom-center footpoints (L1337-1371)"]
    S1 --> S3["YOLO-B: signal detections + area/height/aspect filter (L1372-1392)"]
    S1 --> S4["YOLO-D: stop-line segmentation masks (L1393-1434)"]
    S2 --> T1["_associate_vehicle_samples() greedy 1-step tracker (L281-318)"]
    T1 --> R1["Road ROI envelope: min/max bbox of all vehicles (L1465-1476)"]
    T1 --> L1["Lane / Approach corridors & Lane ROI polygon (L1477-1527)"]
    T1 --> D1["Direction candidates & dominant direction (L1640-1694)"]
    S3 --> G1["Signal ROI clustering & temporal/spatial scoring (L1528-1639)"]
    S4 --> SL1["aggregate_stop_line_masks() -> YOLO-D stop-line (source/stop_line_geometry.py:121-205)"]
    SL1 --> SL2["If YOLO-D rejected/missing: OpenCV Hough fallback + crosswalk suppression (L1695-1817)"]
    R1 & L1 & D1 & G1 & SL2 --> DEC["Decision Gate: AUTO_CONFIRMED / NEEDS_CONFIRMATION / INSUFFICIENT_DATA (L1818-1957)"]
    DEC --> ART["write_geometry_artifacts(): JSON + full overlay MP4 + <=8 evidence JPGs (L2179-2226)"]
    ART --> GATE{"mode == 'monitoring' AND NOT context.is_violation_ready?"}
    GATE -- "Yes (4/4 real videos)" --> PAUSE["Job status = 'needs_confirmation', violation/DB disabled (app.py:4037-4051)"]
    PAUSE --> ADM["Admin POST /api/jobs/<job_id>/confirm-geometry (app.py:4363-4465)"]
    ADM --> CONF["validate_confirmed_geometry() -> confirm_media_context() -> rerun process_video(media_context_override=confirmed)"]
    GATE -- "No (public analysis mode)" --> PUB["process_video() runs detection/tracking with StopLineConfig(enabled=False), persist_events=False (app.py:3404-3417)"]
```

---

## 2. Step-by-Step Pipeline Trace (Exact Files & Line Numbers)

| Stage | File & Symbol | Lines | Exact Behavior |
|---|---|---|---|
| **Upload entry (Public)** | `app.py` → `analyze_video()` | `4201-4249` | Public endpoint; forces `mode="analysis"`, `persist_events=False`, rejects if live camera is running (`409`). |
| **Upload entry (Admin)** | `app.py` → `upload_monitoring_video()` | `4252-4288` | `@require_admin_api`; enqueues `mode="monitoring"`; rejects if live camera is running (`409`). |
| **Job Orchestration** | `app.py` → `_enqueue_upload_job()` | `4012-4119` | Creates fresh `job_id = uuid4().hex`; runs `estimate_upload_context()` first if `mode == "monitoring"`; pauses job at `needs_confirmation` when `not context.is_violation_ready`; stores per-job context in `UPLOAD_JOB_CONTEXTS[job_id]`. |
| **Frame Sampling** | `source/media_analysis.py` → `estimate_upload_context()` | `1303-1336` | Reads video metadata; uniformly samples `min(24, frame_count)` frame indices via `np.linspace`. |
| **YOLO-A Vehicle Pass** | `source/media_analysis.py` | `1337-1371` | Runs YOLO-A (`conf=0.25`) on sampled frames; records vehicle boxes and bottom-center footpoints `(cx, y2)`. |
| **YOLO-B Signal Pass** | `source/media_analysis.py` | `1372-1392` | Runs YOLO-B (`conf=0.25`); keeps boxes in upper/mid frame (`y2 <= 0.75 * h`, `area >= 120px²`). **Note:** Class label (`red`/`yellow`/`green`) is ignored during signal ROI estimation and not stored in `MediaAnalysisContext`. |
| **YOLO-D Stop-Line Pass** | `source/media_analysis.py` + `source/stop_line_geometry.py` | `1393-1434`, `121-205` | Runs YOLO-D segmentation (`conf=0.20`) on sampled frames; accumulates masks into `aggregate_stop_line_masks()`. Rejects if `mean_conf < 0.25`, `support_ratio < 0.25`, `above_road_surface`, `outside_lane_roi`, or `other_traffic_branch`. |
| **Trajectory Association** | `source/media_analysis.py` → `_associate_vehicle_samples()` | `281-318` | Greedy 1-step nearest-neighbor centroid matcher requiring `sample_index - previous_sample_index <= 1`. Any 1-frame miss or fast jump across `frame_count/24` frames splits the track. |
| **Road ROI Estimation** | `source/media_analysis.py` | `1465-1476` | Computes `[min_x, min_y, max_x, max_y]` bounding box across ALL vehicle boxes (padded), regardless of lane/direction. Always marks `geometry_status["vehicle_detection_roi"] = "validated"` when `len(all_vehicle_boxes) >= 3`, while `as_dict()` hardcodes `"road_roi_status": "candidate"`. |
| **Lane & Approach Estimation** | `source/media_analysis.py` | `1477-1527` | Filters moving trajectories (`>= 3` obs, displacement threshold). Requires `>= 3` tracks per direction cluster to form a lane candidate and `>= 6` tracks + confidence `>= 0.75` for `validated`. |
| **Direction Estimation** | `source/media_analysis.py` | `1640-1694` | Aggregates moving trajectories globally across all branches (`up`/`down`/`left`/`right`). Requires `>= 8` tracks, agreement `>= 0.60`, and confidence `>= 0.75` for `validated`. **`direction_vector` is never populated (`None`)** by auto-estimation. |
| **Signal ROI Estimation** | `source/media_analysis.py` | `1528-1639` | Clusters YOLO-B boxes spatially, scores temporal consistency + spatial plausibility + lane alignment. `>= 0.65` → `estimated`; `>= 0.80` AND `lane_roi is not None` → `validated`. |
| **Stop-Line Fallback (Hough)** | `source/media_analysis.py` | `1695-1817` | Runs Canny + `HoughLinesP` on sampled frames, merges double edges, suppresses pedestrian crosswalks (`_detect_pedestrian_crossing_clusters`), filters near-horizontal lines inside/near lane corridor. Can only reach `validated` when `lane_roi` and `allowed_direction` exist and score `>= 0.55`. |
| **Decision Gate** | `source/media_analysis.py` | `117-144`, `1818-1957` | `AUTO_CONFIRMED` requires ALL 5 components (`vehicle_detection_roi`, `lane_roi`, `signal_roi`, `stop_line`, `allowed_direction`) to have `status in {"confirmed", "validated"}` AND `confidence >= 0.85`. `is_violation_ready` additionally requires `decision_state in {"AUTO_CONFIRMED", "ADMIN_CONFIRMED"}` and non-null coordinates for all 5 fields. |
| **Artifact Generation** | `source/media_analysis.py` → `write_geometry_artifacts()` | `2179-2226` | Writes `<stem>_geometry.json`, full-length `<stem>_geometry_overlay.mp4`, and up to 8 `<stem>_evidence_*.jpg` frames into `results/web_outputs/geometry/<job_id>/` (or custom output dir). |
| **Admin Confirmation** | `app.py` → `confirm_upload_geometry()` | `4363-4465` | `@require_admin_api`; validates Admin JSON payload via `validate_confirmed_geometry()`, upgrades context via `confirm_media_context()` (`decision_state = "ADMIN_CONFIRMED"`), persists audit fields (`confirmed_by`, `confirmed_at`, `geometry_source="admin_upload_confirmation"`), and spawns `run_confirmed()` thread with `media_context_override=confirmed`. |
| **Analysis Pipeline Gate** | `app.py` → `process_video()` | `3350-3465` | When `source_mode == "upload"`: forces `zone = None`, uses `media_context_override` or runs `estimate_upload_context()`. Sets `stop_line_cfg.enabled = bool(media_context.is_violation_ready)` and disables DB persistence unless `persist_events and media_context.is_violation_ready`. |

---

## 3. Mode Separation Audit: Uploaded Video vs Live Camera

| Dimension | Uploaded Video (`source_mode="upload"`) | Live Camera (`source_mode="live_camera"`) | Separation Verdict |
|---|---|---|---|
| **Entry Endpoints** | `/api/analyze` (Public), `/api/monitoring/upload` (Admin), `/api/jobs/<job_id>/confirm-geometry` (Admin) (`app.py:4201, 4252, 4363`) | `/api/camera-zones/<camera_id>` (Admin), `/api/live-camera/start` / `stop` / `status` (Admin) (`app.py:4505-4610`) | **PASS** — distinct routes & RBAC |
| **Geometry Source** | `MediaAnalysisContext` from `estimate_upload_context()` (or Admin per-job override in `UPLOAD_JOB_CONTEXTS[job_id]`). Explicitly sets `zone = None` (`app.py:3358`). | `get_camera_zone(camera_id)` from SQLite `camera_zones` table (`app.py:2954-3000`). | **PASS** — zero config bleed |
| **AutoGeometry Execution** | Runs on every uploaded video (`app.py:3386-3395`, `4024-4036`). | **NEVER** called in `_live_camera_processor()` (`app.py:2954-3085`). | **PASS** — completely isolated |
| **Cross-Video Isolation** | Each upload creates unique `job_id = uuid4().hex`; `UPLOAD_JOB_CONTEXTS` keyed strictly by `job_id`. No static/global geometry reused across uploads. | Fixed per `camera_id` stored in SQLite `camera_zones`. | **PASS** — no cross-video leakage |
| **Concurrency Lock** | Rejects upload (`409 Conflict`) while live camera thread is active (`app.py:4212`, `4260`). | Rejects live camera start (`409 Conflict`) while upload job is running (`app.py:4552`). | **PASS** — mutual exclusion enforced |
| **Violation Persistence State** | `geometry_confirmation_state` = `AUTO_CONFIRMED` / `ADMIN_CONFIRMED` (blocked when `NEEDS_CONFIRMATION` / `INSUFFICIENT_DATA`). | `geometry_confirmation_state` = `CAMERA_CONFIGURED` (`app.py:3071`, `3385`). | **PASS** — distinct audit provenance |

---

## 4. Architectural Bottlenecks Identified in Code Trace

1. **Threshold & Coupling Deadlock (`media_analysis.py:117-129` vs `1818-1957`):**
   - `AUTO_CONFIRMED` requires **all 5 fields `>= 0.85`**, yet individual estimators cap or calibrate below `0.85` (e.g., Hough `stop_line` validates at `0.55`, `lane_roi` validates at `0.75`, `signal_roi` validates at `0.80`).
   - Hard dependency cascade: `lane_roi` requires `>= 3` moving tracks → on red-light clips where compliant traffic is stopped, `lane_roi = None` → forces `allowed_direction = None`, blocks `signal_roi` from reaching `validated` (even at `0.966` on `giao_thong_nga_tu.mp4`!), and caps Hough `stop_line` at `candidate` (`0.194`–`0.308`) even when visually dead-on.
2. **Global vs Per-Approach Direction Evaluation (`media_analysis.py:1640-1694`):**
   - Computes dominant direction agreement across ALL trajectories in the frame (`up` + cross-traffic `left`), causing multi-approach intersections (`Download.mp4`: 19 `up` vs 10 `left` → `19/32 = 0.594 < 0.60`) to fail direction validation even when the primary corridor (`lane_roi`) is clearly `up`.
3. **Missing `direction_vector` in AutoGeometry (`media_analysis.py:1900-1957`):**
   - `estimate_upload_context()` never computes `direction_vector`, leaving it `None`, whereas `validate_confirmed_geometry()` (`L2270`) requires a non-zero `direction_vector` for Admin confirmation.
4. **YOLO-D Model Domain Mismatch (`0/4` real videos usable):**
   - `models/yoloD/best.pt` produces low-confidence or background masks (`0.016`–`0.150` on 3 videos; `outside_lane_roi` on `Download.mp4`), forcing fallback to OpenCV Hough on 4/4 videos.
5. **Full-Video Re-Encode Cost in `write_geometry_artifacts()` (`L2179-2226`):**
   - Overlays and re-encodes every frame of the source video (`497` 4K frames in `test_traffic.mp4` → `36.04s` total AutoGeometry time), creating high upload latency on 4K inputs.
