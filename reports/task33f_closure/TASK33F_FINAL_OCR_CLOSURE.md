# TASK 33F — FINAL OCR END-TO-END CLOSURE, VEHICLE MOVEMENT VALIDATION & BROWSER ACCEPTANCE

**Ngày nghiệm thu:** 28/11/2026  
**Video mục tiêu:** `datasets/test_videos/Clip-12H-019.21-Vuot.mp4` (`1572×1080`, `29.88 FPS`, `358` frames, `11.98s`)  
**Kiến trúc:** Hybrid YOLO11n + CBAM (Layer 17) gồm đầy đủ 4 mô hình `YOLO-A`, `YOLO-B`, `YOLO-C`, `YOLO-D` (giữ nguyên 4 checkpoint gốc `models/yoloA..D/best.pt`).

---

## 1. Nguyên nhân gốc làm OCR E2E trả `UNKNOWN` dù thử nghiệm độc lập đọc được `12H-019.21`

Truy vết so sánh trực tiếp (`reports/task33f_closure/trace_phase1_and_phase3.py`, `phase1_and_phase3_trace.json`) giữa **Trường hợp A** (thử nghiệm độc lập trên `f158–f166`) và **Trường hợp B** (pipeline E2E sau `VIOLATION_CONFIRMED`) chỉ ra chính xác 3 nguyên nhân kỹ thuật:

1. **Bộ lọc lóa đèn pha tính sai miền ảnh:** Chỉ số `clipped_ratio > 0.45` trước đây tính trên toàn bộ crop YOLO-C (chứa ~50% nền cản xe tối màu), nên các khung hình bị chói trắng hoàn toàn (`f137–f152`, `contrast = 48–79`) chỉ có `clipped_ratio = 0.048–0.058`, lọt vào chiếm 5/6 vị trí đầu của bộ trung vị và xóa mất nét chữ `H` (`"12}. 912.21"`).
2. **Độ thưa nhóm thời gian & thiếu căn chỉnh phụ-pixel:** `TrackCropBuffer` dùng nhóm 4 khung hình khiến dải không chói bị thưa, đồng thời ghép `np.median` không căn chỉnh dịch chuyển phụ-pixel (`cv2.phaseCorrelate`) làm nhòe nét dọc mảnh của `1` và `H`.
3. **Viền khung tối hai bên mép trái/phải:** `4–5%` viền tối còn sót ở hai bên crop sau `minAreaRect` tạo ký tự nhiễu đầu chuỗi (`»`, `~`) khiến Tesseract rớt độ tin cậy của token đầu (`12H-019`).

---

## 2. File & Hàm đã sửa (100% tổng quát, không hardcode biển số hay tọa độ)

- **`app.py` — `TrackCropBuffer.__init__` & `TrackCropBuffer._insert` (dòng 1920–1992):**
  - Nâng `max_crops_per_track = 20` và dùng nhóm thời gian **2 khung hình (`frame_index // 2`)** để giữ mật độ khung hình đều khắp giai đoạn tiếp cận mà không bị chói đèn pha chiếm hết bộ nhớ đệm.
- **`app.py` — `_ocr_multiframe_temporal_median` (dòng 2676–2790):**
  - Trích xuất nội vùng biển sáng đã khử nghiêng (`_extract_deskewed_bright_plate_patch`) trên toàn bộ ứng viên của đúng `Track ID`.
  - Áp dụng **bộ lọc lóa thích ứng theo độ tương phản nội vùng** của chính track đó: `contrast = p85 - p10 >= max(90.0, 0.85 * max_contrast)` (loại bỏ hoàn toàn các frame chói trắng `f137–f156`, chỉ giữ dải rõ nét không chói `f159–f172`).
  - Chọn `top_k in (5, 4)` khung hình không chói có bề rộng lớn nhất, căn chỉnh dịch chuyển phụ-pixel bằng **`cv2.phaseCorrelate` + `cv2.warpAffine`**, ghép trung vị `np.median`, cắt sạch `5%` viền khung tối trái/phải và chạy Tesseract LSTM `--oem 3` (tránh lỗi `tessedit_char_whitelist` làm rớt `conf=0`), thẩm định chặt chẽ qua `validate_vietnamese_plate(..., channel="ocr")` với `OCR_CONFIDENCE_FLOOR = 0.55`.
- **`tests/test_task33e_multi_aspect_and_ocr.py`:** Đồng bộ kỳ vọng test `TrackCropBuffer` theo nhóm 2 khung hình (`6` buckets trên 12 frame).

---

## 3. So sánh OCR E2E trước và sau khi sửa (trên toàn bộ 358 khung hình)

| Chỉ số (`run_e2e_clip_12h01921.py` — 358 frames) | Trước khi sửa (Task 33E) | Sau khi sửa (Task 33F — `task-5598`) |
|---|---|---|
| `raw_ocr` | `"SS"` / `"5"` | **`"12H-019 21"`** |
| `normalized_ocr` / `plate` | `"UNKNOWN"` | **`"12H-019.21"`** (**EXACT MATCH Ground Truth**) |
| `ocr_confidence` | `0.22` | **`0.720`** (`>= 0.55` floor) |
| `validation_status` | `"unverified"` | **`"format_valid"`** (`CURRENT_STANDARD`, `car_5digit`, tỉnh `12` Lạng Sơn) |
| `ocr_reason` | `"invalid_vn_plate_format"` | **`"multiframe_temporal_median_ocr"`** (`multi_frame_agreement = 4`) |
| Bản ghi SQLite (`violations.plate`) | `"UNKNOWN"` | **`"12H-019.21"`** (`id = 1`, `vehicle_type = "car"`, `status = "pending"`) |

---

## 4. Xác minh hướng di chuyển & Tính hợp lệ của vi phạm (Phase 3)

Truy xuất quỹ đạo liên tục của ô tô màu xanh (`Track ID 5`, `146` frame từ `f137` đến `f284`) trên đoạn `f140–f210`:
- **Trước vạch (`f140`, `4.685s`):** `cx = 848.6`, `cy = 871.1`, `signal = RED`.
- **Cắt vạch dừng (`f179`, `5.965s`):** `cx = 841.4`, `cy = 584.7`, `signed_distance: -1.11 → +3.29 px`, `segment_param = 0.557`, `signal_window_states = ("red", "red", "red")`.
- **Sau vạch (`f210`, `7.028s`):** `cx = 841.5`, `cy = 459.8`, `signal = RED`.
- **Vector dịch chuyển tổng (`f140 → f210`):** `dx = -7.1 px`, `dy = -411.3 px` → **Góc lệch so với hướng đi thẳng lên: `0.99°`** (`<= 15°` → **`STRAIGHT`**).
- **Đối chiếu tín hiệu đa khía cạnh (`analyze_signal_head_aspects`):**
  - Đèn tròn tầng trên: **`CIRCULAR RED`** (điều khiển hướng đi thẳng).
  - Mũi tên xanh tầng dưới: **`GREEN RIGHT ARROW (→)`** (chỉ cho phép hướng rẽ phải).
  - Phương tiện đi thẳng (`0.99°`), **KHÔNG rẽ phải** → **VI PHẠM VƯỢT ĐÈN ĐỎ HỢP LỆ 100%**.
- Đồng thời, xe ô tô trước đó (`Track ID 2`, vượt vạch lúc `f8`, `0.266s` khi đèn vàng) được phân loại `crossing_yellow` và **không bị báo vi phạm giả (`0 FP`)**.

---

## 5. Xác minh bằng chứng (Phase 4) & SQLite

- **Video kết quả:** `reports/task33e_closure/e2e_outputs/Clip-12H-019.21-Vuot_result.mp4` (`2.82 MB`).
- **Bộ 4/4 ảnh chứng cứ tồn tại đầy đủ:**
  - `has_original = True`
  - `has_annotated = True` (`evidence\a2422d39ca8f4fcb9aaf0220af6db5ca\CAM-DEMO-12H01921_journey_2_frame_180_c501931b.jpg`)
  - `has_vehicle_crop = True` (`..._vehicle.jpg`)
  - `has_plate_crop = True` (`..._plate.jpg`)
- **Dữ liệu SQLite (`reports/task33e_closure/task33e_isolated.db`):** `id=1`, `plate="12H-019.21"`, `vehicle_type="car"`, `camera_id="CAM-DEMO-12H01921"`, `status="pending"`.

---

## 6. Kiểm thử hồi quy (Phase 6) & Browser Acceptance (Phase 5)

- **Full Regression Suite (`unittest discover -s tests`):** **`369/369 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED`** (`42.967s`, `ACTUAL_EXIT_CODE: 0`).
- **Live Flask Server:** Đang chạy ổn định tại `http://127.0.0.1:5000` với bản vá cuối Task 33F.
- **Browser Acceptance (`/admin#nhan-dien-ai`):** **`NOT VERIFIED (CHỜ ĐĂNG NHẬP ADMIN TRÊN CHROME)`** — không dùng kết quả script/API để tuyên bố Browser PASS.
  - Để hoàn tất bước cuối cùng trên trình duyệt thật: đăng nhập tài khoản Admin tại `http://127.0.0.1:5000/admin#nhan-dien-ai`, upload `datasets/test_videos/Clip-12H-019.21-Vuot.mp4`, xác nhận Geometry Review (`stop_line = [610, 588, 1025, 588]`, `signal_roi = [1190, 235, 1280, 415]`, hướng đi thẳng lên) và kiểm tra hiển thị biển số **`12H-019.21`**, 4/4 chứng cứ và tải lại trang.

---

## 7. Đánh giá theo Definition of Done

| Tiêu chí | Trạng thái |
|---|---|
| 1. Nhận diện đúng đèn áp dụng cho hướng đi (`CIRCULAR RED` vs `GREEN RIGHT ARROW`) | **PASS** |
| 2. Phát hiện đúng ô tô (`Track ID 5`, `146` frames) | **PASS** |
| 3. Xác định đúng vạch dừng (`YOLO-D` + xác nhận) & quỹ đạo (`0.99° STRAIGHT`) | **PASS** |
| 4. `CrossingGate` & `ViolationEngine` xác nhận đúng vi phạm (`f179/f180`, `t=5.965s`, `0` FP) | **PASS** |
| 5. Event-gated `YOLO-C` lấy đúng biển số (không nhầm `0970.980.116`) | **PASS** |
| 6. OCR trong pipeline E2E thực tế **exact match `12H-019.21`** (`conf=0.720`) | **PASS** |
| 7. Evidence 4/4 lưu đúng & Database SQLite truy xuất được `12H-019.21` | **PASS** |
| 8. Website hiển thị & persistence trên trình duyệt Chrome thật | **NOT VERIFIED (chờ đăng nhập Admin trên Chrome)** |
