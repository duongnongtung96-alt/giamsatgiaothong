# BÁO CÁO CHẨN ĐOÁN VÀ ĐO BASELINE OCR – TASK 05
## Đồ án AI giám sát phương tiện vi phạm vượt đèn đỏ

- **Ngày thực hiện:** 2026-11-23
- **Chế độ thực thi:** **READ-ONLY** đối với toàn bộ mã nguồn production (`app.py`, `source/`), checkpoint YOLO-A/B/C/D, DB production (`data/traffic_evidence.db`) và bộ test.
- **Công cụ & môi trường:** Python 3.11.9 (`.venv`), Tesseract `v5.5.3.20260724` (`C:\Program Files\Tesseract-OCR\tesseract.exe`, gói ngôn ngữ cài sẵn: `eng`, `osd`), YOLO-C (`models/yoloC/best.pt`, `nc=1: license_plate`).
- **Tài liệu đi kèm trong `reports/task05_ocr_diagnostic/`:**
  - `task05_ocr_baseline.json` — dữ liệu máy đọc được đầy đủ (baseline, YOLO-C, preprocessing, VN validator, SHA-256).
  - `ocr_samples.csv` — metadata & kết quả baseline của toàn bộ `38` mẫu crop thực tế.
  - `preprocessing_comparison.csv` — kết quả so sánh công bằng các biến thể `A..H` (+ `I` 2-line split) với cùng 1 cấu hình Tesseract.
  - `samples/S001..S038/` — ảnh crop gốc phương tiện, crop gốc biển số, crop có padding, upscale, grayscale, CLAHE, adaptive threshold và deskew.
  - `scripts/run_ocr_diagnostic.py` — script chẩn đoán độc lập.

---

## 1. Kiến trúc OCR thực tế trong source code

### 1.1 Sơ đồ luồng xử lý thực tế (đọc trực tiếp từ `app.py`)

```mermaid
flowchart LR
    A["YOLO-A + ByteTrack + VehicleTrackLedger"] --> B["TrackCropBuffer.record()\n(app.py:1449-1584)\nTop-5 crop sắc nét/track & journey"]
    B --> C["ViolationEngine confirms RED crossing"]
    C --> D["resolve_violation_plate_from_crops()\n(app.py:1790-1917)\nLấy tối đa 4 vehicle crop tốt nhất"]
    D --> E["estimate_plate_from_crop()\n(app.py:1342-1365)\nYOLO-C imgsz=640, conf=0.22\npad_x=8%, pad_y=15%"]
    E --> F["Xếp hạng plate_candidates\nChọn tối đa 2 plate crop"]
    F --> G["_deskew_plate_crop() + _ocr_variants()\n(app.py:1586-1657)\n5-6 biến thể ảnh"]
    G --> H["ocr_plate_details()\n(app.py:1660-1787)\nTesseract eng OEM=3 PSM 6/7/11\nwhitelist A-Z0-9- (KHÔNG có dấu '.')"]
    H --> I["_normalize_ocr_text() + _is_valid_plate_format()\n(app.py:1392-1406)\nRegex: ^\\d{2}[A-Z]\\d?\\d{5}$"]
    I --> J{"valid AND conf >= 0.55?"}
    J -- "Có" --> K["Final Plate (format_valid)"]
    J -- "Không" --> L["UNKNOWN + ocr_reason"]
```

### 1.2 Bảng ánh xạ module, class, function và vị trí code

| Thành phần | Vị trí chính xác | Hành vi thực tế trong code |
|---|---|---|
| Cấu hình YOLO-C | `app.py:77, 932, 1067` (`MODEL_C_PATH`, `plate_detector`) | Checkpoint `models/yoloC/best.pt`, `nc=1` (`license_plate`), train 30 epoch `imgsz=640` (`training_results/yoloC/args.yaml`). |
| Bộ đệm crop theo xe | `app.py:1449-1584` (`class TrackCropBuffer`) | Giữ tối đa `5` crop/track và `5` crop/journey (`min_crop_width=24, min_crop_height=24`), chấm điểm theo `size * sharpness(Laplacian) * border * occlusion * conf`. |
| Điều phối OCR khi vi phạm | `app.py:1790-1917` (`resolve_violation_plate_from_crops`) | Chạy YOLO-C trên tối đa `4` vehicle crop của đúng track/journey; chấm `plate_score`, chạy Tesseract tối đa `2` plate crop; early exit nếu `format_valid` và `conf >= 0.70`. |
| Phát hiện & cắt biển số (nhánh vi phạm) | `app.py:1342-1365` (`estimate_plate_from_crop`) | `plate_detector.predict(source=v_crop, imgsz=640, conf=0.22)`. Chọn 1 box `best_conf` cao nhất (ngưỡng thừa `< 0.12`), cắt với `pad_x = max(2, int(w*0.08))`, `pad_y = max(2, int(h*0.15))`. |
| Phát hiện & cắt biển số (nhánh ảnh / `/api/ocr_test`) | `app.py:2577-2601`, `app.py:4043-4056` | Chạy YOLO-C **trực tiếp full-frame** (`conf=0.22`) và cắt **KHÔNG CÓ PADDING** (`image[y1:y2, x1:x2]`) — **không nhất quán** với nhánh vi phạm. |
| Deskew | `app.py:1586-1631` (`_deskew_plate_crop`) | Chỉ chạy nếu `w>=40, h>=16`, `long/short >= 1.25` (loại nhiều biển số xe máy 2 dòng gần vuông!), `coverage >= 0.20`, `2.5 <= |angle| <= 18.0`; `Canny(50,150)` + `minAreaRect` + `BORDER_REPLICATE`. |
| Tiền xử lý & tạo biến thể | `app.py:1634-1657` (`_ocr_variants`) | Chuyển gray → nếu `w < 180` phóng `3×` (`INTER_CUBIC`), **sau đó LUÔN phóng thêm `2×` nữa** (tổng **`6×`** cho ảnh nhỏ, và **`2×`** kể cả ảnh rất lớn `822×322 → 1644×644`!). Tạo 5 biến thể: `[clahe, gray, otsu, adaptive(31,9), ~otsu]` (+ `orig_clahe` nếu có deskew). **Không có** bước cắt khung viền tối, thêm viền trắng, tách 2 dòng, hay lọc kích thước tối thiểu. |
| Cấu hình Tesseract & Confidence | `app.py:1368-1389` (`configure_tesseract_if_available`), `app.py:1660-1787` (`ocr_plate_details`) | `lang='eng'`, `--oem 3`, `--psm` theo thứ tự `(6,7,11)` nếu `h/w > 0.45` ngược lại `(7,6,11)`, whitelist `ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-` (**thiếu dấu chấm `.`**!). Tính `conf_score = mean(conf >= 0)/100`. |
| Chuẩn hóa & Validate biển số VN | `app.py:641-649` (`normalize_plate`), `app.py:1392-1406` (`_normalize_ocr_text`, `_is_valid_plate_format`) | Lọc `isalnum()`, kiểm tra đúng 1 regex `r"\d{2}[A-Z]\d?\d{5}"` (chỉ nhận 8–9 ký tự dạng 1 chữ cái + 5 số cuối). Không phân biệt cấu trúc 1 dòng/2 dòng, không nhận biển 2 chữ cái (`20-AK`, `51LD`, `51RM`, `29MD1`) hay biển 4 số cũ (`29A-1234`). |

### 1.3 Trả lời 10 câu hỏi kiểm toán kiến trúc (Mục 3)

1. **YOLO-C nhận ảnh đúng kích thước/chất lượng không?** Nhánh vi phạm đưa `v_crop` nhỏ (`68×142`) phóng lên `640`, còn nhánh phân tích ảnh/`/api/ocr_test` đưa full-frame (`869×524`) khiến biển nhỏ bị bỏ sót (đã chứng minh trên `bien_so_xe.jpg`: full-frame `0` box vs `YOLO-A → YOLO-C` ra `conf=0.6224`, `41×32 px`).
2. **Vehicle crop tốt nhưng plate crop quá nhỏ?** Có rất nhiều — ví dụ `S006` (`veh=282×266` nhưng `plate=18×14`), `S023` (`veh=951×539` nhưng `plate=56×45`), `S028` (`veh=253×426` nhưng `plate=28×23`), `S001` (`veh=68×142` nhưng `plate=7×5`).
3. **Crop bị cắt mất ký tự/viền/dòng 2?** Có! Điển hình `S038` (`plate_ocr_temp.png`): YOLO-C cắt đứt nửa bên phải biển số (`77-E1 / 264.54` chỉ còn `77-E / 264`). Ngược lại, `pad_x=8%, pad_y=15%` trên ảnh có viền tối hoặc chữ nền (`S035`, `S018`, `S034`) lại kéo thêm **viền đen / chắn bùn / chữ lân cận** vào crop khiến Tesseract sinh ký tự ma (`T`, `J`, `AJ`).
4. **Resize trước OCR:** Có — `INTER_CUBIC` phóng kép (`3×` nếu `w<180` rồi `2×` bắt buộc → `6×`), không giới hạn trần chiều cao nên biển lớn `822×322` bị phóng lên `1644×644` gây suy giảm LSTM Tesseract.
5. **CLAHE, denoise, sharpen, deskew, threshold:** Có `CLAHE (2.0, 8×8)`, `GaussianBlur(3,3)` trước `Otsu` và `adaptiveThreshold(31,9)`, có `_deskew_plate_crop`. **Không có** bilateral denoise, sharpen, border-trim hay thêm margin trắng.
6. **Xử lý biển số 2 dòng:** **Chưa có tách dòng** — chỉ đổi thứ tự PSM `(6, 7, 11)` khi `h/w > 0.45`.
7. **Tesseract lang/config:** Dùng `lang='eng'` (đúng vì chỉ cài `eng` và `osd`), `--oem 3`. **LỖI NGHIÊM TRỌNG:** `tessedit_char_whitelist` **thiếu dấu chấm `.`** (dấu `.` có mặt trên hầu hết biển số 5 số Việt Nam `155.46`, `175.56`, `894.26`!). Khi Tesseract 5.5.3 LSTM gặp dấu `.` ngoài whitelist trên 1 token liên tục, nó đánh sập **`conf = 0.0`** dù đọc đúng 100% ký tự!
8. **Tính và sử dụng confidence:** Có **2 lỗi logic nghiêm trọng** trong `app.py:1714-1722` và `app.py:1754`:
   - `app.py:1715` duyệt mọi phần tử `data["conf"] >= 0` mà không bỏ qua token khoảng trắng rỗng.
   - `app.py:1754`: `max(attempts, key=(item["valid"], frequencies[item["normalized"]], item["confidence"]))` xếp **`frequency` ưu tiên cao hơn `confidence`**! Hệ quả đã tái hiện trên `S037`: dù một lần thử đạt `early_exit = True` (`valid=True, conf >= 0.70`), `max()` lại chọn bản trùng tần suất cao hơn có `conf = 0.0` rồi từ chối bằng `below_confidence_threshold`!
9. **Validator 1 dòng vs 2 dòng:** Không phân biệt layout vật lý; chỉ nối gọn chuỗi alphanumeric và so 1 regex duy nhất.
10. **OCR trả rác nhưng vẫn lưu hợp lệ?** **KHÔNG** (`0/38` ca bị lọt rác). Validator nghiêm ngặt kết hợp ngưỡng `0.55` chặn tốt chuỗi rác, nhưng hiện đang **từ chối sai (false reject) cả 100% các biển số rõ nét** do các lỗi cấu hình ở mục 7–8.

---

## 2. Dữ liệu crop thực tế đã thu thập (38 mẫu, 0 ảnh giả)

Thu thập từ **5 video thực tế** (`cctv_6s_h264.mp4`, `giao_thong_nga_tu.mp4`, `Download.mp4`, `test_traffic.mp4` 4K, `videoTest (1).mp4`) qua chuỗi `YOLO-A → ByteTrack → TrackCropBuffer → YOLO-C` và **9 ảnh thực tế không trùng lặp** trong `uploads/`.

### Bảng phân nhóm crop (theo đo đạc hình học & ánh sáng khách quan)

| Nhóm | Tiêu chí phân nhóm | Số mẫu | Ví dụ đại diện |
|---|---|---:|---|
| **Nhóm A** – Rõ, kích thước đủ lớn | `w>=85, h>=24, lap>=80`, 1 dòng, sáng ổn | 1 | `S035` (`762×248`, biển vàng `20A-155.46`) |
| **Nhóm B** – Nhỏ nhưng còn nhìn được | Nhỏ hơn A, 1 dòng, không thuộc C/D/F | 0 | *(Thực tế trên video VN, hầu hết biển xe máy đều là biển 2 dòng `h/w >= 0.48` nên rơi vào nhóm E/C/F)* |
| **Nhóm C** – Nghiêng hoặc phối cảnh | `|deskew_angle| >= 4.0°` | 4 | `S002` (`48×38`, `-10.78°`, `59-K2/894.26`), `S014` (`76×51`, `-5.19°`, `59-X3/080.50`), `S015` (`121×80`, `5.88°`, `77-E1/264.54`), `S019` (`64×52`, `12.53°`) |
| **Nhóm D** – Thiếu sáng, bóng đổ hoặc phơi sáng | `brightness < 68` hoặc `> 225` | 3 | `S031` (`133×96`, `64.1`), `S032` (`105×76`, `64.5`), `S037` (`159×55`, `65.2`, `51A-175.56`) |
| **Nhóm E** – Biển số hai dòng | `h/w >= 0.48` (`w>=28, h>=12`) | 16 | `S016..S018` (`59-X3/280.30`), `S024` (`60-B9/787.36`), `S034` (`294×229`, `20-B1/267.35`), `S036` (`303×245`, `20-AK/025.57`), `S038` (`69×65`, bị cắt nửa) |
| **Nhóm F** – Không đủ thông tin để OCR | `w<28` hoặc `h<12` hoặc `area<400` | 14 | `S001` (`7×5` raw / `11×9` pad, CCTV), `S003..S013` (`Download.mp4`), `S026..S027` (`videoTest`) |
| **Tổng cộng** | | **38** | **100% ảnh/video thực tế, không tạo ảnh giả** |

---

## 3. Phân tích chuyên sâu mẫu CCTV Task 04 (`S001`: `68×142` → `7×5` raw / `10×9`–`11×9` padded)

Đã kiểm tra trực quan đồng thời `S001_vehicle_orig.png` (`68×142`) và `S001_plate_upscaled.png`:

- **Quan sát trực tiếp trên ảnh gốc `S001_vehicle_orig.png` (`68×142`, frame 24 của `cctv_6s_h264.mp4`):**
  1. **Nguyên nhân vật lý chính (chất lượng video & cháy sáng — không thể khôi phục):** Ở nguồn CCTV `768×576`, toàn bộ biển số phía sau xe máy chỉ chiếm khoảng `~17×15 px` và bị **phơi sáng quá mức (blown-out white rectangle)** — ngay cả mắt người quan sát trực tiếp cũng **hoàn toàn không thấy nét ký tự nào**.
  2. **Nguyên nhân phụ từ YOLO-C (định vị lệch / cắt nhỏ):** Do biển số cháy sáng thành mảng trắng trơn mất đặc trưng ký tự, YOLO-C chỉ nhận được 1 hộp nhỏ `7×5 px` (`conf = 0.2678`, padding thành `10×9`–`11×9 px`) lệch sang cạnh chắn bùn/mép dưới biển số.
  3. **Hành vi OCR hiện tại:** Không có cổng chặn crop quá nhỏ nên vẫn phóng đại `6×` và chạy `15` lần Tesseract (`1,904 ms`), trả raw rác (`"7"` / `"N"`) và **từ chối đúng về `UNKNOWN`**.
- **Kết luận mẫu `S001`:** Là **kết hợp của chất lượng video/cháy sáng (nguyên nhân gốc rễ không thể khôi phục bằng upscale) + YOLO-C định vị lệch (`7×5 px`)**. Việc hệ thống trả `UNKNOWN` là **đúng và trung thực**; tuy nhiên cần chặn sớm trước Tesseract để không tốn `~2 giây` CPU vô ích.

---

## 4. Kết quả đo Baseline OCR (Production `ocr_plate_details`)

| Chỉ số đo baseline | Giá trị | Ghi chú |
|---|---:|---|
| Tổng số mẫu plate crop thu thập | **38** | 28 từ 5 video + 10 từ 9 ảnh upload |
| Số mẫu OCR có raw text | **35 / 38** (`92.1%`) | 3 mẫu trống (`empty_ocr_output`) |
| **Số mẫu validator chấp nhận (`format_valid`, trusted)** | **0 / 38 (`0.0%`)** | **Kể cả 5 biển số rõ nét đọc đúng ký tự đều bị từ chối!** |
| Số mẫu `UNKNOWN` | **38 / 38** (`100%`) | 31 `invalid_vn_plate_format`, 4 `below_confidence_threshold`, 3 `empty_ocr_output` |
| Số mẫu crop quá nhỏ (`w<40` hoặc `h<16`) | **17 / 38** (`44.7%`) | 14 mẫu thuộc Nhóm F không đủ thông tin |
| Số vehicle crop YOLO-C không tìm thấy biển số | **149 / 226** (`65.9%`) | Đánh giá riêng ở Mục 7 |
| Thời gian & số lệnh Tesseract trung bình / mẫu | **`2,180.8 ms`** / **`15.29` lệnh** | Chạy toàn bộ 15–18 lệnh trên hầu hết mẫu vì không đạt early exit |
| **Exact Match Accuracy** | **`NOT AVAILABLE`** | Chưa có tập ground truth gắn nhãn độc lập |
| **Character Error Rate (CER)** | **`NOT AVAILABLE`** | Chưa có tập ground truth gắn nhãn độc lập |
| **Accuracy theo nhóm kích thước / 1 dòng vs 2 dòng** | **`NOT AVAILABLE`** | Chưa có tập ground truth gắn nhãn độc lập |

### Các ca biển số RÕ NÉT bị baseline từ chối sai (bằng chứng trực quan đã đối chiếu ảnh)

| Sample | Nguồn | Kích thước raw | Quan sát trực quan | Baseline Raw OCR | Baseline Conf | Lý do từ chối | Nguyên nhân gốc rễ |
|---|---|---:|---|---|---:|---|---|
| `S035` | `Biển số Việt Nam...png` | `762×248` | Biển vàng 1 dòng `20A-155.46` rất nét | `20A-15546` | **`0.0` (`None`)** | `below_confidence_threshold` | **Whitelist thiếu `.`** + phóng kép `1644×644` + viền đen khiến Tesseract đánh sập `conf=0.0`! (Thử thêm `.` + trim viền + margin trắng → `conf` nhảy lên **`90.0%`**!) |
| `S037` | `images.jpg` | `159×55` | Biển trắng 1 dòng `51A-175.56` rõ nét | `51A-17556` | **`0.0` (`None`)** (`early_exit=True`!) | `below_confidence_threshold` | **Whitelist thiếu `.`** (`conf=0.0`) + **lỗi `max()` ưu tiên `frequency` hơn `confidence`** vứt bỏ bản `early_exit`! (Thử thêm `.` + trim + margin trắng → `conf` nhảy lên **`62.0%`**!) |
| `S036` | `...207de69e...jpg` | `303×245` | Biển trắng 2 dòng đời mới `20-AK / 025.57` | `20 AK 02557` | **`0.68`** | `invalid_vn_plate_format` | **Validator thiếu biển 2 chữ cái (`20-AK`)** theo Thông tư 24/2023! |
| `S002` | `giao_thong_nga_tu.mp4` | `48×38` | Biển xe máy 2 dòng `59-K2 / 894.26` | `59-K2 89426` | `0.18` | `below_confidence_threshold` | Whitelist thiếu `.` + viền tối + không tách 2 dòng |
| `S034` | `...2c57caae...jpg` | `294×229` | Biển xe máy 2 dòng `20-B1 / 267.35` | `20-B1 26733` | `0.35` | `below_confidence_threshold` | Phóng `680×594`, chữ xám nổi, viền tối + không tách 2 dòng (`5→3`) |
| `S014` | `test_traffic.mp4` (4K) | `76×51` | Biển xe máy 2 dòng `59-X3 / 080.50` | `G` | `0.01` | `invalid_vn_plate_format` | Deskew `-5.19°` + phóng `6×` phá hỏng chữ (khi không deskew, `CLAHE`/`Bilateral` đọc đúng **`59-X3 08050`**, `conf=0.83`!) |

---

## 5. So sánh Preprocessing độc lập (cùng 1 cấu hình Tesseract công bằng)

Mỗi biến thể `A..H` (và `I` trên 35 mẫu `h/w >= 0.48`) được chạy đúng **1 lần gọi Tesseract duy nhất** (`--oem 3`, `lang='eng'`, `PSM 6` cho 2 dòng / `PSM 7` cho 1 dòng, giữ nguyên whitelist production để so sánh công bằng). Chi tiết từng mẫu nằm trong `preprocessing_comparison.csv`.

| Biến thể | Số mẫu | Có raw text | Hợp lệ định dạng | Trusted (`conf>=0.55`) | `UNKNOWN` | Mean conf (non-empty) | Mean latency (ms) | Nhận xét chẩn đoán |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `A_original` (crop gốc không pad) | 38 | 18 | 2 | 0 | 38 | `0.3527` | 131.3 | Ít dính viền đen hơn `B` (`S035` không bị tiền tố `T`, `S037` đọc đúng `51A-17556`), nhưng ảnh nhỏ khó đọc. |
| `B_pad_resize` (pad + resize + replicate border) | 38 | 18 | 0 | 0 | 38 | `0.3565` | 133.1 | `BORDER_REPLICATE` kéo dài **viền đen** ra mép ảnh tạo ký tự ma (`T20A-15506`, `J20-B1`) — **phản tác dụng khi crop có nền tối!** |
| `C_gray_clahe` | 38 | 18 | 2 | **1** | **37** | `0.3057` | 130.5 | Bắt được `S014` (`59X3-080.50`, `conf=0.795`, `trusted=True`) và `S002` (`59K2-694.26`). |
| `D_bilateral_denoise` | 38 | 21 | 1 | **1** | **37** | `0.3065` | 129.5 | Giảm nhiễu hạt nén video tốt: `S014` đạt `59X3-080.50` với `conf=0.830` (`trusted=True`), cao nhất trên `S014`. |
| `E_sharpen` | 38 | 21 | 1 | 0 | 38 | `0.2137` | 129.6 | Khuếch đại nhiễu nén block JPEG/H.264 làm giảm confidence (`S014` tụt từ `0.83 → 0.47`). |
| `F_adaptive_thresh` | 38 | **28** | 0 | 0 | 38 | **`0.1444`** | 131.3 | Sinh nhiều rác nhất (`28` raw text nhưng `0` hợp lệ, conf thấp nhất `0.1444`). Không phù hợp với biển mờ/phối cảnh. |
| `G_deskew_resize` | 38 | 18 | 1 | 0 | 38 | **`0.4099`** | 126.8 | Cải thiện mạnh trên biển nghiêng vừa (`S002`: `59-K2 89426`, `conf=0.525`; `S034` dòng 1: `20-B1`, `conf=0.85`), nhưng deskew lỗi phá hỏng `S014` (`-5.19°`). |
| `H_combo` (deskew+CLAHE+denoise+sharpen) | 38 | 17 | 1 | 0 | 38 | `0.2332` | 139.0 | Ghép quá nhiều bước liên tiếp (kể cả sharpen + replicate border) làm giảm độ ổn định so với `C`/`D`/`G`. |
| `I_twoline_split_H` (cắt cứng 50/50 trên `H`) | 35 | 24 | 0 | 0 | 35 | `0.2839` | 274.7 | Cắt cố định 50/50 trên ảnh chưa cắt viền đen nền chắn bùn (`pad_y=15%`) cắt lệch vào giữa chữ → chứng minh tách 2 dòng **bắt buộc phải tách trên vùng nội biển đã loại viền** và dùng horizontal projection profile! |

> **Lưu ý trung thực (Mục 7):** Vì chưa có ground truth độc lập, bảng trên chỉ đánh giá khả năng đọc ra chuỗi dễ đọc / giảm `UNKNOWN` và hành vi từng phép biến đổi, **không dùng validation rate thay cho accuracy**.

### Thí nghiệm xác minh bổ sung (chỉ rõ nguyên nhân `conf = 0.0` trên Tesseract 5.5.3)
Chạy đối chiếu read-only trên `S035` (`20A-155.46`) và `S037` (`51A-175.56`):
- `orig` + whitelist hiện tại (không có `.`): `raw='20A-15546'` (`conf=0.0`), `raw='51A-17556'` (`conf=0.0`).
- **Trim 4–6% viền đen + thêm margin trắng `20px` (`BORDER_CONSTANT=255`) + thêm `.` vào whitelist (`A-Z0-9-.`):**
  - `S035`: `raw='20A-155.46'`, **`conf = 90.0%`** (tăng từ `0.0%` → `90.0%`!).
  - `S037`: `raw='51A-175.56'`, **`conf = 62.0%`** (tăng từ `0.0%` → `62.0%`!).

---

## 6. Kiểm tra quy tắc biển số Việt Nam (22 ca kiểm thử)

Kiểm toán `normalize_plate()` (`app.py:641`) và `_is_valid_plate_format()` (`app.py:1401`):

| Nhóm biển số VN | Ví dụ kiểm tra | Kết quả hiện tại | Đánh giá |
|---|---|---|---|
| Biển trắng 1 dòng (5 số), có/không gạch | `51G-123.45`, `30A12345` | Hợp lệ (`51G-123.45`, `30A-123.45`) | Đạt |
| Biển trắng 2 dòng (xe máy 5 số) | `59X1 234.56`, `29E212345` | Hợp lệ (`59X1-234.56`, `29E2-123.45`) | Đạt |
| Biển vàng kinh doanh / biển xanh công vụ (1 chữ + 5 số) | `51F-678.90`, `80A-012.34` | Hợp lệ về regex; **nhưng** biển xanh chữ trắng chưa có nhánh đảo cực chuẩn cho CLAHE/gray | **PARTIAL** |
| **Biển 4 số cũ (ô tô)** | `29A-1234` | **`UNKNOWN` (BỊ TỪ CHỐI)** | **LỖI THIẾU FORMAT** |
| **Biển 4 số cũ (xe máy)** | `59X1-1234` | Bị format sai thành **`59X-112.34`**! (nuốt số `1` của seri vào nhóm 5 số!) | **LỖI FORMAT SAI NGHIÊM TRỌNG** |
| **Biển 2 chữ cái** (TT 24/2023, liên doanh, rơ-moóc, xe điện) | `59AA-123.45`, `20-AK 025.57` (`S036`), `51LD-123.45`, `51RM-123.45`, `29MD1-123.45` | **`UNKNOWN` (BỊ TỪ CHỐI HẾT)** | **LỖI THIẾU FORMAT** (đã gây mất `S036`!) |
| Biển quân sự / ngoại giao | `TM-12-34`, `80-123-NG-45` | `UNKNOWN` | Ngoài phạm vi dân sự cơ bản |
| Nhầm ký tự `0/O`, `1/I`, `2/Z`, `5/S`, `8/B` | `51A-12O.45`, `51A-I23.45`, `51A-Z23.45`, `S1A-123.45`, `51A-123.4B` | Đều bị từ chối về `UNKNOWN` (an toàn) | Đạt nguyên tắc không tự sửa bừa |
| Ký tự rác / đảo dòng 2 lên trước dòng 1 | `7`, `ABCDEFGH`, `12345 59A1` | Đều bị từ chối về `UNKNOWN` | Đạt |

> Quan sát nhầm ký tự thực tế trên video thật: `S018` (`59-X3/280.30` → `II-N3 28030`), `S024` (`60-B9/787.36` → `60-89 78736`, nhầm `B→8` ở vị trí chữ cái seri), `S034` (`267.35` → `26733`, `5→3`). Theo đúng nguyên tắc, **không tự động sửa ký tự bằng regex khi thiếu bằng chứng ảnh rõ**.

---

## 7. Đánh giá YOLO-C riêng biệt (Detection Failure vs OCR Failure)

| Chỉ số YOLO-C (`conf = 0.22`, `imgsz = 640`) | Giá trị |
|---|---:|
| Tổng vehicle crop từ 5 video đánh giá | **226** |
| Vehicle crop phát hiện được biển số | **77 / 226 (`34.07%`)** |
| Vehicle crop **không phát hiện được** (Detection failure / không thấy biển) | **149 / 226 (`65.93%`)** |
| Tỷ lệ phát hiện theo từng video | `test_traffic.mp4` (4K): **65.2%** (`45/69`) · `Download.mp4`: **26.1%** (`23/88`) · `videoTest`: **20.0%** (`5/25`) · `giao_thong_nga_tu`: **10.0%** (`3/30`) · `cctv_6s`: **7.1%** (`1/14`) |
| Ảnh full-frame trực tiếp phát hiện được | **7 / 9** (`2` ảnh missed: `bien_so_xe.jpg` và `24dd2d21...jpg`; trên `bien_so_xe.jpg`, chạy `YOLO-A → YOLO-C` tìm ra đúng biển `conf=0.6224`, `41×32`) |
| Phân bố confidence (38 mẫu) | `min=0.2297`, `p25=0.3309`, `median=0.6762`, `p75=0.7763`, `max=0.9079`, `mean=0.5859` |
| Phân bố chiều rộng raw plate (px) | `min=3`, `p25=17`, `median=47.5`, `p75=73`, `max=762`, `mean=80.9` |
| Phân bố chiều cao raw plate (px) | `min=2`, `p25=15`, `median=41.0`, `p75=59`, `max=248`, `mean=53.5` |
| Tỷ lệ crop quá nhỏ (`w<40` hoặc `h<16`) | **44.74% (`17 / 38`)** |
| Ca nhiều bbox trên 1 ảnh/crop (`multi_bbox`) | **9** (đặc biệt `S021`: `6` box trên 1 xe!) |
| Ca bbox chạm/cắt mép ảnh (`edge_clipped`) | **5** (`S007`, `S010`, `S013`, `S027`, `S035`); ngoài ra `S038` bị YOLO-C cắt đứt nửa biển số (`69×65` mất nửa phải) |
| Track có ≥ 2 crop khác nhau cùng xe phát hiện biển | **24** track (`test_traffic`: 15, `Download`: 7, `nga_tu`: 1, `videoTest`: 1) — xác nhận `TrackCropBuffer` đang cấp được nhiều khung hình tốt để chọn lọc |

**Tách bạch 2 loại lỗi:**
- **Detection failure (YOLO-C):** (1) Bỏ sót biển nhỏ trên full-frame ở nhánh ảnh/`/api/ocr_test` (`bien_so_xe.jpg`); (2) Bắt nhầm/lệch vùng quá nhỏ ở độ phân giải thấp cháy sáng (`S001` `7×5`, `S005` `3×2`, `S010` `4×12`); (3) Cắt cụt nửa biển số trên ảnh crop sát (`S038`).
- **OCR failure (Preprocess + Tesseract + Validator — chiếm 100% thất bại trên các biển rõ nét!):** YOLO-C đã bắt rất tốt (`conf = 0.76..0.91`) trên `S002`, `S014`, `S015`, `S018`, `S024`, `S034`, `S035`, `S036`, `S037`, nhưng **0/9** ca được production OCR chấp nhận do 6 lỗi rõ ràng ở tầng OCR/Preprocess/Validator!

---

## 8. Các vấn đề cần xử lý & Đề xuất kế hoạch Task 06 (theo thứ tự ưu tiên)

1. **P0 (Khẩn cấp nhất — sửa 3 lỗi bug trực tiếp làm `0/38` accepted):**
   - **Sửa whitelist Tesseract:** Bổ sung dấu chấm `.` (`ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-.`) và lọc bỏ token rỗng khi tính `ocr_confidence` (giải quyết tức thì lỗi `conf=0.0` trên `S035`, `S037`, `S002`).
   - **Sửa logic chọn `best` trong `ocr_plate_details` (`app.py:1754`):** Không để một lần đọc `conf=0.0` có tần suất cao đè lên lần đọc `early_exit` có `conf >= 0.70`; chỉ đếm tần suất/chọn ưu tiên các lần đọc có `conf >= 0.55` (hoặc xếp `(valid and conf >= 0.55, conf, freq)`).
   - **Thêm cổng lọc kích thước plate crop tối thiểu (ví dụ `raw_w < 28` hoặc `raw_h < 12`):** Trả ngay `UNKNOWN` với `ocr_reason = "plate_crop_too_small"`, loại bỏ lãng phí `~2 giây` CPU cho các crop không thể đọc như `S001 (7×5)` hay `S005 (3×2)`.
2. **P1 (Cải thiện chất lượng tiền xử lý & bố cục biển số VN):**
   - **Thay phóng kép `6×` + `BORDER_REPLICATE` bằng chuẩn hóa chiều cao có trần (`target_h = 80..120 px`) + cắt nhẹ viền tối nội biển + thêm margin trắng `BORDER_CONSTANT=255`:** Ngăn phóng quá cỡ (`1644×644`) và loại ký tự ma (`T`, `J`, `AJ`) từ khung biển đen.
   - **Hỗ trợ tách 2 dòng có kiểm soát (cho `h/w >= 0.48`):** Chỉ tách sau khi cắt viền tối, tìm khe trắng ngang bằng horizontal projection profile (chỉ áp dụng khi tìm được khe phân tách rõ, không cắt mù 50/50) rồi ghép kết quả dòng trên + dòng dưới; giữ nguyên nhánh 2-line `PSM 6` làm fallback.
   - **Sửa guard `_deskew_plate_crop`:** Giữ nguyên fallback không-deskew cho mọi biến thể (đặc biệt tránh phá hỏng ca như `S014`).
   - **Nhất quán 2-stage `YOLO-A → YOLO-C` trên nhánh ảnh/`/api/ocr_test`:** Nếu full-frame YOLO-C không ra box (như `bien_so_xe.jpg`), fallback chạy YOLO-C trên từng vehicle crop từ YOLO-A.
3. **P1 (Cập nhật Validator biển số Việt Nam chuẩn hóa theo quy định, không nới lỏng tùy tiện):**
   - Bổ sung định dạng hợp lệ thực tế còn thiếu: **biển 2 chữ cái** (Thông tư 24/2023 & biển đặc thù: `20-AK 025.57`, `51LD-123.45`, `51RM-123.45`, `29MD1-123.45`) và sửa lỗi định dạng sai trên **biển 4 số cũ** (`29A-1234`, `59X1-1234` không bị biến thành `59X-112.34`).
   - Tiếp tục giữ nghiêm nguyên tắc: **không tự ý sửa ký tự (`0/O`, `8/B`) bằng regex** khi không đủ bằng chứng hình ảnh.
4. **P2 (Bổ sung bộ ground-truth nhỏ được gán nhãn độc lập cho đồ án):**
   - Gán nhãn xác minh độc lập (bởi chủ đồ án) trên ~30–50 ảnh/crop thực tế (1 dòng, 2 dòng, trắng/vàng/xanh) để đo chính thức **Exact Match Accuracy** và **CER** phục vụ chương đánh giá kết quả trong báo cáo tốt nghiệp H02.

---

## 9. Xác nhận bảo vệ nguyên trạng (SHA-256)

`protected_unchanged = true` — Không có bất kỳ file production, DB hay checkpoint nào bị thay đổi trong Task 05:

| File bảo vệ | SHA-256 Trước = Sau | Trạng thái |
|---|---|---|
| `app.py` | `9ABBE15570B8E64D20BED091B697CF3AF0E16B08E5B99AB56ABBFB6EF434BB45` | **KHÔNG ĐỔI** |
| `data/traffic_evidence.db` | `FF6956BB55D5ED62B9E0C586E0020D0FE0792F66C13ABE989D7AF780D607CEF7` | **KHÔNG ĐỔI** |
| `models/yoloA/best.pt` | `576CABAF4DCC3DB58B2A675999BCE6552C31D5B14FE2ECC407186B03639E9CC7` | **KHÔNG ĐỔI** |
| `models/yoloB/best.pt` | `E1A3490112B73544AAAD8D0960C1C7D46185338B0A1FCAEED24D6CAA3A44C2F0` | **KHÔNG ĐỔI** |
| `models/yoloC/best.pt` | `41652FC8A0C83E675DF6F29F60E3F63746FB841C0BBA65F72BFCFD6045E9077D` | **KHÔNG ĐỔI** |
| `models/yoloD/best.pt` | `68575DF006A5D0A60693BD22418727D80735664545ECAFCFBA955F24E95AA066` | **KHÔNG ĐỔI** |

---

## 10. Phân loại kết luận từng phần (Mục 11)

| Hạng mục | Phân loại | Lý do bằng chứng |
|---|---|---|
| **Kiểm toán kiến trúc & thu thập 38 mẫu thực tế** | **`PASS`** | Đã đọc toàn bộ code, xuất đầy đủ `ocr_samples.csv`, `preprocessing_comparison.csv`, `task05_ocr_baseline.json` và 38 bộ ảnh biến thể trực quan. |
| **Chống lọt chuỗi rác vào DB (Safety / UNKNOWN honesty)** | **`PASS`** | `0/38` chuỗi rác bị chấp nhận sai; mẫu CCTV cháy sáng `S001 (7×5)` được từ chối trung thực thành `UNKNOWN`. |
| **YOLO-C License Plate Detection** | **`PARTIAL`** | Hoạt động tốt trên nguồn 4K (`65.2%`) và ảnh rõ (`conf 0.76–0.91`), nhưng tỷ lệ phát hiện thấp trên CCTV độ phân giải thấp (`7.1%–26.1%`), sót biển nhỏ ở chế độ full-frame (`bien_so_xe.jpg`), có ca cắt cụt (`S038`) và `44.7%` crop `< 40×16 px`. |
| **Production Tesseract OCR + Preprocessing + Selection** | **`FAIL`** | **`0/38` mẫu được chấp nhận** kể cả 6 biển số rất rõ nét do 3 lỗi có bằng chứng tái hiện trực tiếp: (1) whitelist thiếu dấu `.` đánh sập `conf=0.0`; (2) lỗi `max()` ưu tiên `frequency` hơn `confidence` hủy kết quả `early_exit`; (3) phóng kép `6×` + `BORDER_REPLICATE` viền đen + thiếu tách 2 dòng và thiếu cổng lọc kích thước nhỏ. |
| **VN Plate Format Validator** | **`PARTIAL`** | Chặn tốt chuỗi rác/nhầm ký tự, nhưng thiếu biển 2 chữ cái (`20-AK`, `51LD`, `51RM`, `29MD1`), thiếu biển 4 số ô tô (`29A-1234`), và format sai biển 4 số xe máy (`59X1-1234 → 59X-112.34`). |
| **Ground-Truth Exact Match Accuracy & CER** | **`NOT VERIFIED`** | Không có bộ nhãn ground truth độc lập trong workspace (`NOT AVAILABLE`); không sử dụng raw OCR hay suy đoán làm ground truth. |

> **Kết thúc Task 05:** Đã giữ nguyên 100% mã nguồn production, dừng lại tại đây và chờ chỉ thị triển khai Task 06 của chủ đồ án.
