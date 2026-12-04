# TASK 16 — PERFORMANCE OPTIMIZATION, MODEL VALIDATION & BROWSER ACCEPTANCE

**Ngày hoàn thành:** 26/11/2026  
**Phần cứng đo kiểm thực tế:** Intel CPU (`Intel64 Family 6 Model 165 Stepping 2`), `CUDA: False` (`CPU-only`), độ phân giải `1280×720` (`398`, `146` frames). *(Không tuyên bố realtime trên phần cứng CPU-only.)*

---

## 1. Bottleneck xác định được từ Profiling & 3 tối ưu đã áp dụng

Từ kết quả đo trước tối ưu (`before_profile_and_audit.json`, tổng `79.185s`):
1. **AutoGeometry (`27.527s` — 34.8% tổng thời gian):** `_detect_signals_multiscale_and_horizontal()` chạy thêm 2 lượt YOLO-B `960×960` trên cả 24 frame ngay cả khi Pass 1 đã phát hiện đèn mạnh (`conf >= 0.50`). → **Tối ưu (`source/media_analysis.py:2313`):** chỉ chạy 2 lượt `960px` / xoay `90°` khi Pass 1 chưa thấy đèn mạnh (vẫn giữ nguyên recall cho đèn ngang như `Download.mp4`).
2. **Tesseract OCR (`13.765s` — `80` lần gọi `tesseract.exe` cho 1 biển số):** `psm_order = (6, 7, 11)` tốn thêm 33% tiến trình con cho `PSM 11` (sparse text). → **Tối ưu (`app.py:2128`):** giữ 2 chế độ tối ưu `(6, 7)` / `(7, 6)`, giảm từ `80` xuống **`56` lần gọi (-30%)**.
3. **YOLO-B trên Confirmed Signal ROI (`9.504s` cho 146 frames):** chạy `imgsz=640` trên crop đèn đã cô lập ở `~256px`. → **Tối ưu (`app.py:1056`):** dùng `roi_imgsz = min(imgsz_b, 320)`, giảm thời gian YOLO-B từ `9.504s` xuống **`6.331s` (-33.4%)**.

- **Lưu ý không sửa thêm:** Không bỏ frame (bảo toàn 100% thời điểm crossing), không load lại model nhiều lần (`@lru_cache` giữ 1 instance duy nhất), YOLO-C chỉ chạy **đúng 1 lần sự kiện** (`plate_event_calls = 1.0`, `0.69–0.90s`) chứ không chạy tràn lan trên mọi frame.

---

## 2. Bảng đối chiếu FPS / Latency & Độ chính xác Trước vs Sau trên `398` (1280×720, 146 frames, CPU-only)

| Chỉ số | Trước tối ưu (`before_profile_and_audit.json`) | Sau tối ưu (`after_profile.json`) | Thay đổi |
|---|---|---|---|
| **AutoGeometry (`24` frames)** | `27.527s` | **`24.435s`** | **-11.2%** (`-3.09s`) |
| **Signal Detection (YOLO-B, 146f)** | `9.504s` | **`6.331s`** | **-33.4%** (`-3.17s`) |
| **Tesseract OCR (calls / time)** | `80 calls` / `13.765s` | **`56 calls` / `11.850s`** | **-30.0% calls / -13.9% time** |
| **Decode / Plate / VideoWriter** | `0.560s` / `0.694s` / `1.331s` | `0.641s` / `0.899s` / `1.477s` | Ổn định |
| **Tổng thời gian (Wall)** | `79.185s` (`1.84 FPS`, `542.4 ms/f`) | **`77.079s` (`1.89 FPS`, `527.9 ms/f`)** | Nhanh hơn, **không tụt chính xác** |
| **Eligible Vehicles** | `92` | **`92`** | Khớp 100% |
| **Signal State (146f)** | `red: 142, unknown: 4` | **`red: 145, unknown: 1`** | **Cải thiện độ ổn định đèn RED (99.3%)** |
| **Confirmed Violation** | `1` (`ID 5`, `car`, `f070`, `red`, `UNKNOWN`) | **`1` (`ID 5`, `car`, `f070`, `red`, `UNKNOWN`)** | **Khớp tuyệt đối 100%** |

---

## 3. Đối chứng YOLO gốc vs YOLO cải tiến Attention & Kiểm tra YOLO-D (Section 3)

- **Kiểm tra kiến trúc thực tế trong `models/` (`before_profile_and_audit.json`):**
  - Cả 3 model cốt lõi (`models/yoloA/best.pt`, `models/yoloB/best.pt`, `models/yoloC/best.pt`, đều ~`2.59M` tham số) **đều đã tích hợp sẵn `CBAM` (`ChannelAttention` + `SpatialAttention`)**.
  - **Không có checkpoint baseline (YOLO gốc không CBAM) đã huấn luyện trên cùng tập dữ liệu được lưu trong `models/`.**
  - **Trạng thái đối chứng Baseline vs CBAM:** **`BLOCKED (thiếu checkpoint baseline không CBAM trên đĩa)`**.
  - **Cách bổ sung cho Chương 3 báo cáo H02:** Chỉ cần huấn luyện/nạp checkpoint YOLO11n gốc (không CBAM) trên cùng tập `data.yaml` (val/test split) của từng bài toán A/B/C và chạy `model.val(split='test', imgsz=640)` để lấy bảng đối chiếu cùng điều kiện (không dùng số liệu khác tập dữ liệu).
- **Vai trò của `models/yoloD/best.pt` (`SegmentationModel`, `2.85M` tham số):**
  - Là **thí nghiệm tùy chọn mở rộng** (`stop_line_detector`, có thể vắng mặt mà hệ thống vẫn chạy hoàn toàn bằng `YOLO-A/B/C` + `stop_line_background` + Hough). **Không đưa YOLO-D vào kiến trúc cốt lõi H02** nếu không mô tả rõ đây là nhánh thử nghiệm tùy chọn.

---

## 4. Kết quả OCR-only vs End-to-End (Section 4)

Từ bộ 9 ảnh độc lập ngoài `train/` (đã loại trùng MD5 tại `reports/task15_core_closure/readable_ocr_contact_sheet.jpg`):
- **OCR-only (chạy trực tiếp trên ảnh toàn cảnh chưa crop YOLO-C):** `0/9` valid (nền cảnh lớn làm nhiễu Tesseract → chứng minh vai trò bắt buộc của YOLO-C).
- **End-to-End (YOLO-C → Crop → Preprocessing → Tesseract → Validator):**
  - Trên **5 biển đọc được độc lập:** **`4/5` (`80.0%`) Plate-level Exact Match** (`20A-155.46`, `20AK-025.57`, `51A-175.56`, `59K2-894.26`), **`42/43` (`97.7%`) Character-level Accuracy**, **`0/5` (`0.0%`) False Acceptance** (`20B1-267.35` đọc raw `20-B1 267.39` bị từ chối an toàn về `UNKNOWN`).
  - Trên **4 ảnh không đọc được** + **6 video CCTV nhỏ (`17–30px`)**: **`0/10` (`0.0%`) False Acceptance**.

---

## 5. Kiểm thử Chrome thực tế & Checklist thủ công (Section 5)

- **Trạng thái tự động hóa Chrome:** **`NOT VERIFIED`** — `C:\Program Files\Google\Chrome\Application\chrome.exe` có cài đặt trên máy, nhưng không mở cổng `DevToolsActivePort` để agent tự động điều khiển. Không tuyên bố Chrome UI PASS.
- **Checklist 8 bước kiểm tra thủ công nhanh (~3 phút) trên Chrome (`.\.venv\Scripts\python.exe app.py` → mở `http://127.0.0.1:5000`):**
  1. **Trang chính & F12 Console/Network:** Không có lỗi đỏ Console / 404 / 500.
  2. **Tab `Nhận diện AI`:** Xác nhận KHÔNG có khung Geometry Review, KHÔNG có nút chỉnh stop-line/hướng; upload `bien_so_xe.jpg` → hiển thị ảnh kết quả.
  3. **Upload MP4 (`398`):** Bấm `Xử lý`, theo dõi thanh tiến độ → video kết quả phát được, CHỈ xe SUV trắng vi phạm có khung đỏ `Vượt đèn đỏ · Loại: Car` + inset biển số, không có khung vàng xe thường.
  4. **Tab `Tra cứu vi phạm`:** Thử tra cứu biển số → trả về trạng thái rõ ràng, không lỗi JS.
  5. **Tab `Camera công cộng` (chưa đăng nhập):** Chế độ chỉ đọc, KHÔNG có công cụ vẽ ROI / nút lưu cấu hình.
  6. **Đăng nhập Admin → Tab `Hồ sơ vi phạm`:** Xem dashboard (hồ sơ DEMO tách riêng khỏi Vi phạm thực tế), mở chi tiết 1 hồ sơ thực, bấm **`Xuất biên bản PDF`** → tải được file `.pdf` tiếng Việt có ảnh bằng chứng.
  7. **Tab `Camera giao thông` (Admin):** Xác nhận toàn bộ công cụ vẽ Road ROI / Lane ROI / Stop-line / Signal ROI / Vector hướng nằm tại đây (không có `Thời điểm frame đại diện` hay dropdown `Chiều vượt vạch`).
  8. **Refresh (F5) & chuyển tab:** Giao diện không trắng trang, không mất dữ liệu DB.

---

## 6. AutoGeometry còn lại (`420`, `cctv_6s_h264.mp4`)

- Giữ nguyên trạng thái an toàn **`NEEDS_CONFIRMATION`** (không ép `AUTO_CONFIRMED`, không hardcode): `420` có xe dừng đè che vạch sơn mờ; `cctv_6s_h264.mp4` có bóng râm cột đổ ngang mạnh trên mặt đường bê tông.

---

## 7. Regression cuối cùng & Kết luận

- **Lệnh thực thi:** `.\.venv\Scripts\python.exe scripts\run_regression.py --output reports\task16_perf_validation\final_test_results.txt`
- **Kết quả:** **`338/338 PASS`**, `Failed: 0`, `Errors: 0`, **`ACTUAL_EXIT_CODE: 0`** (`28.370s`).
- **Kết luận đóng băng:** **`READY WITH KNOWN LIMITATIONS`** — Hệ thống đã tối ưu các điểm nghẽn có bằng chứng mà không suy giảm độ chính xác, bảo toàn toàn bộ kết quả Public Auto Upload (`388, 398, 410, 428` dương tính, `Download.mp4` `0` FP) và sẵn sàng chuyển trọng tâm sang viết báo cáo tốt nghiệp H02 sau khi người dùng chạy checklist Chrome 3 phút ở Mục 5.
