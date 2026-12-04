# TASK 33F — BROWSER & LIVE WEBSITE VISUAL RECONCILIATION REPORT

**Dự án:** Hệ thống Giám sát và Phát hiện Phương tiện Vi phạm Lỗi Vượt Đèn Đỏ — **Hybrid YOLO11n + CBAM (Layer 17)** (4 mô hình: `YOLO-A`, `YOLO-B`, `YOLO-C`, `YOLO-D`)  
**Video kiểm thử chính:** `datasets/test_videos/Clip-12H-019.21-Vuot.mp4` (`1572×1080`, `29.88 FPS`, `358 frames`, `11.98s`, `SHA-256: 312e6de6cad85535ed0cd8126e9d8f275fea27f16f9ee3274df394aca06b5575`)  
**Máy chủ live:** `http://127.0.0.1:5000` (Flask single instance `task-5731`, chạy mã nguồn đã đồng bộ)

---

## 1. Kết luận tổng thể (Trung thực, dựa trên bằng chứng)

- **Trạng thái nghiệm thu:** **`PARTIAL — LIVE SERVER VIDEO/SIGNAL/STOP-LINE/VIOLATION/OCR/EVIDENCE 100% RECONCILED; ADMIN CHROME RE-LOGIN + PRODUCTION DB RELOAD PENDING 1-STEP USER CHECK`**
- **Đã đối chiếu và khắc phục triệt để 5/5 lỗi trực quan trên video đầu ra thực tế từ máy chủ live (`POST http://127.0.0.1:5000/api/upload`, Job ID `31e6ea42b78449beafef714f1173a0f8`):**
  1. Đèn đỏ hình tròn + mũi tên xanh rẽ phải (`→`) **không còn hiển thị sai là `Đèn xanh`** — hiển thị tách bạch hộp đỏ **`Đèn đỏ`** ở tầng trên và hộp xanh **`Rẽ phải →`** ở tầng dưới; HUD góc trên trái hiển thị **`Đèn đỏ`**.
  2. Triệt tiêu hoàn toàn nhận nhầm biển báo cấm đỗ (xanh/đỏ), biển báo cấm rẽ trái (trắng/đen/viền đỏ), đèn trang trí cắt mép trên cùng và các bbox đèn chồng lấn.
  3. **Stop-line từ YOLO-D** (`(622, 583, 1063, 583)`, `source=yoloD`, `status=validated`) được vẽ rõ nét, trùng khít vạch dừng sơn trắng trên mặt đường.
  4. Ô tô xanh vi phạm (`Track ID: 2`, `Loại: Car`) hiển thị khung cảnh báo đỏ + điểm tiếp xúc mặt đường + nhãn **`Vượt đèn đỏ · ID: 2`**, **`Loại: Car`**.
  5. Crop phóng đại biển số + **`OCR: 12H-019.21`** (`ocr_confidence = 0.825`, `format_valid`, `province_code = 12`) và đủ **4/4 ảnh bằng chứng giải mã được** (`original_frame`, `annotated_evidence`, `vehicle_crop`, `plate_crop`).
- **Lý do chưa ghi `FINAL ACCEPTED` hoàn toàn cho bước Chrome Admin -> `data/traffic_evidence.db`:**
  - Khi khởi động lại Flask server để nạp mã nguồn đã sửa, `app.secret_key` mặc định sinh mới ngẫu nhiên (`secrets.token_hex(32)`), làm hết hiệu lực cookie đăng nhập `admin_local` cũ trên Chrome (`HTTP 403` khi truy cập tài nguyên Admin). Đồng thời `chrome-devtools` MCP từ chối `upload_file` cục bộ do không khớp Unicode/chữ hoa ổ đĩa workspace root.
  - Theo nguyên tắc không bỏ qua xác thực, không đoán mật khẩu và không ghi thủ công vào `data/traffic_evidence.db`, bước đăng nhập lại Admin trên Chrome và tải lên `Clip-12H-019.21-Vuot.mp4` để kiểm tra bản ghi mới trong `data/traffic_evidence.db` được đánh dấu **Chờ người dùng xác minh 1 bước** (logic persist cho Admin `AUTO_CONFIRMED` đã được kiểm chứng bằng unit test chuyên biệt `test_admin_auto_confirmed_upload_persists_while_public_never_persists` PASS).

---

## 2. Phân tích nguyên nhân gốc rễ (Tại sao E2E Script PASS nhưng Website trước đây FAIL?)

Đối chiếu trực tiếp giữa job cũ của người dùng (`job_id: f1d7aa41b86d403fb182a812b3f5ff3a`, tệp `results/web_outputs/404ce0566ffc4768bc336aab7d109485_Clip-12H-019.21-Vuot_result.mp4`) và script E2E trước đó cho thấy **4 sai lệch cốt lõi**:

1. **AutoGeometry trên luồng `/api/upload` không xác nhận được hình học (`NEEDS_CONFIRMATION`) dù cả 4 mô hình đều chạy đúng:**
   - Trong `404ce056..._geometry.json`: `YOLO-D` đã phát hiện chính xác vạch dừng thực `[685, 587, 1000, 579]` (`8` support frames, `83` mask, `solidity=0.9319`, `temporal_consistency=0.8864`, `crosswalk_likelihood=0.0`), `YOLO-B` đã phát hiện cụm đèn `[1128, 160, 1313, 554]` (`24/24` frames, `conf=0.932`), nhưng:
     - `estimate_upload_context()` dùng nhãn raw `YOLO-B` chưa qua phân tích đa tầng (`analyze_signal_head_aspects`), nên ghi nhận 23/26 mẫu cụm đèn đỏ + mũi tên xanh là **`green`** thay vì **`red`**.
     - Khi đèn chuyển pha `vàng (1 bóng) -> đỏ + mũi tên xanh (2 bóng)`, tâm dọc bbox kéo dài xuống dưới khiến `position_stability` bị phạt xuống `0.687 < 0.85` -> `independent_signal_quality_passed = False`.
     - Khối tự động xác nhận cho làn thưa xe (`sparse red-light approach`) trước đây yêu cầu `observed_states == ["red"]` (loại trừ video chuyển pha vàng -> đỏ) và chỉ tìm Hough ở `y >= 0.60`, bỏ qua hoàn toàn mặt nạ `YOLO-D` ở `y = 0.54`.
   - Hệ quả: `violation_ready = False`, `stop_line.enabled = False`, `signal_roi_confirmed = False`, `signal_roi = None` -> tắt hoàn toàn Stop-line, CrossingGate, ViolationEngine, YOLO-C, OCR và lưu SQLite.
2. **Chế độ chưa xác nhận (`signal_roi_confirmed=False`) không tách đa tầng đèn và vẽ nguyên raw `YOLO-B`:**
   - `app.py` trước đây truyền `frame=None` vào `detect_signal_state()` khi `signal_roi_confirmed=False` và vẽ trực tiếp raw `signal_detections` -> toàn bộ cụm đèn đỏ + mũi tên xanh bị vẽ thành **`Đèn xanh`** (`before_frames/f140.jpg`, `f210.jpg`).
3. **Thiếu lọc NMS liên lớp và lọc biển báo phản quang trên `YOLO-B`:**
   - Biển báo cấm đỗ màu xanh viền đỏ ở nền xa `[979, 140, 1000, 216]` (`blue_ratio=0.155`, `v220=0.001`) bị gắn nhãn **`Đèn đỏ`** và đèn cổng trang trí cắt mép trên `[1019, 0, 1053, 51]` bị gắn nhãn **`Đèn vàng`** (`before_frames/f010.jpg`).
4. **Luồng Admin `/admin#nhan-dien-ai` gửi `mode="analysis"` làm `allow_persist=False`:**
   - `templates/index.html` có `<input type="hidden" id="processingMode" name="mode" value="analysis">` trong khi `process_uploaded_file()` gán `persist_events=(allow_persist and context.is_violation_ready)` khiến ngay cả khi Admin upload video đạt `AUTO_CONFIRMED`, sự kiện vi phạm vẫn không được ghi vào `data/traffic_evidence.db`.

---

## 3. Các tệp và hàm đã sửa (Không hardcode theo video, không thay checkpoint)

| Tệp | Hàm / Thành phần | Thay đổi tổng quát theo nguyên lý CV & kiến trúc |
|---|---|---|
| `source/signal_aspects.py` *(mới)* | `classify_green_arrow_direction`, `analyze_signal_head_aspects`, `is_luminous_traffic_light`, `suppress_overlapping_signal_detections` | Module dùng chung cho cả AutoGeometry và runtime: (1) Tách đèn tròn đỏ và mũi tên xanh (`red_box`, `green_arrow_box`) kể cả khi `signal_roi` có padding; (2) NMS không phân biệt lớp (`IoU >= 0.35`, `IoS >= 0.60`); (3) Lọc biển báo phản quang không phát sáng (biển cấm đỗ nền xanh `blue_dom >= 0.08, v220 < 0.03` và biển cấm rẽ tròn nền trắng/ký hiệu đen) trong khi bảo toàn 100% đèn giao thông ngày/đêm. |
| `source/media_analysis.py` | `estimate_upload_context` | (1) Áp dụng `is_luminous_traffic_light` và `analyze_signal_head_aspects` khi lấy mẫu đèn để không gán nhầm cụm đèn đỏ + mũi tên xanh thành `green`; (2) Thu gọn biên cụm đèn bằng phân vị 10–90% và đánh giá `position_stability` bền vững khi đèn đổi pha dọc; (3) Tích hợp trực tiếp vạch dừng độ ổn định cao từ **`YOLO-D`** làm ưu tiên số 1 trong khối `sparse red-light approach` (hỗ trợ cả chuyển pha `yellow -> red` khi `red >= 50%` mẫu). |
| `app.py` | `analyze_signal_head_aspects`, `detect_signal_state`, `_filter_unconfirmed_signal_detections`, `process_traffic_frame`, `process_uploaded_file` | (1) Luôn truyền `frame` vào lọc đèn và `detect_signal_state` ở cả chế độ confirmed và unconfirmed; (2) Vẽ tách 2 tầng `Đèn đỏ` + `Rẽ phải →` cho cụm đa tầng (không bao giờ vẽ `Đèn xanh` đè lên đèn đỏ); (3) Cho phép `persist_events=(owner_scope == "admin" and context.is_violation_ready)` để Admin upload đạt `AUTO_CONFIRMED` lưu hồ sơ SQLite, đồng thời giữ `owner_scope == "public"` luôn `persist_events=False`. |
| `tests/test_task33f_visual_reconciliation.py` *(mới)* | 5 unit tests chuyên biệt | Kiểm chứng tách đèn đa tầng (tight + padded ROI), NMS liên lớp, lọc biển báo phản quang, lọc khung chưa xác nhận, và quy tắc lưu DB giữa Admin vs Public. |

---

## 4. Đối chiếu trực quan BEFORE vs AFTER từ video thực tế của Website

### Nguồn so sánh
- **BEFORE (Website cũ — Job `f1d7aa41b86d403fb182a812b3f5ff3a`):**  
  `results/web_outputs/404ce0566ffc4768bc336aab7d109485_Clip-12H-019.21-Vuot_result.mp4` (`2.79 MB`)
- **AFTER (Live Server mới `http://127.0.0.1:5000` — Job `31e6ea42b78449beafef714f1173a0f8`):**  
  `results/web_outputs/2e142afd6ed34fd5b66fd317024d68aa_Clip-12H-019.21-Vuot_result.mp4` (`2.82 MB`, `HTTP 206 Partial Content`, `video/mp4`, `SHA-256: 844a8c8403d1248632e05324ae9a285acc97c62250c4d60aa0679f4a338b917f`)

### Bảng đối chiếu khung hình thực tế

| Thời điểm / Frame | BEFORE (Website cũ) | AFTER (Live Server mới) |
|---|---|---|
| **f010** *(Pha đèn vàng, xe bán tải đi qua)* | `before_frames/f010.jpg`: Nhận nhầm biển cấm đỗ thành `Đèn đỏ`, đèn cổng trên cùng thành `Đèn vàng`, **không có Stop-line**. | `after_frames/f010.jpg`: Chỉ 1 hộp `Đèn vàng` đúng cột đèn, **0 nhận nhầm biển báo**, có **Stop-line đỏ YOLO-D**, không báo nhầm xe bán tải. |
| **f140 / f160** *(Đèn đỏ + mũi tên xanh rẽ phải, ô tô xanh tiến vào vạch)* | `before_frames/f140.jpg`: Hiển thị sai thành **`Đèn xanh`** trên cả cụm đèn và góc trái; `f160.jpg` trống trơn, **không có Stop-line**. | `after_frames/f160.jpg`: Hiển thị tách bạch hộp đỏ **`Đèn đỏ`** + hộp xanh **`Rẽ phải →`**, HUD góc trái **`Đèn đỏ`**, có **Stop-line đỏ YOLO-D**. |
| **f185** *(Sau khi ô tô xanh vượt vạch khi đèn đỏ)* | `before_frames/f185.jpg`: **Không có Stop-line, không có khung cảnh báo vi phạm, không có OCR, không có bằng chứng**. | `after_frames/f185.jpg`: Khung đỏ + điểm tiếp xúc quanh ô tô xanh, **`Vượt đèn đỏ · ID: 2`**, **`Loại: Car`**, crop phóng đại + **`OCR: 12H-019.21`**, **`Đèn đỏ`** + **`Rẽ phải →`**, **Stop-line đỏ YOLO-D**. |

### Bằng chứng đầu ra trích xuất từ Live Job `31e6ea42b78449beafef714f1173a0f8`
- **AutoGeometry (Zero-Override):** `decision_state = AUTO_CONFIRMED`, `is_violation_ready = True`
  - `signal_roi = (1181, 215, 1290, 434)` (`validated`)
  - `stop_line = (622, 583, 1063, 583)` (`YOLO-D validated`)
  - `lane_roi = (685, 367, 1000, 367, 1189, 1080, 496, 1080)` (`validated`), `allowed_direction = up`
- **Signal timeline:** `{'unknown': 3, 'yellow': 27, 'red': 328}` (`0` khung `green` sai, `0` nhận nhầm biển báo).
- **Vi phạm xác nhận:** 1 sự kiện duy nhất — `Track ID: 2`, `vehicle_type: car`, `crossing_frame_index: 180` (`5.999s`), `confirmation_frame_index: 182` (`6.090s`), `crossing_signal_state: red`.
- **OCR:** `raw_ocr = "12H-019 21"` → **`plate = "12H-019.21"`**, `ocr_confidence = 0.825`, `validation_status = "format_valid"`, `province_code = "12"`, `multi_frame_agreement = 5`.
- **Bộ 4/4 ảnh bằng chứng giải mã thực tế (`results/web_outputs/evidence/31e6ea42b78449beafef714f1173a0f8/`):**
  - `original_frame_000182_track_2.jpg` (`334,944 bytes`, `1080×1572×3`)
  - `PUBLIC-UPLOAD_journey_2_frame_182_5cd844eb.jpg` (`356,272 bytes`, `1080×1572×3`)
  - `PUBLIC-UPLOAD_journey_2_frame_182_5cd844eb_vehicle.jpg` (`22,049 bytes`, `254×239×3`)
  - `PUBLIC-UPLOAD_journey_2_frame_182_5cd844eb_plate.jpg` (`2,668 bytes`, `40×87×3`)

---

## 5. Kiểm chứng không hồi quy (6 video chính thức + 374 Unit Tests)

### AutoGeometry trên toàn bộ video kiểm thử trong `datasets/test_videos/`
| Video | `decision_state` | `is_violation_ready` | `stop_line` | `signal_roi` |
|---|---|---|---|---|
| `1795532625388_...mp4` | `AUTO_CONFIRMED` | `True` | `(215, 636, 866, 636)` | `(588, 22, 715, 74)` |
| `1795532625398_...mp4` | `AUTO_CONFIRMED` | `True` | `(273, 675, 813, 675)` | `(1040, 203, 1098, 354)` |
| `1795532625410_...mp4` | `AUTO_CONFIRMED` | `True` | `(632, 642, 1052, 642)` | `(689, 2, 815, 57)` |
| `1795532625420_...mp4` | `NEEDS_CONFIRMATION` | `False` | `None` | `(595, 39, 713, 128)` |
| `1795532625428_...mp4` | `AUTO_CONFIRMED` | `True` | `(452, 680, 1120, 680)` | `(566, 0, 624, 104)` |
| **`Clip-12H-019.21-Vuot.mp4`** | **`AUTO_CONFIRMED`** | **`True`** | **`(622, 583, 1063, 583)`** *(YOLO-D)* | **`(1181, 215, 1290, 434)`** |
| `Download.mp4` *(không đủ điều kiện)* | `NEEDS_CONFIRMATION` | `False` | `None` | `(490, 60, 590, 102)` |

### Kết quả kiểm thử hồi quy
- Focused Task 33F suite (`tests/test_task33f_visual_reconciliation.py`): **`5/5 PASS (0.077s)`**.
- Full Regression Suite (`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`): **`374/374 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED (27.435s)`**.
- Cơ sở dữ liệu sản xuất `data/traffic_evidence.db`: Không bị can thiệp thủ công (hiện còn 3 bản ghi cũ trước khi người dùng đăng nhập lại và chạy upload Admin mới).

---

## 6. Bước xác minh cuối cùng trên trình duyệt cho người dùng (1 phút)

Máy chủ Flask mới đã sẵn sàng tại `http://127.0.0.1:5000`:
1. Mở `http://127.0.0.1:5000/admin#nhan-dien-ai` và đăng nhập lại tài khoản Admin (do phiên cũ hết hạn khi khởi động lại server).
2. Chọn tệp `datasets/test_videos/Clip-12H-019.21-Vuot.mp4` và bấm **Xử lý**.
3. Xác nhận trực tiếp trên giao diện:
   - Video kết quả hiển thị rõ `Đèn đỏ` + `Rẽ phải →`, vạch dừng đỏ YOLO-D, khung đỏ `Vượt đèn đỏ · ID: 2`, `Loại: Car`, crop phóng đại và `OCR: 12H-019.21`.
   - Bảng kết quả hiển thị biển số `12H-019.21` cùng ảnh crop xe và ảnh crop biển số.
   - Chuyển sang tab **Hồ sơ vi phạm** (`/admin`) và nhấn `F5` (reload) để xác nhận bản ghi mới `12H-019.21` đã lưu bền vững trong `data/traffic_evidence.db`.
