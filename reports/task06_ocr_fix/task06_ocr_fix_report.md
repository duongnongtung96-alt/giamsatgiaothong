# BÁO CÁO KẾT QUẢ TASK 06 – FIX TESSERACT OCR IMPLEMENTATION (ĐỢT A)
## Whitelist, OCR Result Selection và Image Preprocessing

- **Ngày hoàn thành:** 2026-11-23
- **Phạm vi thực thi (Đợt A):** Chỉ sửa 3 lỗi triển khai Tesseract OCR đã tái hiện ở Task 05 (Whitelist, Candidate Selection, Image Preprocessing + Tiny Crop Gate). Giữ nguyên Tesseract (`v5.5.3`), giữ nguyên validator biển số VN và confidence threshold (`0.55` / `0.70`), không sửa checkpoint, DB schema, UI, RBAC, AutoGeometry, tracking hay Violation Engine.
- **Kết luận cuối:** **`PASS`** *(chỉ áp dụng cho phạm vi Đợt A — chưa kết luận toàn bộ hệ thống OCR đã hoàn thiện; các định dạng biển số VN mở rộng và tách 2 dòng chuyên sâu thuộc Task 07).*

---

## 1. File và hàm đã sửa

### File đã sửa (đã sao lưu 100% SHA-256 trước khi sửa tại `.codex_backups/20261123_task06_before/`)

1. **`app.py`:**
   - `OCR_TESSERACT_WHITELIST` (`"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-."`), `OCR_MIN_PLATE_WIDTH = 28`, `OCR_MIN_PLATE_HEIGHT = 12`, `OCR_MIN_PLATE_AREA = 480`, `OCR_CONFIDENCE_FLOOR = 0.55`, `OCR_EARLY_EXIT_CONFIDENCE = 0.70`, `OCR_AMBIGUITY_CONF_MARGIN = 0.08`.
   - `estimate_plate_from_crop()` (`app.py:1359-1362`): Thu gọn padding crop hợp lý (`pad_x = min(10, max(2, 4%))`, `pad_y = min(10, max(2, 6%))`) để tránh kéo quá nhiều nền tối/chữ ngoài biển vào crop lớn (như `S035` trước đây kéo `+37 px` trên/dưới).
   - `_deskew_plate_crop()` (`app.py:1595-1641`): Đổi `BORDER_REPLICATE` sang `BORDER_CONSTANT` nền trắng `(255, 255, 255)` để góc xoay không kéo vệt đen chắn bùn tạo ký tự giả.
   - `_resize_plate_single_stage()` (`app.py:1644-1666`): Resize **1 tầng duy nhất**, giữ tỷ lệ khung hình, `INTER_CUBIC` khi phóng nhỏ (trần `4×`, không phóng kép `6×`), `INTER_AREA` khi thu gọn ảnh quá lớn (`> 640px` rộng hoặc `> 180/260px` cao), **không resize lại ảnh đã nằm trong ngưỡng kích thước tối ưu**.
   - `_trim_dark_plate_border()` (`app.py:1669-1720`): Phát hiện dải viền đen đặc (`>= 70%` pixel tối trên mép ngoài `14–18%`) để bóc khung kim loại đen/chắn bùn mà không ăn vào dòng ký tự.
   - `_add_white_ocr_margin()` (`app.py:1723-1725`): Thêm viền trắng sạch `16 px` (`BORDER_CONSTANT=255`) cho Tesseract LSTM.
   - `_ocr_variants()` (`app.py:1728-1768`): Không làm thay đổi ảnh crop gốc (`crop.copy()`), luôn giữ cả nhánh trim-border lẫn nhánh `orig_full_clahe` untrimmed fallback (để không bao giờ mất ký tự sát mép), và giữ cả nhánh không-deskew khi có deskew.
   - `_select_best_ocr_attempt()` (`app.py:1771-1851`): Tách riêng logic chọn candidate chuẩn hóa (Fix B): bảo vệ tuyệt đối `early_exit_attempt`, không để candidate `conf=0` hay confidence thấp ghi đè bằng tần suất lặp, và từ chối mơ hồ (`ambiguous_ocr_candidates`) nếu hai candidate hợp lệ khác nhau có confidence xấp xỉ nhau (`gap < 0.08`).
   - `ocr_plate_details()` (`app.py:1854-1962`): Thêm **Tiny Crop Gate** trước khi gọi Tesseract (`plate_crop_too_small`, `tesseract_calls = 0`), dùng `OCR_TESSERACT_WHITELIST` có dấu `.`, lọc bỏ token khoảng trắng rỗng khi tính `ocr_confidence`, gọi `_select_best_ocr_attempt()`.
2. **`tests/test_phase4b_pipeline.py`:**
   - Bổ sung 3 unit test mới (`test_17`, `test_18`, `test_19`), **không sửa đổi bất kỳ test cũ nào**.

---

## 2. Nguyên nhân cụ thể và cách tái hiện lỗi trước sửa

1. **Fix A – Whitelist thiếu dấu `.` & đọc confidence có token rỗng:**
   - **Nguyên nhân:** Whitelist cũ `ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-` thiếu dấu chấm `.`, trong khi biển số 5 số Việt Nam (`20A-155.46`, `51A-175.56`) đều có dấu chấm ngăn cách. Tesseract `v5.5.3` LSTM vẫn đọc đúng ký tự nhưng đánh sập **`conf = 0.0`**. Ngoài ra vòng lặp tính `conf` trước đây không bỏ qua token khoảng trắng rỗng.
   - **Tái hiện trước sửa:** `S035` (`822×322`) ra `raw='20A-15546'`, `conf=0.0` → `UNKNOWN`; `S037` (`183×71`) ra `raw='51A-17556'`, `conf=0.0` → `UNKNOWN`.
2. **Fix B – Lỗi `max()` ưu tiên `frequency` hơn `confidence` (`app.py:1754` cũ):**
   - **Nguyên nhân:** `max(attempts, key=(item["valid"], frequencies[item["normalized"]], item["confidence"]))` cho phép candidate `conf = 0.0` lặp lại 2–3 lần ghi đè candidate `conf >= 0.70` dù đã kích hoạt `early_exit = True`.
   - **Tái hiện trước sửa:** `S037` trong Task 05 có `early_exit = True` nhưng vẫn trả `ocr_confidence = None`, `ocr_reason = "below_confidence_threshold"`, `UNKNOWN`. Đã tái hiện bằng unit test `test_18` (`Case 1` và `Case 7`).
3. **Fix C – Phóng kép `6×`, phóng thừa ảnh lớn, `BORDER_REPLICATE` và thiếu Tiny Crop Gate:**
   - **Nguyên nhân:** `_ocr_variants()` phóng `3×` khi `w < 180` rồi luôn phóng tiếp `2×` (`6×` cho ảnh nhỏ; `822×322 → 1644×644` cho `S035`); `BORDER_REPLICATE` kéo viền đen tạo ký tự giả (`T`, `J`, `AJ`); không có cổng chặn crop quá nhỏ nên `S001 (11×9)` vẫn gọi `15` lần Tesseract tốn `1,904 ms`.

---

## 3. Kết quả kiểm thử Nhóm 1 – Đối chiếu trước/sau các mẫu trọng điểm Task 05

Chạy trực tiếp trên đúng các ảnh crop gốc trong `reports/task05_ocr_diagnostic/samples/` (không sửa ảnh gốc, có đối chiếu nội dung ảnh trực quan):

| Sample | Kích thước đầu vào | Nội dung thực trên ảnh | Trước sửa (Raw / Conf / Final / Time) | Sau sửa (Raw / Conf / Final / Calls / Time) | Đánh giá theo nội dung ảnh |
|---|---|---|---|---|---|
| **`S035`** | `822×322` (pad) / `762×248` (raw) | **`20A-155.46`** (biển vàng 1 dòng) | `'20A-15546'` / `0.0` / `UNKNOWN` (`below_conf`) / `3,064.4 ms` (`15` calls) | **`'20A-155.46'`** / **`0.73`** / **`20A-155.46`** (`format_valid`, `early_exit=True`) / `6` calls / **`790.6 ms`** | **ĐÚNG 100% ký tự**, giảm **74.2%** thời gian (`plate_orig` cũng ra đúng `20A-155.46`, `conf=0.56`) |
| **`S037`** | `183×71` (pad) | **`51A-175.56`** (biển trắng 1 dòng) | `'51A-17556'` / `0.0` (`early_exit=True` bị ghi đè!) / `UNKNOWN` / `1,451.7 ms` (`11` calls) | **`'51A-175.56'`** / **`0.75`** / **`51A-175.56`** (`format_valid`, `early_exit=True`) / `9` calls / **`1,082.6 ms`** | **ĐÚNG 100% ký tự**, sửa triệt để lỗi ghi đè `early_exit` |
| **`S036`** | `351×317` (pad) | **`20-AK / 025.57`** (biển 2 dòng, seri 2 chữ cái) | `'20 AK 02557'` / `0.68` / `UNKNOWN` (`invalid_vn_plate_format`) / `3,156.5 ms` | `'20-4 25.5'` / `0.885` / **`UNKNOWN`** (`invalid_vn_plate_format`) / `15` calls / `1,955.5 ms` | **Giữ nguyên `UNKNOWN` đúng phạm vi Đợt A** (chưa mở rộng validator seri 2 chữ cái; ghi nhận đưa sang Task 07 cả validator lẫn tách 2 dòng!) |
| **`S001`** | `11×9` (pad, `veh 68×142`, CCTV) | Cháy sáng trắng trơn, mất nét ký tự | `'N'` / `0.0` / `UNKNOWN` (`invalid_format`) / `1,904.2 ms` (`15` calls) | **`'UNKNOWN'`** / `0.0` / **`UNKNOWN`** (`plate_crop_too_small`) / **`0` calls** / **`0.00 ms`** | **Đạt tuyệt đối:** từ chối trung thực ngay lập tức, tiết kiệm `1,904 ms` |
| **`S014`** | `88×65` (pad, 4K `test_traffic.mp4`) | **`59-X3 / 080.50`** (biển xe máy 2 dòng nghiêng) | `'G'` / `0.01` / `UNKNOWN` (`invalid_format`) / `2,666.4 ms` (`18` calls) | **`'59-X3 08050'`** / **`0.805`** / **`59X3-080.50`** (`format_valid`, `early_exit=True`) / **`4` calls** / **`623.6 ms`** | **ĐÚNG 100% ký tự**, giảm **76.6%** thời gian |
| **`S034`** | `340×297` (pad) | **`20-B1 / 267.35`** (biển xe máy 2 dòng) | `'20-B1 26733'` (`5→3`) / `0.35` / `UNKNOWN` / `2,431.2 ms` | **`'20-B1. 267.35'`** / **`0.65`** / **`20B1-267.35`** (`format_valid`) / `15` calls / `1,915.4 ms` | **ĐÚNG 100% ký tự** (khắc phục luôn lỗi đọc nhầm `5→3`) |
| **`S002`** | `54×48` (pad, `giao_thong_nga_tu.mp4`) | **`59-K2 / 894.26`** (biển 2 dòng nghiêng `-10.78°`) | `'59-K2 89426'` / `0.18` / `UNKNOWN` (`below_conf`) / `2,798.0 ms` | `'59-K7 894.26.'` / `0.315` / **`UNKNOWN`** (`below_conf`) / `18` calls / `2,270.0 ms` | Từ chối an toàn do `conf=0.315 < 0.55` (tránh nhận sai `K2→K7`); cần tách 2 dòng ở Task 07 |

---

## 4. Kết quả kiểm thử Nhóm 2 – Đối chiếu toàn bộ 38 mẫu baseline Task 05

Chi tiết từng mẫu trong `reports/task06_ocr_fix/ocr_before_after.csv` và `task06_ocr_fix_report.json`:

| Chỉ số trên cùng 38 mẫu Task 05 | Trước sửa (Task 05) | Sau sửa (Task 06 Đợt A) | Thay đổi |
|---|---:|---:|---|
| Tổng số mẫu | 38 | 38 | — |
| Số mẫu có raw OCR | 35 | 23 | `-12` (do 14 mẫu tiny crop bị chặn đúng trước Tesseract) |
| **Số mẫu validator chấp nhận (`format_valid`, trusted)** | **0** | **4** (`S014`, `S034`, `S035`, `S037`) | **`+4` (4/4 đã kiểm chứng trực quan đúng 100% ký tự!)** |
| Số mẫu `UNKNOWN` | 38 | 34 | `-4` |
| — Trong đó: `plate_crop_too_small` | 0 | **14** | Chặn sạch 14/14 mẫu Nhóm F với `0` lệnh Tesseract |
| — Trong đó: `invalid_vn_plate_format` | 31 | 17 | Giảm nhờ chặn sớm tiny crop & cải thiện đọc |
| — Trong đó: `below_confidence_threshold` | 4 | 2 | Giảm từ `4 → 2` |
| — Trong đó: `empty_ocr_output` | 3 | 1 | — |
| **Số mẫu trước đây được chấp nhận nay bị từ chối** | — | **0** | **Không có regression** |
| **Số mẫu trước đây `UNKNOWN` nay có kết quả** | — | **4** (`S014`, `S034`, `S035`, `S037`) | **0 ca nhận dạng sai** |

> *Ghi chú trung thực:* Do chưa có tập ground truth gắn nhãn độc lập cho toàn bộ 38 mẫu, báo cáo không tuyên bố số % Exact Match Accuracy tổng quát; tuy nhiên 4/4 mẫu mới được chấp nhận (`S014`, `S034`, `S035`, `S037`) đều đã được kiểm chứng trực tiếp đối chiếu từng ký tự với ảnh gốc.

---

## 5. Kiểm tra hiệu năng trước/sau (Mục 9)

| Phân loại kích thước crop (38 mẫu) | Thời gian TB Trước (ms) | Thời gian TB Sau (ms) | Mức cải thiện |
|---|---:|---:|---|
| **Toàn bộ 38 mẫu** | **`2,180.80 ms`** (`15.29` calls) | **`1,234.57 ms`** (`9.11` calls) | **`-43.4%`** |
| Crop lớn (`w >= 100 px`) | `2,502.08 ms` | `1,708.73 ms` | **`-31.7%`** (nhờ `early_exit` & bỏ phóng thừa) |
| Crop nhỏ đọc được (`28 <= w < 100 px`) | `2,192.95 ms` | `2,102.34 ms` | `-4.1%` (riêng `S014`: `2,666 → 624 ms`) |
| **Tiny crop không đủ thông tin (14 mẫu)** | **`1,961.26 ms`** (`15` calls) | **`0.00 ms`** (`0` calls) | **`-100%`** (chặn tức thì) |

---

## 6. Kiểm thử Nhóm 3 – Unit & Full Regression Test

- **Test đã chạy:**
  - `py_compile app.py tests/test_phase4b_pipeline.py` — exit code `0`.
  - Lệnh full regression chính thức: `.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v`
  - **Kết quả:** **`Ran 181 tests in 10.386s — OK`** (`181/181 PASS`, `0 FAIL`, `0 ERROR`, `0 SKIP`, exit code `0`).
  - Log đầy đủ lưu tại `reports/task06_ocr_fix/ocr_regression_results.txt`.
  - Bao gồm 3 test mới trong `tests/test_phase4b_pipeline.py` (`test_17` whitelist + normalization + blank-token conf; `test_18` 7 kịch bản selection gồm tái hiện chính xác S037, cạnh tranh `conf=0`, 2 candidate mơ hồ, lặp nhiều lần conf thấp, valid vs invalid, tất cả conf thấp, bảo vệ `early_exit`; `test_19` tiny crop gate, single-stage resize, white margin, bất biến ảnh gốc).
- **Test chưa chạy:** 5 script CLI độc lập trong `tests/integration_three_models/` không phải `unittest` case; không chạy lại full video pipeline vì tracking/Violation Engine không thay đổi (SHA-256 `source/*.py` giữ nguyên).

---

## 7. Đánh giá biển số hai dòng & Những vấn đề còn tồn tại (chuyển sang Task 07)

1. **Biển số 2 dòng chưa có tách dòng chuyên biệt:** Trên 16 mẫu Nhóm E + 4 mẫu Nhóm C, mới đạt `2` mẫu đọc chính xác hoàn toàn (`S014` `59X3-080.50`, `S034` `20B1-267.35`). Các mẫu 2 dòng nghiêng/nhỏ (`S002`, `S015`, `S018`, `S024`) và `S036` (`20-AK / 025.57` có độ tương phản chữ xám nhạt) vẫn bị nhầm hoặc mất ký tự khi đưa nguyên 2 dòng vào 1 lượt PSM 6 → cần triển khai tách dòng theo horizontal projection profile trong **Task 07**.
2. **Định dạng biển số VN chưa mở rộng (cố ý giữ nguyên trong Đợt A):**
   - Biển seri 2 chữ cái (`20-AK 025.57` như `S036`, `51LD-123.45`, `51RM-123.45`, `29MD1-123.45`).
   - Biển 4 số cũ (`29A-1234`, `59X1-1234`).
3. **Quan sát tinh chỉnh `_trim_dark_plate_border()` trên crop sát mép (`S037_after_var0.png`):**
   - Trên `S037` (`183×71`), bước trim mép trái ở `var0` hơi chạm vào cạnh trái số `5`; nhánh fallback `orig_full_clahe` (untrimmed) đã cứu sạch và đạt `51A-175.56` (`conf=0.75`, `early_exit=True`). Ở Task 07 có thể tinh chỉnh ngưỡng trim ngang hoặc ưu tiên thử `orig_full_clahe` sớm hơn để `S037` đạt `early_exit` ngay ở 1–2 lệnh đầu.
4. **YOLO-C full-frame miss trên ảnh nhỏ (`bien_so_xe.jpg`) & crop cắt cụt (`S038`):** Thuộc phạm vi fallback 2-tầng `YOLO-A → YOLO-C` (Task 07).

---

## 8. Backup và SHA-256

Chi tiết đầy đủ trong `reports/task06_ocr_fix/backup_sha256.txt`:
- **Backup trước sửa:** `.codex_backups/20261123_task06_before/` (100% khớp SHA-256 trước sửa).
- **2 file đã sửa:**
  - `app.py`: `9ABBE15570B8E64D20BED091B697CF3AF0E16B08E5B99AB56ABBFB6EF434BB45` → `43F6A66BD466DC94D60FED1516806E00FD4286ECA28949BA9E83C18A9DA9B6FC`
  - `tests/test_phase4b_pipeline.py`: `5DF11B1DE483CD480D63AB434A01E83EFF7D5EC4C098621C813FB0583C63E07D` → `8201F1BFC3ABCEA85359057B9C068D6C2C30A6BF3366E9B969E2282A24DEB6BA`
- **8/8 file bảo vệ (`data/traffic_evidence.db`, `models/yoloA..D/best.pt`, `source/track_ledger.py`, `source/vehicle_zones.py`, `source/violation_engine.py`):** **`protected_unchanged = True`**.

---

## 9. Kết luận cuối: **`PASS`** (Đợt A)

Cả 3 nhóm lỗi Whitelist (Fix A), OCR Candidate Selection (Fix B) và Image Preprocessing + Tiny Crop Gate (Fix C) đều đã được sửa đúng phạm vi, tái hiện và kiểm chứng trước/sau (`0/38 → 4/38` được chấp nhận với 4/4 đối chiếu trực quan đúng 100% ký tự, `0` nhận dạng sai, `0` regression trên `181/181` unit/regression tests, tốc độ trung bình nhanh hơn `43.4%`, `S001` từ chối trung thực trong `0.00 ms`).

> Đã dừng sau Task 06 Đợt A và chờ chủ đồ án kiểm tra trước khi triển khai Task 07.
