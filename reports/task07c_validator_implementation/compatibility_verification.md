# XÁC MINH TƯƠNG THÍCH NGƯỢC TOÀN HỆ THỐNG (COMPATIBILITY VERIFICATION) – TASK 07C

- **Ngày xác minh:** 2026-11-23
- **Kết quả:** **`PASS`** — `190/190` unit & regression tests (`182` test cũ không sửa đổi + `8` test methods / `62` specification cases mới) + `7/7` OCR Task 06C regression + `5/5` Production E2E & HTTP API checks.

---

## 1. Bảng đối chiếu thiết kế Implementation & Callers (Giai đoạn A → C)

| File | Hàm | Chức năng trước Task 07C | Chức năng sau Task 07C | Caller liên quan | Rủi ro & Kết quả tương thích |
|---|---|---|---|---|---|
| `source/plate_validator.py` *(mới)* | `validate_vietnamese_plate()`, `PlateValidationResult`, `normalize_plate_for_lookup()`, `normalize_ocr_text_safe()`, `is_safe_ocr_plate_format()` | Chưa tồn tại | Validator 6 trạng thái (`CURRENT_STANDARD`, `SPECIAL_SERIES`, `LEGACY_CANDIDATE`, `LEGACY_TRANSITIONAL`, `UNVERIFIED`, `INVALID`), 81 mã địa phương 2025, tách đôi `CD`, bảo toàn `raw_text`, cấm thay ký tự & dịch biên | `app.py`, `tests/test_plate_validator.py` | Độc lập hoàn toàn (chỉ dùng stdlib), không phá vỡ module khác. |
| `app.py` | `normalize_plate(plate)` (`L647`) | Regex `\d{2}[A-Z]\d?\d{5}` → từ chối `20AK-025.57`, bóp méo `59X1-1234` → `59X-112.34`, nhận `00A-123.45` | Ủy quyền sang `normalize_plate_for_lookup(plate)` giữ nguyên chữ ký `(str \| None) -> str` | `seed_demo_records` (`L344,362`), `record_violation` (`L736`), `get_violations_for_plate` (`L822`) | **PASS** — `59X1-1234` giữ nguyên, `20AK-025.57` hợp lệ, `00A`/`10A` trả `UNKNOWN`. |
| `app.py` | `record_violation(record)` (`L736-743`) | Kiểm tra bằng `_is_valid_plate_format()` cũ | Kiểm tra `validate_vietnamese_plate(..., channel="lookup").is_lookup_allowed` | `POST /api/violations`, `process_video()` | **PASS** — không đổi DB schema, không mất bản ghi hợp lệ. |
| `app.py` | `get_violations_for_plate(plate, vehicle_type)` (`L825-858`) | Chỉ khớp `normalize_plate(plate)` | Hỗ trợ tra cứu cả chuỗi có dấu (`59X1-1234`, `20AK-025.57`) lẫn chuỗi công dân nhập không dấu (`51A17556`, `30H89234`) trên bản ghi đã lưu trong DB, **không nới lỏng OCR hay persistence** | `GET /api/violations/search`, `tests/test_admin_features.py` | **PASS** — 100% test tra cứu công khai `test_admin_features.py` đạt (đã phát hiện và xử lý triệt để trường hợp `"30H89234"` / `"51A17556"`). |
| `app.py` | `_normalize_ocr_text(raw)` (`L1397`) & `_is_valid_plate_format(value)` (`L1401`) | Xóa ký tự đặc biệt theo chiều dài 8/9 & regex `[A-Z]` | Ủy quyền sang `normalize_ocr_text_safe` & `is_safe_ocr_plate_format`, giữ nguyên chữ ký cũ | `tests/test_phase4b_pipeline.py`, `tests/test_pipeline_components.py` | **PASS** — `182/182` test cũ PASS nguyên vẹn. |
| `app.py` | `_select_best_ocr_attempt()` (`L1762-1895`) & `ocr_plate_details()` (`L1898-2026`) | Chỉ dùng `valid: bool` | Gọi `validate_vietnamese_plate(raw, vehicle_type=..., plate_color=..., registration_period=..., source_image_quality=...)`; giữ nguyên mọi khóa cũ (`raw_ocr`, `normalized_ocr`, `ocr_confidence`, `validation_status`, `ocr_reason`) và bổ sung khóa additive (`plate_classification`, `plate_reason_code`, `plate_format_family`, `province_code`, `context_warnings`, `ground_truth_status`) | `resolve_violation_plate_from_crops`, `process_traffic_frame`, `plate_ocr_test`, `ocr_plate_crop` | **PASS** — ngưỡng `0.55`/`0.70`, Tiny Crop Gate (`28×12`/`480`), và preprocessing giữ nguyên 100%. |
| `app.py` | `resolve_violation_plate_from_crops()` (`L2028`) & `process_traffic_frame()` (`L2709, L2851`) | Không truyền `vehicle_type` | Bổ sung tham số tùy chọn `vehicle_type: str \| None = None` (mặc định `None`); `process_traffic_frame` truyền `classify_vehicle_name(...)` khi có sẵn (không tạo `registration_period` hay `plate_color`) | `process_video()`, `tests/test_phase4b_pipeline.py` | **PASS** — 6-tuple trả về không đổi, thiếu context không crash. |
| `app.py` | `plate_ocr_test()` (`L4296-4315`) | Trả JSON cũ | Giữ nguyên mọi khóa JSON cũ + bổ sung additive `plate_classification`, `plate_reason_code`, `province_code`, `context_warnings` | `POST /api/plate-ocr-test` | **PASS** — S035 (`20A-155.46`, `conf=0.79`) & S037 (`51A-175.56`, `conf=0.91`) trả HTTP 200 + `context_warnings` đầy đủ. |
| `app.py` | `estimate_plate_from_crop()` & preprocessing | Đã nghiệm thu tại Task 06C | **KHÔNG CHỈNH SỬA** | `resolve_violation_plate_from_crops` | **PASS** — `0` regression trên 7 mẫu Task 06C. |

---

## 2. Xác nhận các thành phần bảo vệ không thay đổi

- **OCR thresholds (`0.55` / `0.70`), Tiny Crop Gate (`28×12`, `480`), Tesseract whitelist, preprocessing (`_trim_dark_plate_border`, `_resize_plate_single_stage`, `_ocr_variants`):** Không đổi.
- **YOLO-A/B/C/D checkpoints (`models/yoloA..D/best.pt`):** `4/4` giữ nguyên SHA-256.
- **Tracking, ROI & Violation Engine (`source/track_ledger.py`, `source/vehicle_zones.py`, `source/violation_engine.py`, `source/media_analysis.py`):** Giữ nguyên SHA-256.
- **Database production (`data/traffic_evidence.db`) & UI (`templates/index.html`):** Giữ nguyên SHA-256, không sửa DB schema.
