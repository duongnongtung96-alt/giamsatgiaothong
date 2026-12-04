# ĐÁNH GIÁ TÁC ĐỘNG TƯƠNG THÍCH TOÀN HỆ THỐNG (COMPATIBILITY IMPACT) – TASK 07B / 07B.1

- **Cập nhật Task 07B.1 (2026-11-23):** Bổ sung cơ chế truyền ngữ cảnh (`ValidationContext`: `vehicle_type`, `plate_color`, `registration_period`, `source_image_quality`), fallback an toàn khi thiếu context trong production, phân tách `LEGACY_CANDIDATE` vs `LEGACY_TRANSITIONAL`, và tách 2 nhánh `CD` hiện hành (`Điều 37 K5 e`) vs `CD` chuyển tiếp (`Điều 39`).
- **Chế độ kiểm toán:** **100% READ-ONLY** đối với `app.py`, `source/`, `tests/`, `templates/`, `data/traffic_evidence.db`, checkpoint YOLO-A/B/C/D.

---

## 1. Bản đồ điểm gọi Validator & Khả năng cung cấp Context trong Pipeline hiện tại

| Thành phần / Luồng | Vị trí thực tế trong `app.py` / `templates/` | Context hiện CÓ SẴN | Context hiện THIẾU | Hành vi Fallback an toàn đề xuất ở Task 07C |
|---|---|---|---|---|
| **1. Luồng vi phạm (Violation OCR)** | `process_traffic_frame()` (`app.py:2656-2704`) → `resolve_violation_plate_from_crops()` (`app.py:1984-2111`) → `ocr_plate_details()` (`app.py:1862-1981`) | `vehicle_type = classify_vehicle_name(class_name)` (`car`, `motorcycle`, `truck`, `bus`); `source_image_quality` (`crop_w, crop_h, plate_conf, sharpness`) | `plate_color` (`None`), `registration_period` (`None`), không có lớp YOLO riêng cho `trailer`/`specialized_vehicle` | Truyền tùy chọn `vehicle_type` & `source_image_quality` qua tham số keyword mặc định `None` (không phá chữ ký cũ). `motorcycle` dùng để chặn cứng `RM` & `CD` hiện hành; vì thiếu `registration_period` và không có lớp `trailer`/`specialized_vehicle`, mọi mẫu `CD`/`RM`/`KT`/`HC` trả `UNVERIFIED` và biển 3/4 số trả `LEGACY_CANDIDATE` (không auto-accept OCR). |
| **2. Luồng phân tích ảnh/video (Analysis Mode)** | `process_traffic_frame()` (`app.py:2796-2854`) → `ocr_plate_details(plate_crop)` (`app.py:2807`) | Nếu `vehicle = associate_plate_to_vehicle(...)` khác `None`: có `vehicle_type` & `source_image_quality`. Nếu `vehicle is None` (unmatched, `L2849-2854`): không có `vehicle_type` | `plate_color` (`None`), `registration_period` (`None`); `vehicle_type=None` khi unmatched | Khi unmatched (`vehicle_type=None`), **tuyệt đối không suy đoán loại xe** (đúng nguyên tắc sẵn có tại `app.py:2849-2850`). Biển dân sự hiện hành rõ cấu trúc (`20A-155.46`, `20AK-025.57`) trả `CURRENT_STANDARD` kèm `context_warnings=['missing_vehicle_type']`; mọi sê-ri đặc thù/mơ hồ trả `UNVERIFIED`. |
| **3. API thử nghiệm OCR** | `POST /api/plate-ocr-test` (`app.py:4217-4269`) → `ocr_plate_details(plate_crop)` (`app.py:4254`) | `source_image_quality` (`plate_crop.shape`, `best_conf`) | `vehicle_type=None`, `plate_color=None`, `registration_period=None` | Chạy fallback thiếu context: giữ nguyên đọc đúng `S035` (`20A-155.46`), `S037` (`51A-175.56`), `S036` (`20AK-025.57`), nhưng trả `UNVERIFIED` nếu ảnh là `CD`/`RM`/`KT`/`HC` hoặc chuỗi mơ hồ `59X11234`, và trả `LEGACY_CANDIDATE` cho biển 3/4 số. |
| **4. Wrappers chuỗi cũ** | `normalize_plate()` (`app.py:641-649`), `_normalize_ocr_text()` (`app.py:1392-1398`), `_is_valid_plate_format()` (`app.py:1401-1406`) | Chỉ có `raw_text: str` | Toàn bộ 4 trường context = `None` | **KHÔNG ĐỔI CHỮ KÝ HÀM CŨ.** Ủy quyền sang `source/plate_validator.py`: `_is_valid_plate_format()` chỉ trả `True` cho `CURRENT_STANDARD` (và `SPECIAL_SERIES`/`LEGACY_TRANSITIONAL` chỉ khi gọi hàm mới có đủ context); `normalize_plate()` trên kênh lookup cho phép giữ nguyên cấu trúc sạch của `CURRENT_STANDARD` và `LEGACY_CANDIDATE` (như `59X1-1234`, `29A-1234`, `51LD-123.45`) mà không bóp méo thành `59X-112.34`. |
| **5. Ghi & Tra cứu SQLite DB** | `record_violation()` (`app.py:729-818`), `get_violations_for_plate()` (`app.py:820-839`), `GET /api/violations/search` (`app.py:4417-4433`), `POST /api/violations` (`app.py:4436-4449`) | `vehicle_type` (có trong `record` và query param `vehicle_type`) | `plate_color`, `registration_period` (chưa có cột riêng trong DB) | **KHÔNG ĐỔI DB SCHEMA.** Mọi trường mới (`plate_classification`, `plate_reason_code`, `context_warnings`, `raw_ocr`, `ground_truth_status`) lưu cộng thêm vào JSON `raw_metadata`. Tra cứu DB bảo toàn `20AK-025.57` và `59X1-1234` không bị bóp méo. |
| **6. Admin Review & UI** | `POST /api/admin/violations/<id>/review` (`app.py:4550-4570`), `templates/index.html` (`L285, L310-312, L403-415, L544-550`) | Chưa có API sửa biển số Admin trong mã nguồn hiện tại | Không áp dụng | Giữ nguyên khóa `validation_status` (`"format_valid"` / `"unverified"`) cho UI & 182 test hiện có; `LEGACY_CANDIDATE`, `UNVERIFIED`, `INVALID` đều giữ `validation_status="unverified"` trong luồng OCR tự động để không tạo biển giả trên UI. |

---

## 2. Danh sách thành phần BẮT BUỘC KHÔNG ĐỔI ở Task 07C

1. **Chữ ký các wrapper cũ:** `normalize_plate(plate: str | None) -> str`, `_normalize_ocr_text(raw: str) -> str`, `_is_valid_plate_format(value: str) -> bool`, `ocr_plate_crop(crop) -> str`, và 6-tuple trả về của `resolve_violation_plate_from_crops()`.
2. **Ngưỡng OCR & chọn ứng viên:** giữ nguyên `OCR_CONFIDENCE_FLOOR = 0.55`, `OCR_EARLY_EXIT_CONFIDENCE = 0.70`, `ambiguity_margin = 0.12`.
3. **Tiny Crop Gate:** giữ nguyên `OCR_MIN_PLATE_WIDTH = 28`, `OCR_MIN_PLATE_HEIGHT = 12`, `OCR_MIN_PLATE_AREA = 480` (`0` Tesseract calls trên `S001`).
4. **Violation Engine, Tracking & ROI:** giữ nguyên `source/violation_engine.py`, `source/track_ledger.py`, `source/vehicle_zones.py`, `source/media_analysis.py`.
5. **Database schema & UI templates:** không chạy migration trên `data/traffic_evidence.db`, không sửa `templates/index.html`.
6. **182 regression tests hiện có:** giữ `182/182 PASS` cùng với bộ test mới `tests/test_plate_validator.py`.

---

## 3. Chiến lược ánh xạ 6 trạng thái mới sang `validation_status` tương thích ngược

| `classification` (Validator mới) | `is_ocr_auto_accepted` (luồng OCR tự động) | `validation_status` (tương thích `app.py` / UI / 182 tests) | `is_lookup_allowed` (tra cứu DB) | Ghi chú an toàn |
|---|---|---|---|---|
| `CURRENT_STANDARD` | `True` (khi `ocr_confidence >= 0.55`) | `"format_valid"` (nếu đạt confidence) / `"unverified"` | `True` | Ghi kèm `context_warnings` nếu thiếu `vehicle_type`/`plate_color`. |
| `SPECIAL_SERIES` | `True` **CHỈ KHI** có đủ `vehicle_type` khớp + `ocr_confidence >= 0.55` | `"format_valid"` (khi đủ context & confidence) | `True` | Không bao giờ xảy ra khi thiếu context (thiếu context → `UNVERIFIED`). |
| `LEGACY_TRANSITIONAL` | `True` **CHỈ KHI** có đủ `registration_period` + `ocr_confidence >= 0.55` | `"format_valid"` (khi có đủ chứng cứ chuyển tiếp & confidence) | `True` | Trong production hiện chưa có dữ liệu ngày đăng ký → không bao giờ tự gán từ OCR thuần. |
| `LEGACY_CANDIDATE` | **`False`** (yêu cầu Admin xác minh / không auto-promote OCR) | `"unverified"` (vẫn lưu `normalized_candidate` & `raw_ocr` trong metadata chẩn đoán) | `True` (bảo toàn `59X1-1234`, `29A-1234`, `51LD-123.45` không bóp méo) | Chặn tuyệt đối rủi ro biển 5 số rớt 1 chữ số biến thành false accept biển 4 số. |
| `UNVERIFIED` | **`False`** | `"unverified"` (`normalized_ocr = "UNKNOWN"`) | `False` | Áp dụng cho `CD`/`RM`/`KT`/`HC` thiếu context, `59X11234` mơ hồ 4-vs-5 số, Tiny Crop Gate. |
| `INVALID` | **`False`** | `"unverified"` (`normalized_ocr = "UNKNOWN"`) | `False` | Chặn mã tỉnh sai, chữ cấm, thiếu số (`29MD1`, `51LD`, `51RM`), `RM` trên `motorcycle`, `000.00`. |
