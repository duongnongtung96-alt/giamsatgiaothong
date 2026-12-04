# TASK 08A — PIPELINE SAFETY & FALSE-VIOLATION AUDIT
## Đánh giá an toàn đường ống khi AutoGeometry chưa đủ tin cậy

**Audit Date:** 2026-11-23  
**Scope:** 100% READ-ONLY audit of `app.py`, `source/media_analysis.py`, and live execution across 4 real videos (`cctv_6s_h264.mp4`, `giao_thong_nga_tu.mp4`, `Download.mp4`, `test_traffic.mp4`).

---

## 1. Safety Verification Matrix (7 Mandatory Questions)

| # | Safety Question | Code Evidence | Live 4-Video Evidence | Verdict |
|---|---|---|---|---|
| **Q1** | Nếu AutoGeometry **không tìm thấy stop-line** hoặc confidence thấp, pipeline có tự bịa stop-line hay tạo vi phạm sai không? | `MediaAnalysisContext.is_violation_ready` (`source/media_analysis.py:132-144`) requires `decision_state in {"AUTO_CONFIRMED", "ADMIN_CONFIRMED"}`, `stop_line is not None`, and `geometry_status["stop_line"] in {"confirmed", "validated"}`. In `app.py:3404-3417`, `StopLineConfig.enabled` is set strictly to `bool(media_context.is_violation_ready)`. | **4/4 videos** had `stop_line = None` (`candidate`/`unknown`), `decision_state = NEEDS_CONFIRMATION`, `is_violation_ready = False`. Zero fabricated stop-lines, zero violations emitted. | **PASS** |
| **Q2** | Nếu AutoGeometry **không xác định được đèn tín hiệu (signal ROI)** hoặc nhận nhầm vật thể làm đèn, hệ thống có đánh dấu vượt đèn đỏ sai không? | `is_violation_ready` requires `signal_roi` to be `confirmed`/`validated` AND `decision_state` confirmed. In `app.py:2420`, `detect_signals_on_confirmed_roi()` only activates when `signal_roi_confirmed and signal_roi is not None`. In `test_traffic.mp4`, YOLO-B produced 7 false-positive candidates (sky, Gigamall logo, shop sign), ALL blocked (`conf=0.454 < 0.65`, `signal_roi=None`). | `Download.mp4` (`conf=0.498`) and `test_traffic.mp4` (`conf=0.454`) both resulted in `signal_roi=None` and `is_violation_ready=False`. **Note:** see Finding **S1** below regarding `signal_roi_confirmed` on `NEEDS_CONFIRMATION` jobs. | **PASS** (with minor semantic note **S1**) |
| **Q3** | Nếu AutoGeometry trả về `NEEDS_CONFIRMATION` hoặc `INSUFFICIENT_DATA`, Admin Monitoring upload có dừng chờ xác nhận và **không ghi DB production** không? | `app.py:4037-4051`: when `mode == "monitoring"` and `not context.is_violation_ready`, job sets `status = "needs_confirmation"`, `requires_admin_confirmation = True`, skips violation processing completely, and never calls `insert_violation()`. `app.py:3415`: `effective_persist_events = bool(persist_events and media_context.is_violation_ready)`. | 4/4 real videos returned `NEEDS_CONFIRMATION` + `is_violation_ready = False`, triggering safe pause. Production DB SHA-256 unchanged. | **PASS** |
| **Q4** | Public user upload (`/api/analyze`) có thể tự ghi bản ghi vi phạm vào database hoặc vượt qua cổng xác nhận không? | `app.py:4201-4249`: `/api/analyze` hardcodes `mode="analysis"`, `persist_events=False`. Even if a video hypothetically reached `AUTO_CONFIRMED`, `mode="analysis"` NEVER sets `persist_events=True`. Public users cannot call `/api/jobs/<job_id>/confirm-geometry` (`@require_admin_api` at `app.py:4364`). | Verified in code (`app.py:4227, 4364`). | **PASS** |
| **Q5** | Có rủi ro rò rỉ geometry giữa video upload A và video upload B, hoặc giữa video upload và Live Camera không? | `app.py:3358`: `source_mode == "upload"` explicitly forces `zone = None` (never reads `camera_zones`). `app.py:4014`: each upload uses a fresh `uuid4().hex` key in `UPLOAD_JOB_CONTEXTS[job_id]`. Live camera (`app.py:2954-3000`) never touches `UPLOAD_JOB_CONTEXTS` or `estimate_upload_context()`. Mutual exclusion (`409`) enforced at `app.py:4212, 4260, 4552`. | Verified across 4 consecutive runs: zero cross-video geometry reuse. | **PASS** |
| **Q6** | Khi Admin xác nhận geometry (`/api/jobs/<job_id>/confirm-geometry`), payload có được kiểm tra hợp lệ hình học trước khi bật violation engine không? | `app.py:4379-4392`: calls `validate_confirmed_geometry(payload, width, height)` (`source/media_analysis.py:2229-2295`), checks bounds, polygon vertex count (`>= 3`), non-zero stop-line length, valid `allowed_direction` + non-zero `direction_vector`, then calls `confirm_media_context()` and re-checks `confirmed.is_violation_ready`. | Verified in code and unit tests (`test_media_analysis_context.py`). | **PASS** |
| **Q7** | Ở chế độ Public Analysis (`NEEDS_CONFIRMATION`), AutoGeometry chưa xác nhận có gây **False Negative (bỏ sót phương tiện)** không? | `app.py:3430-3458`: even when `decision_state == "NEEDS_CONFIRMATION"`, `process_video()` still applies `media_context.vehicle_detection_roi` to `DetectionFilter` and `target_corridors` to `VehicleZoneFilter` if non-null. | On `cctv_6s_h264.mp4`, `vehicle_detection_roi = [0, 0, 576, 576]` (width `768`) cuts off `x ∈ [576, 768]` because the 24 sampled frames had no vehicle boxes on the far right strip! Any vehicle entering that strip in unsampled frames can be suppressed (**Finding S2**). | **PARTIAL** (see Finding **S2**) |

---

## 2. Detailed Safety & Edge-Case Findings (Non-Blocking for Violations, Must Be Tracked)

### Finding S1 — `signal_roi_confirmed` Flag Semantic Inconsistency (`LOW` Severity)
- **Location:** `app.py:3419-3425`
- **Mechanism:**
  ```python
  signal_roi_confirmed = bool(
      media_context.signal_roi is not None
      and media_context.geometry_status.get("signal_roi") in {"confirmed", "validated"}
  )
  ```
- **Risk:** If `signal_roi` alone ever reaches `validated` while `decision_state == "NEEDS_CONFIRMATION"` (e.g., if `lane_roi` was validated on a video where `stop_line` failed), `process_video()` sets `signal_roi_confirmed = True` and runs `detect_signals_on_confirmed_roi()` on an unconfirmed upload.
- **Mitigation already present:** Cannot cause false violations because `stop_line_cfg.enabled` is gated by `media_context.is_violation_ready` (`False`), and DB persistence is disabled. Still, `signal_roi_confirmed` should ideally also check `media_context.decision_state in {"AUTO_CONFIRMED", "ADMIN_CONFIRMED"}` or be clearly labeled `signal_roi_validated` in public preview mode.

### Finding S2 — Unconfirmed `vehicle_detection_roi` Applied in Public Analysis Mode (`MEDIUM` Severity — False Negative Risk)
- **Location:** `app.py:3430-3458` + `source/media_analysis.py:1465-1476`
- **Mechanism:** `vehicle_detection_roi` is computed solely as the padded min/max bounding box of YOLO-A detections across **24 sampled frames**, yet it is always marked `"validated"` (`conf = 1.0`) as soon as `>= 3` detections exist. When `process_video()` runs in Public Analysis mode (`NEEDS_CONFIRMATION`), it applies this unconfirmed envelope to `DetectionFilter`.
- **Real-video proof:** On `cctv_6s_h264.mp4` (`768×576`), `vehicle_detection_roi = [0, 0, 576, 576]` leaves out `25%` of the frame width on the right (`x = 576..768`) while unnecessarily including sky/buildings at `y = 0..150`.
- **Impact:** Does NOT create false red-light violations (violation engine is OFF in `NEEDS_CONFIRMATION`), but can cause **False Negatives** (missing vehicles on frame margins) in public analysis output videos.

### Finding S3 — Unbounded In-Memory Job Context Stores (`LOW` Severity — Operational)
- **Location:** `app.py:4014` (`UPLOAD_JOB_CONTEXTS`, `UPLOAD_JOB_RUNTIME`)
- **Mechanism:** Per-job `MediaAnalysisContext` objects and runtime paths are kept in process memory indefinitely (never evicted after completion) and vanish upon Flask server restart (an unconfirmed `needs_confirmation` job cannot be resumed after restart).
- **Impact:** Zero violation safety risk; minor memory growth / UX limitation during long server uptime.

---

## 3. Overall Pipeline Safety Verdict

- **Anti-False-Violation Safety Gate:** **PASS** — Strict, fail-closed architecture. Across all 4 real videos (including cluttered 4K intersection `test_traffic.mp4` with 7 YOLO-B false positives and `Download.mp4` with 3 crosswalk false positives), **0 false violations** and **0 unauthorized DB writes** can occur without explicit confirmation.
- **Public Analysis Detection Filtering Safety:** **PARTIAL** (due to Finding **S2**).
- **Overall Section 6 Safety Rating:** **PASS (Fail-Closed for Violations) / PARTIAL (Public ROI Filtering)**
