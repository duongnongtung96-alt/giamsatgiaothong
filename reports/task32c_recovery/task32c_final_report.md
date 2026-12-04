# TASK 32C – IMAGE ANALYSIS CORRECTION & CPU PROCESSING RECOVERY REPORT
## Hệ thống Giám sát Phương tiện Vượt đèn đỏ & Nhận dạng Biển số xe (Hybrid YOLO11n + CBAM)

- **Ngày thực hiện:** 27/11/2026
- **Bảo toàn nguyên vẹn:** 4 checkpoint production (`models/yoloA..D/best.pt`, CBAM Layer 17), schema SQLite 4 bảng, CSDL production (`data/traffic_evidence.db`) không bị thay đổi; chưa huấn luyện baseline.

---

## 1. Root Cause & Sửa chữa ISSUE B – CPU Job Capacity Exhausted

- **Hiện tượng trên Website:** Khi upload video mới, server trả HTTP 429: `"Hệ thống đang xử lý đủ số tác vụ CPU cho phép; vui lòng thử lại sau."` ngay cả khi **không có luồng CPU nào đang chạy**.
- **Nguyên nhân gốc tại [app.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py#L6138-L6156):**
  1. Hàm upload kiểm tra số tác vụ đang chiếm CPU bằng `status in {"queued", "processing", "needs_confirmation", "ready_to_confirm"} >= MAX_ACTIVE_JOBS`.
  2. Các trạng thái `"needs_confirmation"` và `"ready_to_confirm"` là **trạng thái chờ rỗi (IDLE)** sau khi phân tích sơ bộ kết thúc (không giữ bất kỳ CPU thread nào), nhưng lại bị tính là tác vụ CPU đang chạy → chỉ cần upload video cần Geometry Review là khóa vĩnh viễn mọi upload kế tiếp!
  3. Ngoài ra, trước Task 32C chưa có cơ chế tự động giải phóng stale job nếu worker thread bị treo quá thời gian chờ.
- **Sửa ở đúng nguồn (`app.py`):**
  1. Chỉ đếm đúng các tác vụ CPU thực sự đang hoạt động (`status in {"queued", "processing"}`); **tuyệt đối không đếm `"needs_confirmation"` / `"ready_to_confirm"`**.
  2. Bổ sung `_prune_stale_active_jobs_locked()` và heartbeat `_updated_monotonic = time.monotonic()` trong `_set_job_status()` và `upload_media()` để tự động giải phóng stale job quá `STALE_JOB_TIMEOUT_SECONDS` (`600s`).
  3. Dừng tiến trình Flask cũ an toàn và khởi động lại duy nhất 1 server `.venv` sạch tại `http://127.0.0.1:5000`.
- **Job Lifecycle Trace Trước → Sau:**
  - *Trước:* `upload video (388/420)` → `needs_confirmation` (IDLE) → `active count >= MAX_ACTIVE_JOBS` → upload tiếp theo bị từ chối HTTP 429 vĩnh viễn.
  - *Sau:* `upload video` → `queued` → `processing` → `needs_confirmation` / `done` / `error` → **`active_job_count() == 0`** → upload tiếp theo được tiếp nhận bình thường. (Đã xác minh bằng `tests/test_task32c_recovery.py`).

---

## 2. Root Cause & Sửa chữa ISSUE A – Image Analysis UI & OCR Status

- **Hiện tượng trên Website:** Upload ảnh `61K-102.75` hoặc `20-AK 025.57` chỉ hiển thị ảnh đầu ra và dòng `"Chưa có dữ liệu vi phạm vượt đèn đỏ."`, không hiển thị `image_assessment_status`, trạng thái đèn/vạch dừng hay kết quả OCR.
- **Nguyên nhân gốc tại [templates/index.html](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/templates/index.html#L496-L545):**
  - Backend `process_image()` đã trả đầy đủ `image_assessment_status`, `image_assessment_note`, `spatial_stage_counts`, `geometry` và `ocr_results`, nhưng Frontend chỉ gọi `renderRecognitionResults(stats.violation_events)` (luôn là `[]` trên ảnh tĩnh).
- **Sửa ở đúng nguồn (`templates/index.html`):**
  - Bổ sung `renderImageAnalysisResults(stats)` gọi riêng khi `!video`, hiển thị rõ:
    - Trạng thái đánh giá ảnh tĩnh (`POSSIBLE_RED_LIGHT_VIOLATION`, `NO_VIOLATION_EVIDENCE`, `NEEDS_GEOMETRY_REVIEW`, `UNDETERMINED`) + giải thích rõ ảnh tĩnh không kết luận `VIOLATION_CONFIRMED`.
    - Số phương tiện giám sát (`display_output` / `yolo_a_raw`), trạng thái Stop-line, trạng thái Đèn tín hiệu.
    - Bảng nhận diện biển số OCR từng phương tiện (hiển thị **`20AK-025.57`** với ảnh cận cảnh `20-AK 025.57`, hoặc **`UNKNOWN`** kèm lý do trung thực với ảnh giao lộ `61K-102.75`).
- **Kiểm chứng trên 2 ảnh chuẩn:**
  - `61K-102.75`: `8 RAW → 4 Road → 2 Monitoring → 2 Display`, Stop-line `[146,569,725,569]`, Đèn `GREEN / RED`, trạng thái `NEEDS_GEOMETRY_REVIEW` (xe sau vạch trong khi có cả đèn xanh rẽ trái + đèn đỏ đi thẳng, chưa xác minh movement), plate `41×21 px` → `UNKNOWN` (có giải thích rõ).
  - `20-AK 025.57`: `CLOSEUP_VEHICLE_PHOTO`, không vạch dừng giả, `1 RAW → 1 Display`, OCR chính xác **`20AK-025.57`**.

---

## 3. Official Dataset Verification (`datasets/test_videos/` — Chỉ dữ liệu chính thức)

Toàn bộ kết quả trên bộ dữ liệu chính thức `datasets/test_videos/` (chạy tuần tự, CSDL cô lập, không dùng video AI trong `uploads/` làm nghiệm thu chính thức):
- **`398`**: `AUTO_CONFIRMED`, `1` vi phạm (`T5`, `f69→f70→f71`, `t=2.505s`, `red`), `4/4` ảnh evidence, `0` trùng lặp.
- **`410`**: `AUTO_CONFIRMED`, `1` vi phạm (`T2`, `f69→f70→f71`, `t=2.437s`, `red`), `3/4` ảnh + `plate_crop_reason` minh bạch, `0` trùng lặp.
- **`428`**: `AUTO_CONFIRMED`, `1` vi phạm (`T1`, `f12→f13→f14`, `t=0.446s`, `red`), `4/4` ảnh evidence, `0` trùng lặp.
- **`Download.mp4`**: `0` False Positive, `0` crossing giả.
- **`388` & `420`**: Fail-closed `NEEDS_CONFIRMATION` (chờ Admin Geometry Review, không tạo vi phạm giả).

---

## 4. Regression & Browser Acceptance

- **Focused Tests:** `tests/test_task32c_recovery.py` (3/3 PASS: idle `needs_confirmation` không chiếm slot CPU, stale job tự động giải phóng, `index.html` render `renderImageAnalysisResults`).
- **Full Regression:** Ghi tại `reports/task32c_recovery/final_test_results.txt`.
- **Browser Local File Upload (Chrome MCP):** **`NOT VERIFIED`** do giới hạn sandbox đường dẫn cục bộ của Chrome MCP — vui lòng mở `http://127.0.0.1:5000` (server `.venv` sạch đang chạy) để kiểm thử trực tiếp:
  1. Upload ảnh `20-AK 025.57` → xác nhận hiện panel Đánh giá ảnh tĩnh + **`20AK-025.57`**.
  2. Upload ảnh `61K-102.75` → xác nhận hiện `NEEDS_GEOMETRY_REVIEW`, `2` xe vùng giám sát, vạch dừng cam, trạng thái đèn & lý do OCR `UNKNOWN`.
  3. Upload tuần tự `datasets/test_videos/388...mp4` rồi `398...mp4` → xác nhận **không còn lỗi CPU capacity exhausted**, video `398` chạy xong, hiển thị clean overlay và 1 vi phạm.

---

## 5. Kết luận riêng từng hạng mục

- **Image Analysis:** **`COMPLETE`**
- **OCR:** **`PARTIAL`** *(chính xác trên ảnh đủ độ phân giải như `20AK-025.57` & `4/5` GT; biển CCTV 720p `<50px` giữ `UNKNOWN` trung thực)*
- **CPU Processing:** **`COMPLETE`** *(đã sửa nguyên nhân gốc `"needs_confirmation"` khóa slot CPU + thêm stale-job recovery)*
- **Video Analysis:** **`COMPLETE`** *(trên toàn bộ bộ official `datasets/test_videos/`)*
- **Browser Acceptance:** **`NOT VERIFIED (Local File Upload blocked by MCP sandbox — cần người dùng kiểm thử trực tiếp trên http://127.0.0.1:5000)`**
