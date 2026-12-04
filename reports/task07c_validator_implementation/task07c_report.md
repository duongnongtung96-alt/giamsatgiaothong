# BÁO CÁO NGHIỆM THU TASK 07C – IMPLEMENT CONTEXT-AWARE VIETNAMESE LICENSE PLATE VALIDATOR

- **Ngày hoàn thành:** 2026-11-23
- **Kết luận cuối:** **`PASS`** (đạt 12/12 tiêu chí Mục 9: `62/62` test specification PASS, `182/182` regression cũ PASS → tổng **`190/190 PASS`**, `7/7` OCR Task 06C không regression, `5/5` Production E2E & HTTP API trên DB tạm PASS, **`35/35` file bảo vệ giữ nguyên SHA-256**).
- **Backup trước sửa:** `.codex_backups/20261123_task07c_before/` (`app.py`, `tests/test_phase4b_pipeline.py`, `tests/test_pipeline_components.py`).

---

## 1. Kiểm tra Baseline trước khi triển khai

- Đã chụp SHA-256 baseline cho `36` file (`app.py`, toàn bộ `source/*.py`, `tests/*.py`, `templates/index.html`, `data/traffic_evidence.db`, `models/yoloA..D/best.pt`, `requirements.txt`).
- Đã chạy baseline regression trước sửa: **`Ran 182 tests in 11.738s — OK`** (`182` PASS / `0` FAIL / `0` ERROR / `0` SKIP).

---

## 2. Danh sách File & Hàm thay đổi (Đúng phạm vi tối thiểu)

| Loại | File | Nội dung thay đổi & Lý do |
|---|---|---|
| **Tạo mới** | [source/plate_validator.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/source/plate_validator.py) | Module validator độc lập theo chính sách Task 07B & 07B.1 (`41/VBHN-BCA`): 6 trạng thái phân loại (`CURRENT_STANDARD`, `SPECIAL_SERIES`, `LEGACY_CANDIDATE`, `LEGACY_TRANSITIONAL`, `UNVERIFIED`, `INVALID`), bảng `81` mã địa phương 2025 nạp từ `province_code_reference.csv` (có fallback khớp 100%), tách đôi `CD` hiện hành (`Đ37 K5 e`) vs `CD` chuyển tiếp (`Đ39`), bảo toàn nguyên vẹn `raw_text`, cấm thay `O↔0`/`I↔1`/`S↔5`/`B↔8`, cấm dịch biên `59X1-1234 → 59X-112.34`. |
| **Tạo mới** | [tests/test_plate_validator.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/tests/test_plate_validator.py) | Bộ test độc lập đọc trực tiếp toàn bộ **`62` test cases** từ `reports/task07b_validator_policy/validator_test_matrix.csv` (tách bạch `10` biển `VERIFIED_IMAGE_GT` với `SYNTHETIC_NOT_GROUND_TRUTH`), kiểm tra bất biến `raw_text`, tách đôi `CD`, chống biến đổi `59X1-1234`, mã tỉnh 2025, thiếu context và wrapper tương thích ngược. |
| **Cập nhật hẹp** | [app.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py) | Ủy quyền `normalize_plate()`, `_normalize_ocr_text()`, `_is_valid_plate_format()` sang `source/plate_validator.py`; cập nhật `record_violation()` và `get_violations_for_plate()`; truyền `vehicle_type` sẵn có từ `process_traffic_frame()` vào `resolve_violation_plate_from_crops()` / `ocr_plate_details()`; gắn thêm các trường additive (`plate_classification`, `plate_reason_code`, `province_code`, `context_warnings`) vào OCR details & `POST /api/plate-ocr-test`. **Không sửa** `estimate_plate_from_crop()`, preprocessing, ngưỡng `0.55`/`0.70`, Tiny Crop Gate, DB schema, tracking, Violation Engine hay `templates/index.html`. |

Chi tiết phân tích từng caller & cơ chế bảo toàn API cũ lưu tại [compatibility_verification.md](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07c_validator_implementation/compatibility_verification.md).

---

## 3. Kết quả kiểm thử (Giai đoạn E)

### E1. Báo cáo tách biệt Test mới / Test cũ / Tổng số

| Bộ kiểm thử | Số test | PASS | FAIL | ERROR | SKIP | Exit Code | Thời gian | Log chi tiết |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| **Test mới (`tests/test_plate_validator.py`)** | **8 methods (`62` spec cases)** | **8 (`62/62`)** | **0** | **0** | **0** | **`0`** | `2.527s` | [validator_test_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07c_validator_implementation/validator_test_results.txt) |
| **Test regression cũ (13 file test hiện có)** | **182** | **182** | **0** | **0** | **0** | **`0`** | — | [regression_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07c_validator_implementation/regression_results.txt) |
| **TỔNG FULL REGRESSION (`discover -s tests`)** | **190** | **190** | **0** | **0** | **0** | **`0`** | `9.952s` (`12.48s` proc) | [regression_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07c_validator_implementation/regression_results.txt) |

> *Ghi nhận xử lý tương thích trong quá trình chạy E1:* Lần chạy đầu phát hiện 2 ca tra cứu không dấu (`30H89234`, `51A17556`) trong `tests/test_admin_features.py` bị chặn bởi `get_violations_for_plate()`. Đã bổ sung nhánh khớp ứng viên chỉ đọc riêng trong `get_violations_for_plate()` (đối chiếu với bản ghi đã lưu hợp lệ trong DB mà **tuyệt đối không nới lỏng** `validate_vietnamese_plate()`, OCR hay `record_violation()`), đưa toàn bộ regression lên **`190/190 PASS`**.

### E2. Kiểm chứng OCR Regression Task 06C (`7/7 PASS`)

Chi tiết lưu tại [ocr_regression_results.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07c_validator_implementation/ocr_regression_results.csv):

| Sample | Kỳ vọng | `resolve_violation_plate_from_crops()` | `raw_ocr` | `ocr_conf` | `plate_classification` | Calls | Kết quả |
|---|---|---|---|---:|---|---:|---|
| **`S035`** | Không trả `20A-159.46` | `UNKNOWN` (`HTTP /api/plate-ocr-test`: **`20A-155.46`**, `0.79`) | `20A-155.46` | `None` | `CURRENT_STANDARD` | 15 | **PASS** |
| **`S034`** | Không trả `20B1-267.39` | **`20B1-267.35`** | `20-B 1267.3 5` | `0.597` | `CURRENT_STANDARD` | 15 | **PASS** |
| **`S014`** | `59X3-080.50` hoặc `UNKNOWN` an toàn | `UNKNOWN` (`below_confidence_threshold`) | `59-X3 08050` | `0.465` | `CURRENT_STANDARD` | 15 | **PASS** |
| **`S037`** | Đọc đúng `51A-175.56` | **`51A-175.56`** (`HTTP API`: **`51A-175.56`**, `0.91`) | `51A-175.56` | `0.71` | `CURRENT_STANDARD` | **1** | **PASS** |
| **`S036`** | Validator xử lý đúng `20AK-025.57`, OCR trung thực | `UNKNOWN` (`conf=None`, không tạo biển giả `70AK-075.57`); `validate_vietnamese_plate("20-AK 025.57", vehicle_type="motorcycle")` = **`CURRENT_STANDARD: 20AK-025.57`** | `70-AK 075.57` | `None` | `CURRENT_STANDARD` | 15 | **PASS** |
| **`S002`** | Đọc đúng `59K2-894.26` | **`59K2-894.26`** | `59-K2 894.26` | `0.815` | `CURRENT_STANDARD` | 6 | **PASS** |
| **`S001`** | Tiny Crop Gate chặn, `0` Tesseract calls | **`UNKNOWN`** (`plate_crop_too_small`) | `UNKNOWN` | `0.0` | `UNVERIFIED` | **0** | **PASS** |

### E3. Kiểm chứng Production E2E trên DB tạm cô lập (`5/5 PASS`)

Chi tiết lưu tại [production_e2e_results.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07c_validator_implementation/production_e2e_results.csv):

| Kịch bản E2E (DB tạm) | Violations | DB Rows | Dedup Run 2 | YOLO-C / Tess Calls | Biển số | Evidence | Kết quả |
|---|---:|---:|---:|---|---|---|---|
| `process_video: cctv_6s_h264.mp4` (`y=470 ADMIN_CONFIRMED`) | 1 (`track_id=5`) | 1 | **0** | `4` / **`0`** | `UNKNOWN` (Tiny Gate) | 3/3 ảnh đọc được | **PASS** |
| `process_video: giao_thong_nga_tu.mp4` (negative) | 0 | 0 | 0 | **`0` / `0`** | N/A | N/A | **PASS** (Violation-Only OCR) |
| `process_traffic_frame(analysis_mode)`: `giao_thong_nga_tu.mp4 f=10` | 0 | 0 | 0 | `15` / — | **`59K2-894.26`** | OK | **PASS** |
| `POST /api/plate-ocr-test` (`S035`) | 0 | 0 | 0 | `1` / — | **`20A-155.46`** (`HTTP 200`, `conf=0.79`, `CURRENT_STANDARD`) | OK | **PASS** |
| `POST /api/plate-ocr-test` (`S037`) | 0 | 0 | 0 | `1` / — | **`51A-175.56`** (`HTTP 200`, `conf=0.91`, `CURRENT_STANDARD`) | OK | **PASS** |

---

## 4. Xác minh toàn vẹn SHA-256 (Giai đoạn F)

Chi tiết đầy đủ tại [sha256_verification.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07c_validator_implementation/sha256_verification.txt):
- **35/35 file được bảo vệ** (`data/traffic_evidence.db`, `models/yoloA..D/best.pt`, `source/track_ledger.py`, `source/vehicle_zones.py`, `source/violation_engine.py`, `source/media_analysis.py`, `source/model_config.py`, `templates/index.html`, toàn bộ 13 file test cũ, `requirements.txt`): **`UNCHANGED (MATCH)`** (`0` vi phạm phạm vi).
- **File sửa trong phạm vi (`1` file):** `app.py`.
- **File mới trong phạm vi (`2` file):** `source/plate_validator.py`, `tests/test_plate_validator.py`.

---

## 5. Giới hạn & Rủi ro còn lại (Báo cáo trung thực)

1. **Giới hạn 4 lớp của YOLO-A:** YOLO-A hiện chỉ phân loại `car`, `motorcycle`, `truck`, `bus` (chưa có lớp `trailer`/`semi_trailer` hay `specialized_vehicle`), do đó trong luồng video tự động các sê-ri đặc thù `RM`/`CD`/`KT`/`HC` rơi an toàn về `UNVERIFIED` (chờ xác minh thủ công) thay vì tự động chấp nhận.
2. **Thiếu dữ liệu thời điểm đăng ký trong video thực tế:** Pipeline camera không có `registration_period`, nên biển 3/4 số và 8 ký hiệu chuyển tiếp Điều 39 giữ trạng thái `LEGACY_CANDIDATE` (không tự nâng thành `LEGACY_TRANSITIONAL` hay auto-accept OCR).
3. **Chất lượng đọc OCR trên ảnh 2 dòng `S036`:** Validator đã chấp nhận chính xác `20-AK 025.57 → 20AK-025.57`, nhưng trên ảnh crop thực tế `S036` Tesseract hiện vẫn đọc nhầm `'2'→'7'` (`70-AK 075.57`, `conf=None` → bị chặn an toàn về `UNKNOWN`). Việc cải tiến tách 2 dòng OCR nằm ngoài phạm vi Task 07C.
4. **Biển xe nước ngoài (`NG, QT, CV, NN` — Điều 37 khoản 6)** và các biến thể phụ `LEGAL_UNVERIFIED` trong QCVN 08:2024/BCA tiếp tục nằm ngoài phạm vi Task 07C.
