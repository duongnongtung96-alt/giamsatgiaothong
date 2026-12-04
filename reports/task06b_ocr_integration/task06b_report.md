# BÁO CÁO NGHIỆM THU TÍCH HỢP OCR PRODUCTION – TASK 06B

- **Ngày kiểm chứng:** 2026-11-23
- **Chế độ thực thi:** **100% READ-ONLY** đối với mã nguồn production, checkpoint YOLO-A/B/C/D, DB production (`data/traffic_evidence.db`) và bộ test (`all_protected_unchanged = True`).
- **Kết luận cuối:** **`PARTIAL`** *(xem lý do chi tiết tại Mục 3 và Mục 7 — hạ tầng nối dây production, Tiny Crop Gate, 4-video E2E, evidence persistence và 181/181 regression đều ĐẠT, nhưng gọi trực tiếp qua `resolve_violation_plate_from_crops()` đã phát hiện lỗi nhạy cảm tương tác giữa padding mới ở `estimate_plate_from_crop()` với `_trim_dark_plate_border()` gây đọc nhầm `5→9` trên `S035`/`S034` và giảm confidence trên `S014`!)*.

---

## 1. Kiểm tra luồng gọi thực tế trong source code (Mục 3)

Rà soát toàn bộ `app.py` và `source/*.py` xác nhận **chỉ tồn tại duy nhất 1 hàm gọi Tesseract** trong toàn dự án (`ocr_plate_details()` tại `app.py:1881-2000`) và **0 nhánh OCR cũ/rò rỉ**:

| Câu hỏi kiểm toán (Mục 3) | Vị trí code chính xác | Kết quả xác minh thực tế |
|---|---|---|
| 1. Production pipeline gọi đúng hàm OCR vừa sửa? | `process_traffic_frame()` (`app.py:2683`) → `resolve_violation_plate_from_crops()` (`app.py:2003-2130`) → `estimate_plate_from_crop()` (`app.py:1342-1365`) → `ocr_plate_details()` (`app.py:2092`). Nhánh ảnh (`app.py:2826`) và `POST /api/plate-ocr-test` (`app.py:4273`) đều gọi trực tiếp `ocr_plate_details()`. | **ĐẠT** (xác nhận qua 16 lời gọi thực trong `ocr_production_call_trace.csv`). |
| 2. Whitelist mới có thực sự được truyền vào Tesseract? | `OCR_TESSERACT_WHITELIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-."` (`app.py:1586`) → truyền tại `app.py:1941`. | **ĐẠT** (`whitelist_verified = true` trên 100% lời gọi Tesseract thực tế trong call trace). |
| 3. Candidate selection mới dùng trong mọi nhánh OCR? | `ocr_plate_details()` gọi `_select_best_ocr_attempt()` (`app.py:1781-1878`, gọi tại `app.py:1980`) dùng chung cho mọi nhánh (vi phạm, phân tích ảnh, `/api/plate-ocr-test`, `ocr_plate_crop`). | **ĐẠT**. |
| 4. Tiny Crop Gate có hoạt động trong production call? | `app.py:1896-1908` (`OCR_MIN_PLATE_WIDTH=28`, `HEIGHT=12`, `AREA=480`). | **ĐẠT** — kích hoạt trực tiếp trong `process_video()` trên `cctv_6s_h264.mp4` (`10×9` → `plate_crop_too_small`, `0` Tesseract calls, `0.0 ms`) và trên `nga_tu_f10` (`18×19` → `0` calls). |
| 5. Có nhánh fallback nào còn dùng logic OCR cũ? | Rà soát toàn bộ `app.py` và `source/*.py` (`pytesseract`, `image_to_`, `ocr_plate`). | **KHÔNG CÓ** (`0` nhánh cũ). |
| 6. Có exception bị nuốt khiến `UNKNOWN` không rõ nguyên nhân? | `app.py:1989-2000` bắt `Exception` và trả tường minh `raw_ocr="OCR_UNAVAILABLE"`, `validation_status="error"`, `ocr_reason="ocr_exception"` (không trộn với `UNKNOWN` thường). *Ghi chú nhỏ:* chưa ghi log traceback chi tiết khi xảy ra ngoại lệ. | **ĐẠT** (có phân biệt rõ nguyên nhân, ghi nhận cần thêm `logger.warning` ở đợt sửa sau). |
| 7. OCR result có được truyền chính xác vào violation event & DB tạm? | `app.py:2683-2745` đóng gói `plate`, `plate_confidence`, `ocr_details`; `process_video()` (`app.py:3540-3625`) ghi vào `violations` + `raw_metadata`. | **ĐẠT** — đối chiếu khớp 100% giữa event payload và bản ghi DB tạm `id=1` trên `cctv_6s_h264.mp4`. |
| 8. Plate crop và raw OCR có khớp đúng `vehicle_journey_id`? | `TrackCropBuffer.get_best_crops(track_id=track_id, journey_id=journey_id)` (`app.py:1548`) → `resolve_violation_plate_from_crops()` chỉ lấy crop của đúng `track_id`/`journey_id` vi phạm. | **ĐẠT** — `cctv_6s_h264.mp4` lấy đúng crop `f=24` của `journey_id=1`, `track_id=5`, không trộn xe khác. |

---

## 2. Kết quả kiểm thử 4 video thật qua production `process_video()` (Mục 4)

Chạy trên DB tạm cô lập (`task06b_temp_evidence.db`) và thư mục output tạm (chi tiết tại `ocr_video_results.csv`):

| Video | Tổng frame | Unique tracks / Est. vehicles | YOLO-C calls | Plate crops | Tiny gate blocked | Tesseract calls | OCR raw output | Validator accepted | OCR UNKNOWN | Mean OCR (ms) | Violation events | Temp DB records |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `cctv_6s_h264.mp4` (`y=470`, `ADMIN_CONFIRMED`) | 96 | 3 / 1 | 4 | 1 | **1** | **0** | 0 | 0 | 1 (`plate_crop_too_small`) | **0.0** | **1** | **1** |
| `giao_thong_nga_tu.mp4` (`ADMIN_CONFIRMED`, negative) | 52 | 2 / 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 | 0 | 0 |
| `Download.mp4` (`NEEDS_CONFIRMATION`, 150f) | 150 | 46 / 39 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 | 0 | 0 |
| `test_traffic.mp4` (`NEEDS_CONFIRMATION`, 30f) | 30 | 13 / 11 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 | 0 | 0 |

> *Giải thích kiến trúc:* Trên 3 video không có vi phạm (`giao_thong_nga_tu`, `Download`, `test_traffic`), `yolo_c_calls = 0` đúng tuyệt đối theo hợp đồng **Violation-Only OCR** từ Phase 4B (không chạy YOLO-C/OCR trên xe không vi phạm).
>
> *Kiểm tra bổ sung nhánh `process_traffic_frame(analysis_mode=True, run_ocr=True)` (chỉ đọc, không ghi DB):*
> - Trên `giao_thong_nga_tu.mp4` frame 10 (`nga_tu_f10`): đọc chính xác **`59K2-894.26`** (`conf = 0.805`, `format_valid`, `early_exit = True`, `2` Tesseract calls, **`323.26 ms`**), đồng thời chặn tức thì plate nhỏ `18×19` bằng Tiny Crop Gate (`0` calls, `0.0 ms`)!
> - Trên `test_traffic.mp4` frame 12 (`test_traffic_f12`): đọc raw `'11-E1 ZBL5L'` (`conf = 0.12`), từ chối an toàn về `UNKNOWN` (`invalid_vn_plate_format`).

---

## 3. Kiểm tra 6 mẫu trọng điểm qua production function (Mục 5 — PHÁT HIỆN QUAN TRỌNG)

Đối chiếu song song hai con đường gọi thực tế:
- **Đường 1 (End-to-end production vi phạm):** `resolve_violation_plate_from_crops()` (gọi YOLO-C + `estimate_plate_from_crop` với padding mới `min(10, 4%/6%)` + `ocr_plate_details`).
- **Đường 2 (Direct `ocr_plate_details()` trên ảnh crop `8%/15%` của Task 05):** kiểm chứng lại kết quả Task 06.

| Sample | Nội dung ảnh gốc | Qua `resolve_violation_plate_from_crops()` (crop thực tế sau `estimate_plate_from_crop`) | Qua `ocr_plate_details()` trực tiếp trên crop Task 05 | Nhận định thẳng thắn |
|---|---|---|---|---|
| **`S035`** | **`20A-155.46`** | Crop `772×268` → **`20A-159.46`** (`conf=0.70`, `ok`, `7` calls, `early_exit=True`) | Crop `822×322` → **`20A-155.46`** (`conf=0.73`, `ok`, `6` calls) | **SAI LỆCH 1 KÝ TỰ (`5→9`)** qua `resolve_violation_plate_from_crops()`! |
| **`S037`** | **`51A-175.56`** | Crop `170×61` → **`51A-175.56`** (`conf=0.89`, `ok`, `14` calls, `early_exit=True`) | Crop `183×71` → **`51A-175.56`** (`conf=0.75`, `ok`, `9` calls) | **KHỚP 100%** trên cả hai đường gọi! |
| **`S014`** | **`59-X3 / 080.50`** | Crop `83×57` → raw `'59-X3 080.50'`, **`conf=0.29` → `UNKNOWN`** (`below_confidence_threshold`) | Crop `88×65` → **`59X3-080.50`** (`conf=0.805`, `ok`, `4` calls) | **TỤT CONFIDENCE (`0.805→0.29`)** qua `resolve_violation_plate_from_crops()` dù raw đúng! |
| **`S034`** | **`20-B1 / 267.35`** | Crop `313×248` → **`20B1-267.39`** (`conf=0.745`, `ok`, `15` calls, `early_exit=True`) | Crop `340×297` → **`20B1-267.35`** (`conf=0.65`, `ok`, `15` calls) | **SAI LỆCH 1 KÝ TỰ (`5→9`)** qua `resolve_violation_plate_from_crops()`! |
| **`S036`** | **`20-AK / 025.57`** | Crop `323×265` → raw `'20-4 25.5'`, **`UNKNOWN`** (`invalid_vn_plate_format`) | Crop `351×317` → raw `'20-4 25.5'`, **`UNKNOWN`** (`invalid_vn_plate_format`) | Nhất quán (đưa sang Task 07). |
| **`S001`** | Cháy sáng CCTV | Crop `10×9` → **`UNKNOWN`** (`plate_crop_too_small`, `0` calls, `0.0 ms`) | Crop `11×9` → **`UNKNOWN`** (`plate_crop_too_small`, `0` calls, `0.0 ms`) | **KHỚP 100%** — Tiny Crop Gate hoạt động chính xác trong production! |

### Phân tích nguyên nhân gốc rễ phát hiện ở Mục 3
Trong Task 06 Đợt A, `estimate_plate_from_crop()` (`app.py:1360-1361`) đã thu gọn padding từ `(8%, 15%)` xuống `min(10, 4%) / min(10, 6%)`, làm crop đầu ra hẹp hơn (`772×268`, `313×248`, `83×57`). Khi crop hẹp này đi qua `_trim_dark_plate_border()` (`max_y=18%`, `max_x=14%`) + `_resize_plate_single_stage()`, tỷ lệ khung ảnh & viền đen thay đổi đủ để Tesseract đánh nhầm số `5` thành `9` trên `S035` và `S034` với `conf >= 0.70` (kích hoạt sớm `early_exit`), đồng thời làm `S014` giảm confidence từ `0.805` xuống `0.29`.

> Theo đúng nguyên tắc **READ-ONLY của Task 06B**, không chỉnh sửa `app.py` trong task này; phát hiện này được đưa lên ưu tiên số 1 để khắc phục trước khi triển khai Task 07.

---

## 4. Kiểm tra Evidence Persistence trên DB tạm (Mục 6)

Bản ghi `id = 1` trong `task06b_temp_evidence.db` (`session_id = "task06b-cctv-y470"`):
- **Khớp danh tính phương tiện:** `track_id = 5`, `vehicle_journey_id = 1`, `best_crop_frame_index = 24`, `light_state = "red"`, `crossing_timestamp_seconds = 2.0518`, không lấy nhầm xe khác.
- **Khớp OCR trung thực:** `plate = "UNKNOWN"`, `raw_ocr = "UNKNOWN"`, `ocr_reason = "plate_crop_too_small"`, `tesseract_calls = 0`, `ocr_elapsed_ms = 0.0` (không biến `UNKNOWN` thành biển số giả).
- **3 file ảnh chứng cứ đều tồn tại & giải mã hợp lệ (`cv2.imdecode`):**
  - Ảnh toàn cảnh: `143,423 bytes`, `768×576×3`
  - Crop phương tiện (`f=24`): `5,358 bytes`, `68×142×3`
  - Crop biển số (`conf=0.2678`): `717 bytes`, `10×9×3`
- **Không ghi vào DB production:** `data/traffic_evidence.db` giữ nguyên SHA-256.

---

## 5. Kết quả Full Regression (Mục 7)

- **Lệnh chạy:** `.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v`
- **Log đầy đủ:** `reports/task06b_ocr_integration/regression_results.txt`
- **Kết quả:** **`181` test — `181` PASS / `0` FAIL / `0` ERROR / `0` SKIP — Exit code `0` — Thời gian `10.702s`**.

---

## 6. Xác nhận SHA-256 READ-ONLY (9/9 file không đổi)

Chi tiết tại `reports/task06b_ocr_integration/sha256_verification.txt` (`all_protected_unchanged = True`):
- `app.py`: `43F6A66BD466DC94D60FED1516806E00FD4286ECA28949BA9E83C18A9DA9B6FC` (MATCH)
- `source/track_ledger.py`: `75DBEA1AFD9105B8EAF3F84677F1BE5F3908441D3CC262153D4B7ECF8367D35B` (MATCH)
- `source/vehicle_zones.py`: `AE57F0BA1D95D238C488FB561FB80DC037C7D39772793AA30CB511C84BDCC43A` (MATCH)
- `source/violation_engine.py`: `A3341FBA046DB034B74C61E583C17BBB3582D19E2C478933479AF12AB7B8327D` (MATCH)
- `data/traffic_evidence.db`: `FF6956BB55D5ED62B9E0C586E0020D0FE0792F66C13ABE989D7AF780D607CEF7` (MATCH)
- `models/yoloA..D/best.pt`: 4/4 MATCH

---

## 7. Kết luận cuối: **`PARTIAL`**

- **Các hạng mục ĐẠT:** Luồng nối dây production gọi đúng Fix A/B/C (`0` nhánh cũ, whitelist có dấu `.` xác nhận qua live trace), Tiny Crop Gate hoạt động thực tế trong `process_video()`, 4 video E2E + evidence persistence trên DB tạm sạch sẽ (0 gắn nhầm xe, 0 biển giả từ `UNKNOWN`), và `181/181` regression PASS.
- **Lý do xếp `PARTIAL` (không nâng lên `PASS`):** Khi gọi trực tiếp qua `resolve_violation_plate_from_crops()` (dùng padding `min(10, 4%/6%)` mới của `estimate_plate_from_crop()`), tương tác padding + border-trim/resize gây đọc nhầm `5→9` trên `S035` (`20A-159.46` thay vì `20A-155.46`), `S034` (`20B1-267.39` thay vì `20B1-267.35`), và làm tụt confidence trên `S014` (`0.805 → 0.29`). Ngoài ra endpoint HTTP OCR thực tế là `POST /api/plate-ocr-test` (chưa chạy qua HTTP test client trong script do script gọi nhầm `/api/ocr_test` 404).

> Đã dừng theo đúng nguyên tắc READ-ONLY của Task 06B (không tự ý sửa code) và chờ chỉ thị tiếp theo của chủ đồ án (khắc phục nhạy cảm padding/trim của `estimate_plate_from_crop()` hoặc gộp vào Task 07).
