# BÁO CÁO RÀ SOÁT TÍNH NHẤT QUÁN CHÍNH SÁCH VALIDATOR – TASK 07B.1

- **Ngày thực hiện:** 2026-11-23
- **Chế độ thực thi:** **100% READ-ONLY** đối với `app.py`, `source/`, `tests/`, `templates/`, `data/traffic_evidence.db`, checkpoints `models/yoloA..D/best.pt`, và toàn bộ kết quả Task 06A–06C.
- **Kết luận cuối Task 07B.1:** **`PASS`** — đã khắc phục triệt để các điểm thiếu nhất quán của bản đặc tả Task 07B trước khi triển khai Task 07C, đảm bảo 100% tiêu chí bảo vệ và tính nhất quán pháp lý–kỹ thuật.

---

## 1. Tóm tắt các lỗ hổng nhất quán đã phát hiện ở Task 07B và nội dung bổ sung ở Task 07B.1

| Hạng mục | Điểm cần chỉnh sửa từ bản Task 07B ban đầu | Bổ sung / Chuẩn hóa trong Task 07B.1 | Lý do kỹ thuật & pháp lý |
|---|---|---|---|
| **A. Phân tách biển chuyển tiếp** | Bản 07B gán trực tiếp `LEGACY_TRANSITIONAL` cho biển 3 số, 4 số (`59X1-1234`, `29A-1234`) và các ký hiệu `LD, DA, MĐ, R, CT, LB` chỉ dựa trên hình dạng chuỗi OCR. | Bổ sung trạng thái thứ 6 **`LEGACY_CANDIDATE`**: mọi chuỗi khớp hình dạng biển cũ nhưng **thiếu `registration_period` / bằng chứng độc lập** chỉ được gán **`LEGACY_CANDIDATE`** (KHÔNG auto-accept OCR). Chỉ gán **`LEGACY_TRANSITIONAL`** khi có đủ căn cứ thời điểm đăng ký trước mốc chuyển tiếp. | Tránh suy diễn tình trạng pháp lý chuyển tiếp chỉ từ hình dạng chuỗi OCR; ngăn biển 5 số rớt 1 chữ số bị nhận nhầm thành biển 4 số hợp lệ. |
| **B. Tách đôi sê-ri `CD` & sửa điểm dẫn chiếu** | Bản 07B gộp `CD` vào một dòng duy nhất trong `special_series_matrix.csv` và viện dẫn `Điều 37 khoản 5 điểm đ`. | Xác minh lại văn bản `41/VBHN-BCA` (hợp nhất `79/2024/TT-BCA`): sửa chính xác thành **Điều 37 khoản 5 điểm e** (`CD, RM, KT, HC`) và **tách riêng hoàn toàn 2 quy tắc & 2 trạng thái cho `CD`**: (1) `CD` hiện hành cho xe máy chuyên dùng (`Điều 37 K5 e` → `SPECIAL_SERIES` khi có `vehicle_type=specialized_vehicle`), (2) `CD` chuyển tiếp (`Điều 39` → `LEGACY_TRANSITIONAL` khi có `registration_period=pre_2025_01_01`), (3) `CD` thiếu cả 2 context → **`UNVERIFIED`**. | Không để nhầm lẫn giữa hai chế độ pháp lý khác nhau của cùng chuỗi chữ `CD` và không gộp nhầm `CD` vào mô tô 2 chữ cái. |
| **C. Context-Aware Validation & Fallback an toàn** | Bản 07B mới chỉ có trường `vehicle_type_hint` trong test matrix, chưa chuẩn hóa đủ 5 tham số ngữ cảnh và chính sách khi thiếu context. | Chuẩn hóa đủ 5 tham số tùy chọn: `raw_text`, `vehicle_type`, `plate_color`, `registration_period`, `source_image_quality`. Khi thiếu context: **không suy đoán loại xe** (`is_series_valid_for_vehicle=None`), **không tự xác nhận chuyển tiếp** (`LEGACY_CANDIDATE`), **không tự chấp nhận sê-ri đặc thù** (`CD`/`RM`/`KT`/`HC` → `UNVERIFIED`), và giữ fallback an toàn cho biển dân sự hiện hành không xung đột (`20A-155.46`, `20AK-025.57` kèm `context_warnings=['missing_vehicle_type']`). | Đảm bảo độ chặt pháp lý khi thiếu ngữ cảnh mà vẫn tương thích ngược 100% với `POST /api/plate-ocr-test`, wrappers cũ và 182 regression tests. |
| **D. Bảo toàn mã địa phương cũ sau sáp nhập 2025** | Đã có đủ 81 mã trong `province_code_reference.csv`, nhưng `validator_policy.json` chưa có cấu trúc ánh xạ `1 tỉnh mới -> nhiều mã` tường minh. | Nhúng tường minh ánh xạ `unit_to_codes_2025` (35 đơn vị: 34 tỉnh/thành + `80` Cục CSGT → 81 mã) cùng cờ bất biến `preserve_all_pre_merger_codes = true` và `single_code_per_province_forbidden = true`. | Ngăn chặn tuyệt đối việc hardcode 1 mã duy nhất cho tỉnh mới hay loại bỏ mã cũ hợp lệ như `97` (Thái Nguyên), `61/72` (TP.HCM), `77` (Gia Lai), `34` (Hải Phòng). |
| **E. Bảo toàn `raw_text` tuyệt đối** | Đã có quy tắc cấm thay ký tự & dịch biên nhưng test matrix chưa có cột kiểm chứng bất biến `expected_raw_text_preserved` và test riêng cho `raw_text` có khoảng trắng/chữ thường. | Thêm cột `expected_raw_text_preserved` cho toàn bộ 62 test cases + test chuyên biệt `CTX-12-RAW-IMMUTABLE`, `NEG-NO-SUBST-S5`, `NEG-NO-SUBST-B8`, `CTX-05-4DIGIT-NO-REG`, `CTX-11-AMBIG-4VS5`. | Khẳng định `result.raw_text == input_raw_text` trong 100% mọi trường hợp; triệt tiêu lỗi `59X1-1234` → `59X-112.34`. |

---

## 2. Xác nhận 12 nhóm test bắt buộc bổ sung trong `validator_test_matrix.csv`

Tổng số test cases đã tăng từ `49` lên **`62` cases** tại [validator_test_matrix.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/validator_test_matrix.csv). Mọi test synthetic đều gắn nhãn **`SYNTHETIC_NOT_GROUND_TRUTH`** (tách biệt hoàn toàn khỏi 13 mẫu `VERIFIED_IMAGE_GT`):

| # | Yêu cầu Mục 3 (Task 07B.1) | Test ID trong matrix | Đầu vào & Context chính | Kết quả kỳ vọng (`classification` / `normalized`) |
|---:|---|---|---|---|
| 1 | CD hiện hành với đúng loại phương tiện | `CTX-01-CD-CURRENT` | `29CD-045.67`, `vehicle_type=specialized_vehicle`, `post_2025_01_01` | `SPECIAL_SERIES` / `29CD-045.67` |
| 2 | CD chuyển tiếp khi có đủ registration context | `CTX-02-CD-TRANSITIONAL` | `29CD-045.67`, `vehicle_type=truck`, `registration_period=pre_2025_01_01` | `LEGACY_TRANSITIONAL` / `29CD-045.67` |
| 3 | CD thiếu context | `CTX-03-CD-NO-CONTEXT` | `29CD-045.67`, `vehicle_type=none`, `registration_period=none` | `UNVERIFIED` / `UNKNOWN` |
| 4 | Biển 3 số không có ngày đăng ký | `CTX-04-3DIGIT-NO-REG` | `29H-123`, `vehicle_type=car`, `registration_period=none` | `LEGACY_CANDIDATE` / `29H-123` (không auto-accept OCR) |
| 5 | Biển 4 số không có ngày đăng ký | `CTX-05-4DIGIT-NO-REG` | `59X1-1234`, `vehicle_type=motorcycle`, `registration_period=none` | `LEGACY_CANDIDATE` / `59X1-1234` (cấm `59X-112.34`) |
| 6 | Biển 4 số có bằng chứng chuyển tiếp | `CTX-06-4DIGIT-WITH-REG` | `59X1-1234`, `vehicle_type=motorcycle`, `registration_period=pre_2025_01_01` | `LEGACY_TRANSITIONAL` / `59X1-1234` |
| 7 | Biển hiện hành nhưng thiếu `vehicle_type` | `CTX-07-CURRENT-NO-VTYPE` | `20A-155.46`, `vehicle_type=none` | `CURRENT_STANDARD` / `20A-155.46` (`is_series_valid_for_vehicle=None`, `context_warnings=['missing_vehicle_type']`) |
| 8 | Sê-ri RM với `motorcycle` | `CTX-08-RM-MOTORCYCLE` | `51RM-123.45`, `vehicle_type=motorcycle` | `INVALID` / `UNKNOWN` |
| 9 | Sê-ri RM với `trailer`/`semi_trailer` | `CTX-09-RM-TRAILER` | `51RM-123.45`, `vehicle_type=semi_trailer` | `SPECIAL_SERIES` / `51RM-123.45` |
| 10 | Mã địa phương cũ sau sáp nhập | `CTX-10-MERGED-OLD-PROV` (+ `POS-PROV-61,72,34`) | `97A-123.45` (`Thái Nguyên: 20,97`) | `CURRENT_STANDARD` / `97A-123.45` |
| 11 | Raw OCR mơ hồ giữa 4 và 5 số | `CTX-11-AMBIG-4VS5` | `59X11234`, `vehicle_type=none` | `UNVERIFIED` / `UNKNOWN` |
| 12 | Không làm thay đổi `raw_text` trong mọi trường hợp | `CTX-12-RAW-IMMUTABLE` (+ cột `expected_raw_text_preserved` toàn bảng) | `"  20-ak  025.57  "`, `vehicle_type=motorcycle` | `CURRENT_STANDARD` / `20AK-025.57`, **`raw_text == "  20-ak  025.57  "`** |

*(Bổ sung thêm: `CTX-RM-NO-VTYPE`, `CTX-KT-NO-CTX`, `CTX-HC-NO-CTX`, `CTX-BLUE-BAD-LET`, `NEG-NO-SUBST-S5`, và các cặp `NO-REG` vs `WITH-REG` cho `LD`, `MĐ1`.)*

---

## 3. Rà soát tương thích & Kiểm tra toàn vẹn SHA-256

- **Tương thích production (chi tiết tại [compatibility_impact.md](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/compatibility_impact.md)):**
  - `process_traffic_frame()` tại `app.py:2656-2704` (luồng vi phạm) và `app.py:2796-2807` (luồng phân tích) đều đã có sẵn `vehicle_type` từ YOLO-A (`car`, `motorcycle`, `truck`, `bus`) và `source_image_quality` từ `plate_crop` — truyền xuống `resolve_violation_plate_from_crops()` và `ocr_plate_details()` qua tham số tùy chọn mặc định `None`.
  - **Không thay đổi:** chữ ký các wrapper cũ, ngưỡng OCR (`0.55`/`0.70`), Tiny Crop Gate (`28×12`/`480`), Violation Engine, Tracking, DB schema SQLite, hay `templates/index.html`.
  - **Giới hạn đã ghi nhận trung thực:** YOLO-A hiện chỉ có 4 lớp (`car`, `motorcycle`, `truck`, `bus`), chưa có lớp riêng cho `trailer`/`specialized_vehicle`, nên trong production hiện tại `CD`/`RM`/`KT`/`HC` sẽ rơi an toàn về `UNVERIFIED` (chờ xác minh Admin) thay vì auto-accept mù.
- **Xác minh SHA-256 ([sha256_verification.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/sha256_verification.txt)):**
  - **`35/35` file baseline bảo vệ UNCHANGED (MATCH)** + snapshot xác minh `templates/index.html` không bị sửa đổi; toàn bộ báo cáo Task 06A–06C giữ nguyên.

---

## 4. Kết luận cuối Task 07B.1: **`PASS`**

| Tiêu chí hoàn thành (Mục 6) | Kết quả |
|---|---|
| Không còn nhầm lẫn giữa `CD` hiện hành (`Điều 37 K5 e`) và `CD` chuyển tiếp (`Điều 39`) | **ĐẠT** (tách riêng 2 quy tắc + nhánh thiếu context → `UNVERIFIED`) |
| Không tự gán `LEGACY_TRANSITIONAL` nếu thiếu bằng chứng đăng ký | **ĐẠT** (bổ sung `LEGACY_CANDIDATE`, chỉ nâng lên `LEGACY_TRANSITIONAL` khi có `registration_period`) |
| Không biến đổi cấu trúc biển 4 số (`59X1-1234` ≠ `59X-112.34`) & bảo toàn `raw_text` | **ĐẠT** |
| Không loại bỏ mã địa phương cũ hợp lệ sau sáp nhập 2025 | **ĐẠT** (81 mã / 35 đơn vị, bất biến đa mã trên mỗi tỉnh mới) |
| Có đủ 12 nhóm test riêng cho context-aware & thiếu context (đánh dấu synthetic riêng) | **ĐẠT** (`62` test cases trong `validator_test_matrix.csv`) |
| 100% READ-ONLY trên source, test, templates, DB, checkpoints | **ĐẠT** (`35/35` SHA-256 MATCH) |

> **Đã dừng sau khi hoàn tất Task 07B.1** — chờ phê duyệt của bạn để triển khai **Task 07C**.
