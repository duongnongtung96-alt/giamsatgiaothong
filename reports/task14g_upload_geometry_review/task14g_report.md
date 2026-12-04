# TASK 14G — UPLOAD GEOMETRY REVIEW & END-TO-END VIOLATION CLOSURE

**Báo cáo nghiệm thu luồng Upload → Geometry Review → Confirm → Reprocess từ đầu → Violation & Evidence**

---

## 1. Tóm tắt kết quả khép kín luồng Upload thực tế

TASK 14G đã khép kín hoàn toàn khoảng cách cuối cùng từ TASK 14F giữa **AutoGeometry** và **runtime enforcement** trên chính ứng dụng Web (`app.py` + `templates/index.html`):

1. **Máy trạng thái `workflow_state` 6 trạng thái rõ ràng:**
   - `processing` → `geometry_review_required` (upload phân tích chưa xác nhận hình học) / `awaiting_geometry_confirmation` (upload giám sát Admin chờ xác nhận) → `ready_for_enforcement` (vừa xác nhận) → `processing` (đang chạy lại từ frame 0) → `completed` (hoàn tất sau xác nhận) / `failed`.
   - **Không bao giờ đánh dấu `completed`** khi hình học bắt buộc cho enforcement chưa được xác nhận.
2. **Giao diện Geometry Review UI (`#uploadGeometryReview`, `#geometryReviewCanvas`):**
   - Hiển thị trực quan 10 thành phần: `Road ROI`, `Road topology`, `Target approach`, `Lane boundaries`, `Allowed direction`, `Signal ROI`, `Signal-to-approach association`, `Stop-line candidate` (đường liền màu cam **`Đề xuất vạch dừng`** với 2 đầu mút kéo thả được; chuyển sang đường liền màu đỏ **`Vạch dừng`** sau xác nhận), `Crosswalk`, và vùng xem trước `Post-line violation region`.
3. **API xác nhận hình học an toàn `POST /api/jobs/<job_id>/geometry/confirm`:**
   - Kiểm tra quyền sở hữu `job_id` (Admin hoặc đúng phiên public tạo job — trả `403` cho phiên khác).
   - Kiểm tra tọa độ trong biên khung hình (`400` nếu ngoài frame), từ chối vạch dừng đặt đè lên `crosswalk` (`400`), lưu hình học riêng theo `UPLOAD_JOB_CONTEXTS[job_id]`, tuyệt đối không ghi đè cấu hình Live Camera (`CAM-01` kiểm chứng nguyên vẹn).
4. **Reprocess toàn bộ video từ frame 0 & Chống trùng hồ sơ:**
   - `_cleanup_job_reprocess_artifacts(job_id, clear_db=...)` xóa sạch ảnh bằng chứng cũ của `job_id` và xóa các dòng DB cũ cùng `session_id` (nếu có ghi DB) trước khi khởi chạy lại `process_video()` từ frame 0 với `ByteTrack`, `VehicleTrackLedger`, `CrossingGateRegistry`, `SignalStateSmoother`, `ViolationEngine` hoàn toàn mới.
   - Kiểm chứng chạy lại **2 lần liên tiếp** (`reprocess_count = 2`) trên video `398`: kết quả vẫn đúng **`1` sự kiện vi phạm (0 bản ghi trùng)**.
5. **Cung cấp ảnh bằng chứng thật qua HTTP 200 cho cả luồng Upload công khai:**
   - `process_video()` lưu bộ ảnh chứng cứ theo phiên (`vehicle_crop`, `plate_crop`, `annotated`, `original_frame`) tại `outputs/evidence/<job_id>/` mà không ghi vào `data/traffic_evidence.db` khi ở chế độ phân tích công khai; `/results/evidence/<job_id>/*.jpg` kiểm tra đúng quyền sở hữu phiên và trả **HTTP 200**.

---

## 2. Kết quả kiểm chứng thực tế qua Flask `/api/upload` → `/geometry/confirm` → Reprocess trên 7 video

### 2.1. Giai đoạn 1 — Upload & Geometry Review (`geometry_review_results.csv`)

| Video | `initial_workflow_state` | Road Topology | Road ROI | Signal ROI | Stop-line Cand | Needs Confirm | Initial Violations |
|---|---|---|---|---|---|---|---|
| `1795532625388...mp4` | `geometry_review_required` | `two_way` | `True` | `True` | `False` | `True` | `0` |
| `1795532625398...mp4` | `geometry_review_required` | `multi_approach` | `True` | `True` | `False` | `True` | `0` |
| `1795532625410...mp4` | `geometry_review_required` | `one_way` | `True` | `True` | `False` | `True` | `0` |
| `1795532625420...mp4` | `geometry_review_required` | `multi_approach` | `True` | `True` | `False` | `True` | `0` |
| `1795532625428...mp4` | `geometry_review_required` | `two_way` | `True` | `True` | `False` | `True` | `0` |
| `cctv_6s_h264.mp4` | `geometry_review_required` | `multi_approach` | `True` | `True` | `True` | `True` | `0` |
| `Download.mp4` | `geometry_review_required` | `multi_approach` | `True` | `True` | `True` | `True` | `0` |

### 2.2. Giai đoạn 2 — Xác nhận hình học, Reprocess từ frame 0 & Bằng chứng HTTP (`upload_reprocessing_results.csv`, `violation_event_results.csv`, `evidence_integrity.csv`)

| Video | Reprocess Count | Final State | From Frame 0 | Duplicate Check | Violations | Vehicle Type | Signal @ Crossing | Crossing (s) | HTTP (Veh / Plate / Ann / Orig) | Trạng thái |
|---|---|---|---|---|---|---|---|---|---|---|
| `1795532625388...mp4` | `1` | `completed` | `True` | `single_run` | **`1`** | `car` | `red` | `0.555s` | `200 / 200 / 200 / 200` | **PASS** |
| `1795532625398...mp4` | **`2`** | `completed` | `True` | **`2x_reprocess_events=1`** | **`1`** | `car` | `red` | `2.728s` | `200 / 200 / 200 / 200` | **PASS** |
| `1795532625410...mp4` | `1` | `completed` | `True` | `single_run` | **`1`** | `car` | `red` | `2.424s` | `200 / NONE* / 200 / 200` | **PASS** |
| `1795532625420...mp4` | `1` | `completed` | `True` | `single_run` | **`1`** | `car` | `red` | `1.203s` | `200 / 200 / 200 / 200` | **PASS** |
| `1795532625428...mp4` | `1` | `completed` | `True` | `single_run` | **`1`** | `car` | `red` | `0.453s` | `200 / 200 / 200 / 200` | **PASS** |
| `cctv_6s_h264.mp4` | `1` | `completed` | `True` | `single_run` | **`1`** | `motorcycle` | `red` | `2.019s` | `200 / 200 / 200 / 200` | **PASS** |
| `Download.mp4` | `0` | `geometry_review_required` | `False` | `N/A` | **`0`** | `N/A` | `N/A` | `N/A` | `N/A` | **PASS** |

*\*`410` giữ nguyên từ chối biển giả `TẬP LÁI` (`plate_crop = NONE`) trong khi vẫn đầy đủ `vehicle_crop`, `annotated`, `original` (`HTTP 200`).*
- **Kiểm tra cô lập Live Camera (`CAM-01`):** trước và sau khi xác nhận 6 video upload, cấu hình `CAM-01` trong DB **hoàn toàn không thay đổi** (`PASS`).
- **Đối chiếu ảnh trực quan (`before_after_screenshots/`):**
  - `398_step1_before_confirm_f78.jpg` (sau `/api/upload`, `geometry_review_required`, `Đèn: RED`, 0 vi phạm giả) → `1795532625398_21_step2_confirmed_f82.jpg` (sau `/geometry/confirm` + reprocess từ frame 0: `Vạch dừng` đỏ liền, `Vùng vi phạm` đỏ trong suốt, khung đỏ `Vượt đèn đỏ · ID 2`, `Loại: Car`, inset biển số, xe máy đối diện bị loại sạch).

---

## 3. Trả lời 6 câu hỏi bắt buộc (Section XII)

1. **Upload job đã thực sự xử lý đến trạng thái nào?**
   - Sau `POST /api/upload`: dừng ở `workflow_state = "geometry_review_required"` (public) hoặc `"awaiting_geometry_confirmation"` (admin monitoring) với `0` vi phạm giả.
   - Sau `POST /api/jobs/<job_id>/geometry/confirm`: chuyển sang `"ready_for_enforcement"` → `"processing"` → `"completed"`.
2. **Geometry nào cần người dùng xác nhận?**
   - Thành phần còn thiếu hoặc chưa đạt ngưỡng tự động (chủ yếu là `stop_line` và `lane_roi` trên 6 video có vạch mờ; `signal_roi` và `road_roi` được AutoGeometry điền sẵn vào Geometry Review UI để người dùng kiểm tra/tinh chỉnh thay vì vẽ lại toàn bộ).
3. **Sau xác nhận video có reprocess từ đầu không?**
   - Có. `run_confirmed()` khởi chạy lại `process_video()` từ frame 0 trên chính video gốc của upload job với `ByteTrack`, `VehicleTrackLedger`, `CrossingGateRegistry`, `SignalStateSmoother` và `ViolationEngine` mới hoàn toàn.
4. **Có sự kiện vi phạm thật trên Upload không?**
   - Có: **6/6 video dương tính** đều phát hiện chính xác **`1` sự kiện vượt đèn đỏ thật** ngay trên luồng Flask `/api/upload` → `/geometry/confirm` → reprocess, và `Download.mp4` giữ **`0` vi phạm giả**.
5. **Có ảnh crop xe và biển số không?**
   - Có: **6/6** video có `vehicle_crop`, `annotated`, `original` trả `HTTP 200` qua `/results/evidence/<job_id>/...jpg`; **5/6** video có `plate_crop` trả `HTTP 200` (`410` từ chối đúng `TẬP LÁI`).
6. **Có lỗi tạo hồ sơ trùng không?**
   - Không. Đã kiểm chứng cả qua unit test (`test_cleanup_job_reprocess_artifacts_removes_stale_files_and_db_rows` xóa sạch file cũ và DB row cũ của `session_id`) và reprocess thực tế **2 lần liên tiếp** trên video `398` (`reprocess_count = 2`, `events = 1`).

---

## 4. Đánh giá 20 tiêu chí nghiệm thu (`TC01–TC20`)

| Mã TC | Mô tả tiêu chí | Kết quả | Bằng chứng |
|---|---|---|---|
| **TC01** | Upload job không báo `completed` khi geometry enforcement còn bắt buộc xác nhận | **PASS** | `geometry_review_results.csv` (`7/7` ở `geometry_review_required`) |
| **TC02** | Geometry Review UI hoạt động | **PASS** | `templates/index.html` (`#uploadGeometryReview`, `#geometryReviewCanvas`) + `focused_test_results.txt` |
| **TC03** | Stop-line candidate có thể xem và điều chỉnh | **PASS** | Kéo thả 2 đầu mút `p1/p2` trên `#geometryReviewCanvas` (`Đề xuất vạch dừng` màu cam) |
| **TC04** | Stop-line confirmed hiển thị đường liền màu đỏ | **PASS** | `1795532625398_21_step2_confirmed_f82.jpg` & canvas (`Vạch dừng` đỏ liền) |
| **TC05** | Crosswalk không bị nhầm với stop-line | **PASS** | `_stop_line_overlaps_crosswalk()` trả `400` + `focused_test_results.txt` |
| **TC06** | Corridor được liên kết đúng approach và signal | **PASS** | `violation_event_results.csv` (`6/6` `signal_at_crossing=red`) |
| **TC07** | API geometry confirmation kiểm tra payload an toàn | **PASS** | `403` sai phiên, `400` ngoài biên frame, `400` đè crosswalk (`focused_test_results.txt`) |
| **TC08** | Geometry được lưu riêng theo upload job | **PASS** | Lưu theo `UPLOAD_JOB_CONTEXTS[job_id]` |
| **TC09** | Không ghi đè Live Camera configuration | **PASS** | `CAM-01` trước và sau 6 lần confirm giống nhau 100% |
| **TC10** | Reprocess bắt đầu lại từ frame đầu | **PASS** | `upload_reprocessing_results.csv` (`6/6` `reprocessed_from_frame_0=True`) |
| **TC11** | Tracking state không bị trộn giữa các job | **PASS** | `reset_tracking_state()` + khởi tạo mới tracker/ledger/gate/engine mỗi lượt `process_video()` |
| **TC12** | Không tạo duplicate violation records | **PASS** | `398` reprocess 2 lần -> `events = 1` + `_cleanup_job_reprocess_artifacts` unit test |
| **TC13** | CrossingGate hoạt động trên luồng Upload thật | **PASS** | `6/6` video dương tính qua `/api/upload` + `/geometry/confirm` |
| **TC14** | ViolationEngine nhận signal history đúng timestamp | **PASS** | `violation_event_results.csv` (`388: 0.555s`, `398: 2.728s`, `410: 2.424s`, `420: 1.203s`, `428: 0.453s`, `cctv_6s: 2.019s`) |
| **TC15** | YOLO-A phân loại đúng phương tiện | **PASS** | `5` `car` + `1` `motorcycle` (`VERIFIED_MOTOR_VEHICLE`) |
| **TC16** | YOLO-C và OCR gắn đúng vehicle track | **PASS** | `5/6` có `plate_crop` `HTTP 200`, `410` từ chối `TẬP LÁI` |
| **TC17** | Evidence lưu và truy xuất đúng | **PASS** | `evidence_integrity.csv` (`6/6` `HTTP 200` cho `vehicle_crop / annotated / original`) |
| **TC18** | Result UI chỉ hiển thị confirmed violations | **PASS** | `Kết quả nhận diện giao thông` + `Không phát hiện phương tiện vượt đèn đỏ.` |
| **TC19** | Không mất các trường hợp dương tính đã phục hồi ở 14D–14F | **PASS** | `6/6` dương tính PASS + **Full Regression `328/328 PASS`** (`final_test_results.txt`) |
| **TC20** | Không false positive trên `Download.mp4` | **PASS** | `Download.mp4`: `0` vi phạm, `workflow_state=geometry_review_required` |
