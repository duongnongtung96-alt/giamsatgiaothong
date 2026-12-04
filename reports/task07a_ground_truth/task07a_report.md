# BÁO CÁO TASK 07A – VIETNAMESE LICENSE PLATE GROUND TRUTH INVENTORY

- **Ngày thực hiện:** 2026-11-23
- **Chế độ thực thi:** **READ-ONLY** (không chỉnh sửa `app.py`, `source/`, `tests/`, checkpoint `models/yoloA..D/best.pt`, hay `data/traffic_evidence.db`)
- **Trạng thái nghiệm thu gần nhất trước Task 07A:** Task 06C PASS (`182/182` regression tests)
- **Kết luận Task 07A:** **PASS** (đủ bằng chứng, phân tách rạch ròi `VERIFIED` / `UNVERIFIED` / `UNREADABLE`, không đoán ký tự, không sao chép OCR thành ground truth, 12/12 file được bảo vệ giữ nguyên SHA-256).

---

## 1. Phạm vi rà soát dữ liệu trong workspace

Đã kiểm kê trực tiếp toàn bộ thư mục chứa dữ liệu biển số và media trong workspace:

| Thư mục / Nguồn kiểm tra | Kết quả kiểm kê | Ghi chú |
|---|---|---|
| `reports/task05_ocr_diagnostic/samples/` (`S001..S038`) | **38 mẫu crop thực tế** (từ 5 video + ảnh upload) | Đã kiểm tra trực quan từng ảnh gốc `*_plate_orig.png`. |
| `uploads/` | 22 file ảnh, rút gọn theo SHA-256 còn **10 ảnh duy nhất** | 6 ảnh đã có trong `S029..S038`; `Pasted Image 2.jpe` trùng byte 100% với `S037` (`51A-175.56`); `geometry_preview.jpg` là frame từ `giao_thong_nga_tu.mp4` (`S002`); bổ sung **2 ảnh duy nhất mới** vào kiểm kê là `S039` (`bien_so_xe.jpg`) và `S040` (`24dd2d21...jpg`). |
| `datasets/test_videos/` | 5 video test (`cctv_6s_h264.mp4`, `giao_thong_nga_tu.mp4`, `Download.mp4`, `test_traffic.mp4`, `videoTest (1).mp4`) | Nguồn trích xuất của `S001..S028`. |
| `reports/task05_ocr_diagnostic/`, `reports/task06_ocr_fix/`, `reports/task06b_ocr_integration/`, `reports/task06c_ocr_crop_fix/` | Kết quả baseline OCR và production integration trước đó | Chỉ dùng để đối chiếu cột `previous_ocr_result` / `previous_validator_result`, **tuyệt đối không dùng làm ground truth**. |
| `results/`, `static/`, `data/` | `results/` chứa 1.181 ảnh debug/acceptance tái sử dụng cùng 5 video và các ảnh trong `uploads/`; `static/` và `data/` không có ảnh biển số độc lập | Không có mẫu biển số mới ngoài 40 mẫu đã kiểm kê. |

> **Tổng số mẫu được kiểm kê đầy đủ:** **40 mẫu** (`S001..S038` từ tập Task 05 + `S039..S040` bổ sung từ `uploads/`).
> Chi tiết từng mẫu lưu tại [ground_truth_inventory.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07a_ground_truth/ground_truth_inventory.csv) và ảnh tổng hợp đối chiếu trực quan tại [contact_sheet_samples.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07a_ground_truth/contact_sheet_samples.png).

---

## 2. Thống kê chất lượng dữ liệu (Data Quality Summary)

Chi tiết máy đọc được lưu tại [data_quality_summary.json](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07a_ground_truth/data_quality_summary.json):

| Chỉ số | Giá trị | Ghi chú |
|---|---|---|
| **Tổng số mẫu kiểm kê** | **40** | `38` mẫu Task 05 (`S001..S038`) + `2` ảnh upload duy nhất bổ sung (`S039..S040`) |
| **Số mẫu `VERIFIED` (rõ 100% từng ký tự)** | **13** | Tương ứng **10 biển số vật lý duy nhất** (`S031/S032/S033` từ ảnh 4K `sample.jpg` là cùng 3 xe vật lý với `S015/S014/S018` trong `test_traffic.mp4`) |
| **Số mẫu `UNVERIFIED` (đọc được một phần, còn ký tự nghi ngờ)** | **9** | `S017, S021, S022, S023, S024, S025, S028, S038, S039` — tách riêng vào `unverified_samples.csv` |
| **Số mẫu `UNREADABLE` (không thể đọc bằng mắt)** | **18** | Gồm **15 crop quá nhỏ `< 28×12`** + **2 false positive của YOLO-C** (`S020`, `S030`) + **1 mờ nhòe nặng** (`S029`) |
| **Phân bố bố cục trên toàn bộ 40 mẫu** | `ONE_LINE`: **3** · `TWO_LINE`: **30** · `UNKNOWN`: **7** | `UNKNOWN` gồm 2 false positive không phải biển số (`S020`, `S030`) và 5 micro-crop mất hoàn toàn cấu trúc (`S005, S007, S010, S013, S027`) |
| **Phân bố bố cục trên 13 mẫu `VERIFIED`** | `ONE_LINE`: **2** · `TWO_LINE`: **11** | `ONE_LINE`: `S035` (`20A-155.46`), `S037` (`51A-175.56`); `TWO_LINE`: 11 mẫu xe máy |
| **Số mẫu nhỏ dưới ngưỡng `28×12`** | **15** | `S001, S003..S013, S026, S027, S040` |
| **Số mẫu dùng được cho kiểm thử Validator (Task 07B)** | **13 mẫu `VERIFIED`** (**10 biển số duy nhất**) | Tuyệt đối không trộn `UNVERIFIED`/`UNREADABLE` vào tập verified |

---

## 3. Danh sách 13 mẫu Ground Truth đã xác minh (`VERIFIED`)

Mọi nhãn dưới đây được xác nhận bằng **kiểm tra trực quan trực tiếp từng ảnh crop gốc**, không sao chép từ OCR:

| Sample ID | Nguồn | Kích thước gốc (`W×H`) | Layout | Biển số vật lý trên ảnh | Ground Truth chuẩn hóa | Hành vi Validator hiện tại (`app.py`) |
|---|---|---:|---|---|---|---|
| `S002` | `giao_thong_nga_tu.mp4` | `48×38` | `TWO_LINE` | `59-K2 / 894.26` | **`59K2-894.26`** | ACCEPT (`59K2-894.26`) |
| `S014` | `test_traffic.mp4` | `76×51` | `TWO_LINE` | `59-X3 / 080.50` | **`59X3-080.50`** | ACCEPT (`59X3-080.50`) |
| `S015` | `test_traffic.mp4` | `121×80` | `TWO_LINE` | `77-E1 / 264.54` | **`77E1-264.54`** | ACCEPT (`77E1-264.54`) |
| `S016` | `test_traffic.mp4` | `53×44` | `TWO_LINE` | `59-S2 / 920.06` | **`59S2-920.06`** | ACCEPT (`59S2-920.06`) |
| `S018` | `test_traffic.mp4` | `99×82` | `TWO_LINE` | `59-X3 / 280.30` | **`59X3-280.30`** | ACCEPT (`59X3-280.30`) |
| `S019` | `test_traffic.mp4` | `64×52` | `TWO_LINE` | `59-S2 / 114.42` | **`59S2-114.42`** | ACCEPT (`59S2-114.42`) |
| `S031` | `sample.jpg` (4K, cùng xe `S015`) | `133×96` | `TWO_LINE` | `77-E1 / 264.54` | **`77E1-264.54`** | ACCEPT (`77E1-264.54`) |
| `S032` | `sample.jpg` (4K, cùng xe `S014`) | `105×76` | `TWO_LINE` | `59-X3 / 080.50` | **`59X3-080.50`** | ACCEPT (`59X3-080.50`) |
| `S033` | `sample.jpg` (4K, cùng xe `S018`) | `101×89` | `TWO_LINE` | `59-X3 / 280.30` | **`59X3-280.30`** | ACCEPT (`59X3-280.30`) |
| `S034` | `20182c69...jpg` | `294×229` | `TWO_LINE` | `20-B1 / 267.35` | **`20B1-267.35`** | ACCEPT (`20B1-267.35`) |
| `S035` | `Biển số Việt Nam...png` | `762×248` | `ONE_LINE` | `20A-155.46` | **`20A-155.46`** | ACCEPT (`20A-155.46`) |
| `S036` | `cf8be19d...jpg` | `303×245` | `TWO_LINE` | `20-AK / 025.57` | **`20AK-025.57`** | **FALSE REJECT (`UNKNOWN`)** |
| `S037` | `e971d6c6..._images.jpg` | `159×55` | `ONE_LINE` | `51A-175.56` | **`51A-175.56`** | ACCEPT (`51A-175.56`) |

### Các mẫu `UNVERIFIED` (9 mẫu — tách riêng trong `unverified_samples.csv`, KHÔNG trộn vào verified)

- `S017` (`73×63`): nghiêng nặng, chỉ thấy `64-?1 / 248.2?` (nghi ngờ vị trí 3 và 9).
- `S021` (`37×40`): bị tay/cánh tay người điều khiển che ~70% biển số.
- `S022` (`56×42`): đọc được `59-X3 / 023.?2`, vị trí 8 mờ giữa `6` và `8` — không đoán.
- `S023` (`56×45`): nghiêng nặng `65-L1 / ?29.9?`, nghi ngờ vị trí 5 (`5`/`6`) và 9 (`5`/`4`).
- `S024` (`54×48`): nhìn trực quan là `60-?9 / 787.36`, vị trí 3 mờ rất khó phân biệt chắc chắn `B` hay `8` (OCR Task 05 từng đọc `60-89 78736`) — giữ nghiêm `UNVERIFIED`.
- `S025` (`68×59`): mực biển số phai nặng (`5?S? / 811?`), có thể là biển 4 số cũ nhưng nhiều vị trí mất nét.
- `S028` (`28×23`): phân giải thấp, mờ (`93-R? / 007.0?`, nghi ngờ vị trí 3–4 và vị trí 9).
- `S038` (`69×65`): YOLO-C cắt cụt nửa phải biển số trên `plate_ocr_temp.png`, chỉ còn `77-E? / 264.??`.
- `S039` (`41×32`, `uploads/3c4f27d7..._bien_so_xe.jpg`): dòng trên (`?7A` / `17A`) bị lóa sáng và bóng tay nắm cốp che mờ, dòng dưới `049.60` hơi nhòe tại vị trí 7 (`6`/`8`) — giữ nghiêm `UNVERIFIED`.

---

## 4. Đánh giá cài đặt Validator hiện tại trong `app.py` (READ-ONLY)

Toàn bộ logic chuẩn hóa và kiểm tra định dạng biển số hiện tập trung ở đúng **3 hàm** trong [app.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py) (không có hàm validator nào trong `source/`):

1. `normalize_plate(plate: str | None) -> str` ([app.py:641-649](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py#L641-L649)):
   - Xóa mọi ký tự không phải `[A-Z0-9]`, viết hoa, khớp regex `r"(\d{2}[A-Z]\d?)(\d{5})"`.
   - Nếu khớp trả về `f"{prefix}-{suffix[:3]}.{suffix[3:]}"`, ngược lại trả `"UNKNOWN"`.
   - Được gọi tại các điểm lưu/tra cứu DB (`app.py:344, 362, 737, 822, 837`).
2. `_normalize_ocr_text(raw: str) -> str` ([app.py:1392-1398](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py#L1392-L1398)):
   - Xóa ký tự không phải `[A-Z0-9]`, chỉ dựa vào độ dài `len == 8` → `c[:3]-c[3:6].c[6:]`, `len == 9` → `c[:4]-c[4:7].c[7:]`, các độ dài khác trả chuỗi thô không định dạng.
   - Không kiểm tra loại ký tự (ví dụ `"ABCDEFGH"` bị format thành `"ABC-DEF.GH"` rồi mới chờ `_is_valid_plate_format` loại).
3. `_is_valid_plate_format(value: str) -> bool` ([app.py:1401-1406](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py#L1401-L1406)):
   - Xóa mọi dấu `-`, `.`, khoảng trắng rồi khớp `r"\d{2}[A-Z]\d?\d{5}"`.
   - Được gọi tại `app.py:738` và `app.py:1944`.

### Các lỗi / lỗ hổng đã tái hiện bằng thực thi trực tiếp (chi tiết tại [validator_current_behavior.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07a_ground_truth/validator_current_behavior.csv))

1. **FALSE REJECT trên mẫu thực tế `VERIFIED` (`S036`):**
   - Đầu vào `"20-AK 025.57"` (biển xe máy 2 chữ cái sê-ri): `_normalize_ocr_text` trả `"20AK-025.57"`, nhưng `_is_valid_plate_format` trả **`False`** và `normalize_plate` trả **`UNKNOWN`** vì ký tự thứ 4 là `'K'` thay vì `\d`.
2. **CRITICAL FALSE ACCEPT + MISFORMAT trên biển 4 số xe máy (`59X1-1234`):**
   - Khi xóa dấu `-`, `"59X1-1234"` trở thành `"59X11234"` (dài 8 ký tự).
   - Regex `\d{2}[A-Z]\d?\d{5}` cho nhóm `\d?` rỗng và nuốt `'1'` của sê-ri `X1` vào phần 5 chữ số phía sau!
   - Cả `normalize_plate("59X1-1234")` lẫn `_normalize_ocr_text("59X1-1234")` đều **CHẤP NHẬN SAI và bóp méo thành biển ô tô `"59X-112.34"`**!
3. **FALSE ACCEPT mã địa phương không tồn tại:**
   - `"00A-123.45"` và `"10A-123.45"` đều được chấp nhận vì regex chỉ kiểm tra `\d{2}` mà chưa có bảng mã tỉnh/thành hợp lệ tại Việt Nam (`11..99`, loại trừ các mã không cấp).
4. **Chưa kiểm soát tập chữ cái sê-ri hợp lệ và nhóm biển đặc biệt:**
   - Các ký tự dễ nhầm OCR như `I`, `O` (`29I-123.45`, `29O-123.45`) đang được chấp nhận tự do; ngược lại các nhóm `51LD-123.45`, `51RM-123.45`, `29MD1-123.45`, `29A-1234` đều bị từ chối vì chưa có đặc tả quy chuẩn.

---

## 5. Ma trận định dạng biển số Việt Nam (Plate Format Matrix)

Chi tiết đầy đủ lưu tại [plate_format_matrix.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07a_ground_truth/plate_format_matrix.csv):

### A. Nhóm định dạng ĐÃ CÓ MẪU `VERIFIED` trong workspace

| Định dạng mẫu | Chuẩn hóa | Loại biển | Hành vi hiện tại | Đánh giá & Khuyến nghị |
|---|---|---|---|---|
| `20A-155.46` | `20A-155.46` | Ô tô 5 số, 1 dòng (nền vàng, `S035`) | ACCEPT | **Đã xác nhận trong workspace** — giữ nguyên hỗ trợ. |
| `51A-175.56` | `51A-175.56` | Ô tô 5 số, 1 dòng (nền trắng, `S037`) | ACCEPT | **Đã xác nhận trong workspace** — giữ nguyên hỗ trợ. |
| `59X3-080.50` / `59K2-894.26` | `59X3-080.50` / `59K2-894.26` | Xe máy 5 số, 2 dòng (`S002, S014..S019, S031..S034`) | ACCEPT | **Đã xác nhận trong workspace** — giữ nguyên hỗ trợ. |
| `20-AK 025.57` | `20AK-025.57` | Xe máy 5 số sê-ri 2 chữ cái (`S036`) | **REJECT (`UNKNOWN`)** | **Đã có ảnh `VERIFIED` thực tế (`S036`)** — ưu tiên số 1 cho Task 07B, cần đối chiếu quy định Thông tư 24/2023/TT-BCA & 79/2024/TT-BCA về tập sê-ri 2 chữ cái hợp lệ để tránh nới quá lỏng gây false accept. |

### B. Nhóm định dạng CHƯA CÓ MẪU `VERIFIED` trong workspace (cần tra cứu pháp lý / chốt chính sách ở Task 07B)

| Định dạng mẫu | Chuẩn hóa dự kiến | Loại biển | Hành vi hiện tại | Lý do cần xác minh ở Task 07B |
|---|---|---|---|---|
| `51LD-123.45` | `51LD-123.45` | Doanh nghiệp có vốn nước ngoài (`LD`) | REJECT | Chưa có ảnh trong workspace; cần xác nhận danh sách sê-ri 2 chữ cái đặc biệt (`LD, KT, DA, MK, TD, HC, CD...`) theo TT 24/2023 & 79/2024. |
| `51RM-123.45` | `51RM-123.45` | Rơ-moóc / sơ-mi rơ-moóc (`RM`) | REJECT | Chưa có ảnh trong workspace; cần xác nhận quy chuẩn `RM` / `R` trước khi whitelist. |
| `29MD1-123.45` | `29MD1-123.45` | Xe máy điện (`MD1..MD9`, dài 10 ký tự) | REJECT | Chưa có ảnh trong workspace; yêu cầu nhánh chuẩn hóa 10 ký tự (`prefix 5 + suffix 5`), cần xác nhận quy chuẩn `MD` / `MĐ`. |
| `29A-1234` | `29A-1234` | Ô tô 4 số cũ (`len=7`) | REJECT | **Cảnh báo rủi ro false-accept cao:** biển 5 số bị OCR đọc thiếu 1 chữ số trông y hệt biển 4 số nếu không có điều kiện ràng buộc chặt (dấu phân cách, không có dấu chấm `NNN.NN`, confidence cao). Cần chốt chính sách rõ ở Task 07B. |
| `59X1-1234` | `59X1-1234` | Xe máy 4 số cũ (`len=8`) | **FALSE ACCEPT → `59X-112.34`** | **Lỗi nghiêm trọng đã xác nhận trên `app.py`:** bắt buộc sửa ở Task 07B để tuyệt đối không bao giờ biến `59X1-1234` thành `59X-112.34`. |

### C. Nhóm lỗi OCR / Negative Control (phải tiếp tục từ chối)

- `60-89 787.36` (lỗi OCR gặp trên `S024` — vị trí sê-ri là chữ số thay vì chữ cái): **KEEP REJECTED** (không tự suy diễn sửa `8`→`B` trong validator).
- `00A-123.45` / `10A-123.45` (mã tỉnh không tồn tại): cần **REJECT** sau khi bổ sung bảng mã địa phương hợp lệ ở Task 07B.

---

## 6. Kiểm tra toàn vẹn READ-ONLY (SHA-256 trước và sau)

Chi tiết đầy đủ lưu tại [sha256_verification.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07a_ground_truth/sha256_verification.txt):

- **Số file được bảo vệ đã kiểm tra:** **12/12** (`app.py`, `source/track_ledger.py`, `source/vehicle_zones.py`, `source/violation_engine.py`, `source/media_analysis.py`, `source/model_config.py`, `tests/test_phase4b_pipeline.py`, `data/traffic_evidence.db`, `models/yoloA..D/best.pt`).
- **Kết quả:** **`12/12 UNCHANGED (MATCH)`** — xác nhận tuyệt đối không có thay đổi nào lên source code, test, database hay checkpoint.

---

## 7. Đề xuất kế hoạch cho Task 07B – Validator Redesign (Chờ phê duyệt)

1. **Đối chiếu quy chuẩn pháp lý chính thức** (Thông tư 24/2023/TT-BCA và Thông tư 79/2024/TT-BCA) cho:
   - Bảng mã địa phương hợp lệ (`11..99`, loại các mã chưa/không cấp).
   - Tập chữ cái sê-ri hợp lệ cho ô tô 1 chữ cái, xe máy `1 chữ cái + 1 chữ số`, xe máy `2 chữ cái` (giải quyết `S036` `20-AK 025.57`), và danh sách sê-ri đặc biệt (`LD`, `RM`, `MD1..MD9`, v.v.).
2. **Sửa dứt điểm lỗi cấu trúc của Validator:**
   - Tách rõ bước parse có cấu trúc (giữ biên dấu `-`/khoảng trắng khi có) để triệt tiêu lỗi `59X1-1234` → `59X-112.34`.
   - Thống nhất logic giữa `_normalize_ocr_text`, `_is_valid_plate_format`, và `normalize_plate` dùng chung một bộ rule chuẩn duy nhất.
3. **Chốt chính sách cho biển 4 số cũ (`29A-1234`, `59X1-1234`):**
   - Đề xuất: mặc định giữ **strict 5-digit** cho luồng OCR tự động (tránh biến biển 5 số mất 1 chữ số thành false accept), hoặc chỉ hỗ trợ 4 số khi có cấu trúc rõ ràng và không vi phạm tiêu chí `0` false accept.
4. **Xây dựng bộ unit test đầy đủ cho Task 07B** dựa trên 13 mẫu `VERIFIED` (10 biển duy nhất) + ma trận format + tập negative control (`60-89 787.36`, `00A-123.45`, `59X1-1234`, chuỗi rác).

> **Trạng thái hiện tại:** Đã hoàn tất **Task 07A (READ-ONLY)** và **DỪNG TẠI ĐÂY** theo đúng yêu cầu. Chờ xác nhận trước khi bắt đầu Task 07B.
