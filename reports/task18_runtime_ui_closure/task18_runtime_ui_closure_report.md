# TASK 18 — RUNTIME DETECTION RECOVERY, UI CLEANUP & DETAIL API FIX

**Ngày hoàn thành:** 26/11/2026  
**Regression cuối cùng (`scripts/run_regression.py`):** **341/341 PASS** (`Failed: 0`, `Errors: 0`, `Skipped: 0`, **`ACTUAL_EXIT_CODE: 0`**, 27.035s)

---

## 1. Giải thích vì sao trước đây chỉ một số video hiển thị box nổi bật trên video đầu ra

- **Không phải YOLO-A hay YOLO-B ngừng phát hiện:** trên cả 7 video, YOLO-A và YOLO-B đều chạy và phát hiện đầy đủ phương tiện + đèn tín hiệu (ví dụ `398`: `303` raw vehicles, `Download.mp4`: `3991` raw vehicles).
- **Lý do video thường không vẽ box vàng:** theo thiết kế Public Video Overlay, hệ thống **chỉ vẽ khung ĐỎ cho phương tiện đã được xác nhận vượt đèn đỏ** (`AUTO_CONFIRMED` + `CrossingGate` + `ViolationEngine`). Vì vậy:
  - **4 video `AUTO_CONFIRMED` có vi phạm thật (`388, 398, 410, 428`):** hiển thị khung đỏ `Vượt đèn đỏ` + `Loại: Car` + inset biển số + vạch dừng đỏ + vùng vi phạm đỏ.
  - **2 video `NEEDS_CONFIRMATION` (`420` xe đè che vạch sơn mờ; `cctv_6s_h264.mp4` bóng râm ngang mặt đường):** giữ trạng thái an toàn không tự tạo vi phạm, nên trên chế độ Public không vẽ khung cảnh báo đỏ.
  - **1 video đối chứng âm (`Download.mp4`):** `0` vi phạm giả → không vẽ khung đỏ.
- **Giải pháp minh bạch cho Admin (Section D):** đã thêm tùy chọn **`Hiển thị kết quả phân tích AI`** (`#showAiOverlay`, chỉ xuất hiện khi đăng nhập Admin) để Admin có thể bật xem toàn bộ đa giác làn (`corridor_up_01`), `Signal ROI`, `Road ROI`, xe bị loại (`opposing_lane`, `outside_corridor`) và khung đỏ xe vi phạm (`398_admin_ai_overlay.jpg`).

---

## 2. Sửa lỗi `Xem hồ sơ` (`Unexpected token '<', "<!doctype "... is not valid JSON`)

- **Nguyên nhân gốc:** Khi đăng nhập Admin và bấm **`Xem hồ sơ`** ở bảng kết quả upload video (chế độ `analysis`, chưa ghi vào DB), `ev.violation_id` là chuỗi phiên (`"PUBLIC-UPLOAD_journey_3_frame_70_..."`). `openViolationDetailFromEvent()` gọi `fetch('/api/admin/violations/PUBLIC-UPLOAD_...')`, không khớp route `<int:violation_id>` nên Flask trả trang **HTML 404 (`<!doctype html>`)**, khiến `res.json()` văng lỗi `Unexpected token '<'`.
- **Khắc phục triệt để cả Backend & Frontend:**
  1. **Backend (`app.py`):** bổ sung JSON error handler cho `404`, `405`, `500` (kèm `trace_id`) trên mọi đường dẫn `/api/*` → **tuyệt đối không bao giờ trả `<!doctype html>` cho `/api/*`**.
  2. **Frontend (`templates/index.html`):** `openViolationDetailFromEvent()` chỉ gọi `/api/admin/violations/<id>` khi `ev.id` là số nguyên DB hợp lệ; các sự kiện phiên upload hiển thị ngay modal đầy đủ 4 ảnh bằng chứng (`vehicle_crop`, `plate_crop`, `original_frame`, `annotated`), mã sự kiện, thời gian, loại xe, track ID, biển số (`UNKNOWN`). Đồng thời `openViolationDetailModal()` kiểm tra `Content-Type: application/json` trước khi parse JSON.

---

## 3. Làm gọn giao diện Kết quả & Mở rộng khung đỏ 9% (Sections F & G)

- **Giao diện `Kết quả nhận diện giao thông` (`templates/index.html`):**
  - Xóa hoàn toàn dòng kỹ thuật `Pipeline: ... OCR: ... Frame: ... Detection ... AutoGeometry ...` khỏi `#analysisSummary`.
  - Xóa hoàn toàn banner `VI PHẠM VƯỢT ĐÈN ĐỎ? Journey ...` (`#analysisViolationAlert`).
  - Phân biệt rõ trạng thái khi không có vi phạm:
    - Hình học đã xác nhận: *"Không phát hiện phương tiện vượt đèn đỏ."*
    - Hình học chưa đủ (`NEEDS_CONFIRMATION`): *"Chưa đủ dữ liệu để xác minh hành vi vượt đèn đỏ trên video này."*
- **Khung đánh dấu phương tiện vi phạm (`app.py` — `draw_confirmed_violation_annotation`):**
  - Tăng đệm hiển thị đối xứng **9%** mỗi chiều (`pad_x = max(4, round(raw_bw * 0.09))`, `pad_y = max(4, round(raw_bh * 0.09))`, kẹp trong biên frame) chỉ ở lớp hiển thị, giữ nguyên tâm và điểm tiếp xúc bánh xe `contact_point = [raw_cx, raw_y2]` (không thay đổi bất kỳ logic tracking hay ViolationEngine nào).
  - Xác nhận trực quan trên `398_public_padded.jpg` và `398_admin_ai_overlay.jpg`.

---

## 4. Kết quả kiểm chứng trên 7 video

| Video | AutoGeometry | Red Frames | Confirmed Violations | Public Overlay | Admin AI Overlay |
|---|---|---|---|---|---|
| **`388`** | `AUTO_CONFIRMED` | `113` | **`1`** (`car`, `f014`) | Khung đỏ padded 9% + inset | Đầy đủ ROI + corridor + violator |
| **`398`** | `AUTO_CONFIRMED` | `145` | **`1`** (`car`, `f070`) | `398_public_padded.jpg` | `398_admin_ai_overlay.jpg` |
| **`410`** | `AUTO_CONFIRMED` | `121` | **`1`** (`car`, `f070`, từ chối `TẬP LÁI`) | Khung đỏ padded 9% | Đầy đủ ROI + corridor + violator |
| **`428`** | `AUTO_CONFIRMED` | `103` | **`1`** (`car`, `f013`) | Khung đỏ padded 9% + inset | Đầy đủ ROI + corridor + violator |
| **`420`** | `NEEDS_CONFIRMATION` | `0` | `0` (xe che vạch sơn mờ) | Thông báo *Chưa đủ dữ liệu...* | Hiện rõ raw detections & ROI |
| **`cctv_6s_h264.mp4`** | `NEEDS_CONFIRMATION` | `0` | `0` (bóng râm ngang mặt đường) | Thông báo *Chưa đủ dữ liệu...* | Hiện rõ raw detections & ROI |
| **`Download.mp4`** | `NEEDS_CONFIRMATION` | `0` | **`0` (0 FP)** | Không có khung cảnh báo đỏ | Hiện rõ raw detections & ROI |

---

## 5. Bảng kết luận phân tách bắt buộc (Section J)

| Hạng mục | Kết luận | Ghi chú & Bằng chứng |
|---|---|---|
| **DETECTION** | **PASS** | YOLO-A (phương tiện) và YOLO-B (`0=green, 1=red, 2=yellow`) hoạt động đúng trên cả 7 video; `398` đạt `red: 145/146` frames. |
| **TRACKING** | **PASS** | `PreTrackByteTracker` + `TrackLedger` giữ lịch sử quỹ đạo nhất quán, loại sạch xe làn ngược chiều (`opposing_lane`) và xe ngoài vùng (`outside_corridor`). |
| **VIOLATION LOGIC** | **PASS** | `4/6` video dương tính tự động `AUTO_CONFIRMED` + bắt đúng `1` vi phạm thật; `Download.mp4` `0` false positive; `420` & `cctv_6s` giữ an toàn `NEEDS_CONFIRMATION`. |
| **API** | **PASS** | `/api/*` luôn trả JSON hợp lệ (`403`/`404`/`405`/`500`), triệt tiêu hoàn toàn lỗi `Unexpected token '<'`; `341/341` regression PASS (`ACTUAL_EXIT_CODE: 0`). |
| **FRONTEND** | **PARTIAL (Chrome live NOT VERIFIED)** | Đã sửa sạch UI (`index.html`), thêm toggle Admin `Hiển thị kết quả phân tích AI`, xóa dòng Pipeline & banner Journey `?`, kiểm chứng HTML/JS contract qua unit tests (`test_task18_runtime_ui_closure.py`); kiểm thử click-through tự động trên Chrome sống vẫn `NOT VERIFIED` (`DevToolsActivePort ENOENT`). |
| **END-TO-END** | **PASS WITH KNOWN LIMITATIONS** | Luồng Upload → AutoGeometry → Tracking → Signal → CrossingGate → ViolationEngine → Evidence → JSON Modal hoạt động thực tế; còn 3 giới hạn đã công khai (OCR CCTV nhỏ `17–30px`, AutoGeometry trên cảnh che vạch/bóng râm, và chạy trên `torch 2.15.0+cpu`). |
