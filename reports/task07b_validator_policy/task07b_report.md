# BÁO CÁO TASK 07B – VIETNAMESE LICENSE PLATE VALIDATOR POLICY & TEST SPECIFICATION

- **Ngày thực hiện:** 2026-11-23
- **Chế độ thực thi:** **100% READ-ONLY** đối với mã nguồn production (`app.py`, `source/`), bộ test (`tests/`), cơ sở dữ liệu (`data/traffic_evidence.db`), checkpoint `models/yoloA..D/best.pt`, và cấu hình dự án.
- **Kết luận Task 07B:** **PASS (SPECIFICATION READY FOR TASK 07C)** — toàn bộ 8 sản phẩm bàn giao đã hoàn thiện; phân tách rạch ròi 5 lớp thông tin (quy định pháp lý đã xác minh, kết quả Ground Truth, kết quả kiểm toán source code, đề xuất kỹ thuật, và các điểm chưa xác minh `LEGAL_UNVERIFIED`).

---

## 1. Quy định pháp lý đã xác minh (Legal Basis — `LEGAL_VERIFIED`)

Mọi quy tắc validator của Task 07C được neo vào văn bản hợp nhất hiện hành, **không dựa riêng vào Thông tư 24/2023/TT-BCA hay bản gốc Thông tư 79/2024/TT-BCA chưa cập nhật sáp nhập 2025**. Chi tiết điều khoản lưu tại [legal_reference_matrix.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/legal_reference_matrix.csv):

1. **Văn bản hợp nhất `41/VBHN-BCA` (ngày 11/09/2025):** Hợp nhất Thông tư `79/2024/TT-BCA` (15/11/2024, hiệu lực 01/01/2025) và các sửa đổi bổ sung tại Thông tư `13/2025/TT-BCA`, `51/2025/TT-BCA` (30/06/2025, hiệu lực 01/07/2025), cùng **Thông tư `81/2024/TT-BCA` / `QCVN 08:2024/BCA`**.
2. **Điều 37 (Cấu trúc, màu sắc, sê-ri và nhóm số hiện hành):**
   - **Dải số thứ tự 5 chữ số:** từ `000.01` đến `999.99` (loại `000.00`).
   - **Tập 11 chữ cái biển xanh** (Điều 37 khoản 5 điểm a, b): `A, B, C, D, E, F, G, H, K, L, M`. Ô tô nền xanh dùng 1 chữ cái; mô tô nền xanh dùng `1 chữ cái (trong 11) + 1 chữ số tự nhiên từ 1 đến 9` (không dùng số `0`).
   - **Tập 20 chữ cái chuẩn nền trắng & nền vàng** (Điều 37 khoản 5 điểm c, d/đ): `A, B, C, D, E, F, G, H, K, L, M, N, P, S, T, U, V, X, Y, Z` (**loại trừ 6 chữ cái: `I, J, O, Q, R, W`**).
     - Ô tô nền trắng & nền vàng: `NN` + `1 chữ cái (trong 20)` + `5 chữ số (000.01..999.99)`.
     - Mô tô nền trắng cấp mới theo 79/2024 / 41/VBHN-BCA: `NN` + **`2 chữ cái (từ tập 20)`** + `5 chữ số (000.01..999.99)` — **xác minh trực tiếp tính hợp pháp của mẫu `S036` (`20-AK 025.57` → `20AK-025.57`)**.
   - **4 sê-ri riêng hiện hành** (Điều 37 khoản 5 điểm đ): **`CD`** (xe máy chuyên dùng), **`KT`** (xe doanh nghiệp quân đội), **`RM`** (rơmoóc, sơ mi rơmoóc), **`HC`** (ô tô phạm vi hoạt động hạn chế, xe chở người/hàng 4 bánh gắn động cơ).
   - **Biển xe nước ngoài** (Điều 37 khoản 6): `NG`, `QT`, `CV`, `NN` — có cấu trúc riêng (mã quốc gia 3 số + ký hiệu + 2 số), nằm ngoài phạm vi biển dân sự trong nước của Task 07C.
3. **Điều 39 (Điều khoản chuyển tiếp):**
   - **Khoản 1:** Biển 5 số đã đăng ký trước 01/01/2025 (không thuộc 9 ký hiệu ngoại lệ) được mặc định là **biển số định danh** của chủ xe và tiếp tục lưu hành — đây là căn cứ pháp lý của các biển mô tô 5 số dạng `1 chữ cái (trong 20) + 1 chữ số (1..9)` như `59X3-080.50`, `59S2-920.06`, `59K2-894.26`, `77E1-264.54`, `20B1-267.35`.
   - **Khoản 1 & Khoản 3:** Xe đã đăng ký **biển 3 số, biển 4 số** và biển 5 số mang **9 ký hiệu chuyển tiếp (`MK`, `TĐ`, `LD`, `DA`, `MĐ`, `R`, `CT`, `LB`, `CD`)** trước ngày Thông tư có hiệu lực **tiếp tục được phép tham gia giao thông**, không mặc định là biển số định danh và chỉ đổi khi có nhu cầu hoặc làm thủ tục cấp đổi/cấp lại/sang tên.
4. **Phụ lục số 02 sau sắp xếp, hợp nhất 2025 (`51/2025/TT-BCA` hiệu lực `01/07/2025`):**
   - Toàn quốc gồm **34 tỉnh/thành phố trực thuộc Trung ương** + **Cục Cảnh sát giao thông (`80`)** = **81 mã địa phương hợp lệ** (chi tiết đầy đủ 100 mã `00..99` tại [province_code_reference.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/province_code_reference.csv)).
   - Các địa phương hợp nhất giữ toàn bộ đầu số cũ của các tỉnh thành phần (ví dụ: Thái Nguyên `20, 97`; TP.HCM `41, 50–59, 61, 72`; Hải Phòng `15, 16, 34`; Phú Thọ `19, 28, 88`; Ninh Bình `18, 35, 90`; Đồng Nai `39, 60, 93`; Lâm Đồng `48, 49, 86`; Gia Lai `77, 81`; Vĩnh Long `64, 71, 84`; Cần Thơ `65, 83, 95`; Huế `75`).
   - **19 mã KHÔNG hợp lệ** phải bị từ chối: `00..10` (11 mã ngoài phạm vi, trực tiếp chặn `00A-123.45` và `10A-123.45`) và **8 mã kho dự trữ chưa cấp** (`13, 42, 44, 45, 46, 87, 91, 96`).

---

## 2. Kết quả đối chiếu Ground Truth Task 07A & OCR Task 05/06B/06C

### A. Toàn bộ 13 mẫu `VERIFIED` (10 biển số vật lý duy nhất)

| Biển vật lý chuẩn hóa | Các mẫu `VERIFIED` | Số lần xuất hiện | Layout | Phân loại đề xuất (Task 07B) | Mã tỉnh 2025 | Hành vi `app.py` hiện tại |
|---|---|---:|---|---|---|---|
| `20A-155.46` | `S035` | 1 | `ONE_LINE` | `CURRENT_STANDARD` (ô tô 5 số, vàng) | `20` (Thái Nguyên) | ACCEPT |
| `51A-175.56` | `S037` | 1 | `ONE_LINE` | `CURRENT_STANDARD` (ô tô 5 số, trắng) | `51` (TP.HCM) | ACCEPT |
| `59K2-894.26` | `S002` | 1 | `TWO_LINE` | `CURRENT_STANDARD` (mô tô 5 số định danh Đ39 K1 / Đ37 K5 b) | `59` (TP.HCM) | ACCEPT |
| `59X3-080.50` | `S014`, `S032` | 2 | `TWO_LINE` | `CURRENT_STANDARD` (mô tô 5 số định danh Đ39 K1) | `59` (TP.HCM) | ACCEPT |
| `77E1-264.54` | `S015`, `S031` | 2 | `TWO_LINE` | `CURRENT_STANDARD` (mô tô 5 số định danh Đ39 K1) | `77` (Gia Lai — Bình Định cũ) | ACCEPT |
| `59S2-920.06` | `S016` | 1 | `TWO_LINE` | `CURRENT_STANDARD` (mô tô 5 số định danh Đ39 K1) | `59` (TP.HCM) | ACCEPT |
| `59X3-280.30` | `S018`, `S033` | 2 | `TWO_LINE` | `CURRENT_STANDARD` (mô tô 5 số định danh Đ39 K1) | `59` (TP.HCM) | ACCEPT |
| `59S2-114.42` | `S019` | 1 | `TWO_LINE` | `CURRENT_STANDARD` (mô tô 5 số định danh Đ39 K1) | `59` (TP.HCM) | ACCEPT |
| `20B1-267.35` | `S034` | 1 | `TWO_LINE` | `CURRENT_STANDARD` (mô tô 5 số định danh Đ39 K1) | `20` (Thái Nguyên) | ACCEPT |
| **`20AK-025.57`** | **`S036`** | 1 | `TWO_LINE` | **`CURRENT_STANDARD` (mô tô 2 chữ cái Đ37 K5 c)** | `20` (Thái Nguyên) | **FALSE REJECT (`UNKNOWN`)** |

- **Tổng kết tập VERIFIED:** `13` ảnh crop (`2` ảnh 1 dòng + `11` ảnh 2 dòng), `10` biển vật lý duy nhất (`3` biển xuất hiện 2 lần giữa `test_traffic.mp4` và ảnh 4K `sample.jpg`).
- **Riêng `S036` (`20-AK 025.57`):** Raw text `20-AK 025.57` phải được lưu tách biệt không xóa dấu vết; về pháp lý hoàn toàn khớp Điều 37 khoản 5 điểm c (`A` và `K` đều thuộc tập 20 chữ cái chuẩn). Lưu ý từ Task 06C: ngoài lỗi validator, OCR crop trên `S036` hiện vẫn còn lỗi đọc raw (`0-AK J 25.57`) — việc cải thiện tách 2 dòng OCR thuộc bước sau, Task 07C chỉ sửa validator/normalization đúng phạm vi.
- **27 mẫu còn lại (`9 UNVERIFIED + 18 UNREADABLE`):** Tuyệt đối không đưa vào tập positive; dùng `S001` (Tiny Crop Gate), `S020/S030` (false positive), `S024` (`60-89 787.36`), `S038` (cắt cụt) làm negative/regression cases.

### B. Nhóm B (Biển 3 số / 4 số) và Nhóm C (Sê-ri đặc thù)

Chi tiết phân tích từng mã sê-ri đặc thù lưu tại [special_series_matrix.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/special_series_matrix.csv):

- **Biển 3 số / 4 số (`NO_IMAGE_GROUND_TRUTH`):** Thuộc `LEGACY_TRANSITIONAL` (Điều 39 khoản 3). Không loại bỏ khỏi hệ thống, nhưng **cấm tuyệt đối** tự chuyển 4 số → 5 số hay dịch ranh giới (`59X1-1234` → `59X-112.34`). Trong luồng **OCR tự động**, mặc định không auto-promote thành `format_valid` nếu thiếu ranh giới phân tách rõ ràng hoặc có dấu chấm `NNN.NN` (để chặn rủi ro biển 5 số rớt 1 chữ số gây false accept); trong luồng **tra cứu DB / nhập liệu**, bảo toàn nguyên dạng `59X1-1234`, `29A-1234`, `29H-123`.
- **10 sê-ri đặc thù bắt buộc (`LD, DA, MĐ/MD, R, CT, LB, CD, RM, HC, KT`) + bổ sung đủ bộ Điều 39 (`MK, TĐ/TD`):**
  - `RM` (`Điều 37 K5 đ`): rơmoóc/sơ mi rơmoóc, chữ `R` không thuộc 20 chữ cái dân sự → **tuyệt đối không nhầm với sê-ri mô tô**; từ chối nếu `vehicle_type == "motorcycle"`.
  - `CD`, `KT`, `HC` (`Điều 37 K5 đ`): xếp `SPECIAL_SERIES`, phải kiểm tra ưu tiên trước luật mô tô 2 chữ cái (vì các chữ cái đều nằm trong tập 20 chữ cái) kết hợp `vehicle_type` khi có.
  - `LD`, `DA`, `MĐ/MD`, `R`, `CT`, `LB`, `MK`, `TĐ/TD` (`Điều 39 K1, K3`): xếp `LEGACY_TRANSITIONAL` (ghi chú riêng OCR ASCII fold `MĐ→MD`, `TĐ→TD` do whitelist Tesseract chỉ có ASCII).
  - **Chuỗi chưa đầy đủ (`29MD1`, `51LD`, `51RM`):** Bắt buộc trả **`INVALID`** (`reason_code = incomplete_serial_number`), không bao giờ xác nhận là biển hoàn chỉnh.

---

## 3. Kết quả kiểm toán Source Code hiện tại (`app.py`, `templates/index.html`, `tests/`)

Chi tiết toàn bộ 10 điểm gọi lưu tại [compatibility_impact.md](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/compatibility_impact.md). Các phát hiện trực tiếp từ source code:

1. **Ba hàm validator hiện tại (`app.py:641-649`, `1392-1406`) bị tách rời và thiếu đồng nhất:**
   - `normalize_plate()` và `_is_valid_plate_format()` đều xóa sạch dấu phân cách trước khi khớp `r"(\d{2}[A-Z]\d?)(\d{5})"` → gây trực tiếp 4 lỗi: (i) loại sai `20AK-025.57` (`S036`), (ii) **bóp méo `59X1-1234` → `59X-112.34`**, (iii) chấp nhận mã tỉnh ảo `00A-123.45` / `10A-123.45`, (iv) cho phép chữ cái cấm `I, O, Q, W, J, R` ở sê-ri dân sự và số thứ tự `000.00`.
   - `_normalize_ocr_text()` chỉ đếm độ dài `8` hoặc `9` mà không kiểm tra loại ký tự (biến `"ABCDEFGH"` thành `"ABC-DEF.GH"`).
2. **Tác động tới API & DB:**
   - `record_violation()` (`app.py:737-739`) và `get_violations_for_plate()` (`app.py:822, 837`) phụ thuộc trực tiếp vào `normalize_plate()` + `_is_valid_plate_format()`. Không cần thay đổi DB schema SQLite — mọi trường phân loại đa trạng thái mới lưu an toàn trong cột JSON `raw_metadata`.
   - **Phát hiện thực tế về Admin API:** `POST /api/admin/violations/<id>/review` (`app.py:4550-4570`) hiện **chỉ đổi trạng thái `status`** (`verified`/`rejected`/`pending`), **chưa có API sửa biển số của Admin** trong codebase hiện tại.
   - `templates/index.html` và `182` unit tests hiện tại phụ thuộc vào khóa `validation_status == "format_valid" | "unverified"` và chữ ký boolean của `_is_valid_plate_format()`.

---

## 4. Đề xuất kỹ thuật: Kiến trúc Validator & Chiến lược Chuẩn hóa (Task 07C)

Toàn bộ đặc tả máy đọc được lưu tại [validator_policy.json](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/validator_policy.json) và 49 test cases tại [validator_test_matrix.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/validator_test_matrix.csv):

1. **Phân loại 5 trạng thái tường minh:** `CURRENT_STANDARD`, `LEGACY_TRANSITIONAL`, `SPECIAL_SERIES`, `UNVERIFIED`, `INVALID` — tách bạch hoàn toàn 5 chiều kiểm tra: (i) cú pháp (`is_syntax_valid`), (ii) mã địa phương 2025 (`is_province_valid`), (iii) sê-ri theo loại xe (`is_series_valid_for_vehicle`), (iv) hiện hành vs chuyển tiếp (`classification`), và (v) độ tin cậy OCR (`confidence` & `is_ocr_confidence_sufficient`). Không bao giờ đánh đồng "khớp regex" với `VERIFIED` (`ground_truth_status` của kết quả AI luôn là `AI_UNVERIFIED_CANDIDATE`).
2. **7 bất biến chống biến đổi sai chuỗi (Anti-Corruption Invariants):**
   - Phân tách ranh giới cấu trúc **trước** khi loại bỏ ký tự trình bày thừa.
   - Lưu `raw_text` riêng biệt, bất biến.
   - **Cấm** tự đổi `O↔0`, `I↔1`, `S↔5`, `B↔8` chỉ để khớp regex.
   - **Cấm** dịch chuyển ranh giới sê-ri/nhóm số (triệt tiêu tuyệt đối lỗi `59X1-1234` → `59X-112.34`).
   - **Cấm** đổi biển 3/4 số thành 5 số hoặc tự thêm dấu/số thiếu.
   - Chuỗi nhập nhằng nhiều cách phân tách (ví dụ `"59X11234"` không dấu phân cách và không rõ `vehicle_type`) → bắt buộc trả **`UNVERIFIED`** (`normalized_candidate="UNKNOWN"`, `reason_code="ambiguous_series_serial_boundary"`).
3. **Tương thích ngược (Zero Breaking Change):**
   - Triển khai lõi mới tại `source/plate_validator.py`; giữ 3 hàm cũ trong `app.py` làm wrapper mỏng và mở rộng JSON/metadata theo kiểu cộng thêm (additive).

---

## 5. Các điểm chưa xác minh (`LEGAL_UNVERIFIED` / `NO_IMAGE_GROUND_TRUTH`)

1. **`LEGAL_UNVERIFIED` (chi tiết bản vẽ QCVN 08:2024/BCA):** Chưa trích xuất nguyên văn từng bảng mẫu phụ lục của QCVN 08:2024/BCA cho các biến thể số phụ hiếm gặp của sê-ri đặc thù (ngoài `MĐ1..MĐ9` lịch sử) và một số mẫu biển 3 số trước năm 2010 → **không tự suy đoán mở rộng** trong Task 07C.
2. **Biển số xe nước ngoài (`NG`, `QT`, `CV`, `NN` — Điều 37 khoản 6):** Đã xác minh cơ sở pháp lý nhưng chưa có ảnh Ground Truth và chưa có quyết định nghiệp vụ có đưa vào phạm vi đồ án hay không → đánh dấu ngoài phạm vi mặc định của Task 07C.
3. **Thiếu ảnh Ground Truth (`NO_IMAGE_GROUND_TRUTH`):** Biển 3 số, biển 4 số (`29A-1234`, `59X1-1234`) và toàn bộ 10 sê-ri đặc thù (`LD, DA, MĐ, R, CT, LB, CD, RM, HC, KT`) hiện chỉ có test logic theo quy định pháp lý, chưa có ảnh thực tế trong workspace (đã gắn nhãn tường minh `NO_IMAGE_GROUND_TRUTH` trong `validator_test_matrix.csv`, không trộn với 13 mẫu `VERIFIED`).

---

## 6. Xác minh toàn vẹn READ-ONLY (SHA-256)

Chi tiết đầy đủ tại [sha256_verification.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/sha256_verification.txt):
- Đã kiểm tra trước và sau **35/35 file được bảo vệ** (`app.py`, toàn bộ `source/*.py`, toàn bộ `tests/*.py`, `data/traffic_evidence.db`, `models/yoloA..D/best.pt`, `requirements.txt`).
- Kết quả: **`35/35 UNCHANGED (MATCH)`** — tuyệt đối không có thay đổi nào lên source code hay dữ liệu production.

---

## 7. Đề xuất kế hoạch triển khai cụ thể cho Task 07C (Chờ phê duyệt)

### Danh sách file & hàm dự kiến tạo/sửa ở Task 07C
1. **Tạo mới `source/plate_validator.py`:**
   - Bảng dữ liệu có phiên bản/ngày hiệu lực (`PROVINCE_CODES_2025`, `CIVILIAN_20_LETTERS`, `BLUE_11_LETTERS`, `CURRENT_SPECIAL_SERIES`, `TRANSITIONAL_5DIGIT_SERIES`).
   - Dataclass `PlateValidationResult` (đầy đủ 12 trường theo `validator_policy.json`).
   - Hàm `parse_plate_structure()` (bảo toàn biên phân tách, chặn dịch biên) và `validate_vietnamese_plate(raw_text, *, vehicle_type=None, channel="ocr", ocr_confidence=None)`.
2. **Cập nhật hẹp trong `app.py` (không đổi kiến trúc/UI/DB schema):**
   - `normalize_plate()` (`L641-649`) → ủy quyền sang `validate_vietnamese_plate(..., channel="lookup")`.
   - `_normalize_ocr_text()` (`L1392-1398`) & `_is_valid_plate_format()` (`L1401-1406`) → ủy quyền sang `source/plate_validator.py`.
   - `_select_best_ocr_attempt()`, `ocr_plate_details()`, `resolve_violation_plate_from_crops()` → truyền tùy chọn `vehicle_type`, lưu thêm `plate_classification` / `plate_reason_code` / `province_code` (giữ nguyên `validation_status="format_valid"|"unverified"`).
   - `record_violation()` (`L737-739`) & `plate_ocr_test()` (`L4254-4266`) → đồng bộ dùng validator mới và ghi thêm metadata phân loại vào JSON.
3. **Tạo mới `tests/test_plate_validator.py`:**
   - Hiện thực hóa đầy đủ **49 test cases** từ [validator_test_matrix.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07b_validator_policy/validator_test_matrix.csv) (positive 13 mẫu `VERIFIED` gồm `S036`, mã tỉnh sau sáp nhập 2025, sê-ri đặc thù đầy đủ & thiếu số, biển 3/4 số chống biến đổi `59X1-1234`, mã tỉnh cấm `00/10/13/87`, chữ cái cấm `I/O/Q/W/J`, `000.00`, `RM` trên `motorcycle`, chuỗi nhập nhằng `59X11234`).

### Các kiểm thử bắt buộc trước khi nghiệm thu Task 07C
1. `pytest` / `unittest` pass **100%** bộ test mới `tests/test_plate_validator.py` (`49/49` cases).
2. Full regression suite hiện có pass **100%** (`182/182` + test mới, `0` lỗi, `0` breaking change API/UI).
3. Chạy kiểm chứng tích hợp trên DB tạm cô lập với các mẫu trọng điểm (`S035, S034, S014, S037, S036, S002, S001`) xác nhận **`0` false accept / `0` biến đổi sai chuỗi**, Tiny Crop Gate giữ nguyên `0` Tesseract calls trên `S001`, và DB production + checkpoints giữ nguyên SHA-256.

> **Đã dừng sau khi hoàn tất Task 07B (READ-ONLY)** — chờ phê duyệt của bạn để triển khai Task 07C.
