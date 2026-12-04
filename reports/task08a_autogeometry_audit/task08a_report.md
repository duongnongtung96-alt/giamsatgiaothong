# BÁO CÁO KIỂM TOÁN ĐỘC LẬP — TASK 08A: AUTO GEOMETRY READINESS AUDIT
## Đánh giá thực chất khả năng tự ước lượng hình học giao thông trên video upload

- **Ngày kiểm toán:** 23/11/2026  
- **Mốc đóng băng dự kiến:** 27–28/11/2026 | **Hạn nộp đồ án:** 07/12/2026  
- **Chế độ thực hiện:** **100% READ-ONLY** — không chỉnh sửa bất kỳ source code, test, checkpoint YOLO-A/B/C/D, template UI hay database production nào (`38/38` file bảo vệ giữ nguyên SHA-256).  
- **Tài liệu kèm theo:**
  - [architecture_trace.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/architecture_trace.md)
  - [pipeline_safety_audit.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/pipeline_safety_audit.md)
  - [four_video_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/four_video_results.csv)
  - [geometry_component_matrix.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/geometry_component_matrix.csv)
  - [next_task_recommendation.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/next_task_recommendation.md)
  - [task08a_report.json](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/task08a_report.json)
  - [sha256_verification.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/sha256_verification.txt)

---

## 1. Kết luận điều hành (Executive Summary)

Sau khi kiểm toán toàn bộ mã nguồn ([media_analysis.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/source/media_analysis.py), [stop_line_geometry.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/source/stop_line_geometry.py), [app.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/app.py)), chạy lại kiểm thử tự động và thực thi thực tế `estimate_upload_context()` + `write_geometry_artifacts()` + kiểm tra trực quan bằng mắt thường ảnh overlay trên **4/4 video thật**, kết luận trung thực là:

1. **AutoGeometry hoàn toàn tự động (`Autonomous AutoGeometry`): CHƯA SẴN SÀNG (`0/4` video đạt `AUTO_CONFIRMED`).**
   - Cả `4/4` video thật đều trả về `decision_state = NEEDS_CONFIRMATION` và `is_violation_ready = False`.
   - `YOLO-D` (`models/yoloD/best.pt`) thất bại trên `4/4` video (`0/4` dùng được) do confidence rất thấp hoặc lệch khỏi vùng làn mục tiêu.
2. **An toàn đường ống & Tách biệt chế độ (`Fail-Closed Safety` + `Upload vs Live Camera`): ĐẠT (`PASS`).**
   - Hệ thống **tuyệt đối không tạo vi phạm giả** và **không ghi DB production** khi AutoGeometry chưa chắc chắn.
   - Tách biệt sạch sẽ giữa Uploaded Video (`zone = None`, `UPLOAD_JOB_CONTEXTS[job_id]`) và Live Camera (`camera_zones` Admin config, khóa xung đột `409`).
3. **AutoGeometry hỗ trợ Admin xác nhận (`Assisted AutoGeometry`): ĐẠT MỘT PHẦN (`PARTIAL`), CÓ GIÁ TRỊ THỰC TẾ CAO.**
   - Trên 2 video góc CCTV tiêu chuẩn (`cctv_6s_h264.mp4` và `giao_thong_nga_tu.mp4`), kiểm tra trực quan ảnh overlay xác nhận **YOLO-B Signal ROI định vị chính xác đèn đỏ** và **OpenCV Hough fallback đặt đường candidate trùng khít vạch dừng thật**, nhưng bị cơ chế khóa chéo (`lane_roi = None` trên video xe đang dừng chờ đèn đỏ) giữ ở mức `estimated`/`candidate`.
   - Trên `Download.mp4`, **Lane ROI polygon khớp khá tốt** hành lang xe máy đi lên (`validated 0.795`), nhưng **direction bị đánh rớt sát nút** (`19/32 = 0.594 < 0.60` do gộp chung nhánh ngang), **YOLO-B bỏ sót đèn đỏ nổi bật ở góc trên phải**, và **3 cụm crosswalk giả** đã triệt tiêu luôn vạch dừng thật.
   - Trên `test_traffic.mp4` (4K ngã tư Gigamall hỗn loạn 4 chiều, không thấy vạch dừng), hệ thống **chặn an toàn toàn bộ 7 false-positive của YOLO-B** trên nền trời/logo/biển hiệu và đúng đắn giữ `NEEDS_CONFIRMATION`.

---

## 2. Bảng xếp loại từng thành phần (Không đánh giá `PASS` gộp)

| Mã | Thành phần AutoGeometry | Đánh giá | Tóm tắt bằng chứng thực tế |
|---|---|---|---|
| **C01** | Tách biệt chế độ Upload vs Live Camera | **PASS** | `source_mode="upload"` luôn đặt `zone=None` (`app.py:3358`); Live Camera không bao giờ gọi `estimate_upload_context()`; khóa `409` chống chạy song song; không rò rỉ geometry giữa các video. |
| **C02** | Ước lượng Road ROI (`vehicle_detection_roi`) | **PARTIAL** | Chỉ là hộp min/max bbox của mọi xe từ 24 frame mẫu, luôn gắn `validated (1.0)` (mâu thuẫn với `road_roi_status="candidate"` trong `as_dict()`). Trên `cctv_6s_h264.mp4` cắt mất `25%` lề phải nhưng lại bao gồm cả nền trời (`y=0`). |
| **C03** | Ước lượng Lane Polygon (`lane_roi`) | **PARTIAL** | Khớp tốt hành lang chính trên `Download.mp4` (`validated 0.795`), từ chối an toàn trên `test_traffic.mp4`, nhưng trả về `null` trên `cctv_6s_h264` & `giao_thong_nga_tu` vì đa số xe dừng chờ đèn đỏ → không đủ `>= 3` quỹ đạo di chuyển. |
| **C04** | Ước lượng hướng đi & `direction_vector` | **PARTIAL** | `0/4` đạt `validated`. Trên `Download.mp4`, hướng `up` có `19` track (`conf=0.858`) nhưng gộp toàn cục với nhánh ngang `left` (`10` track) → `19/32 = 0.594 < 0.60`. Ngoài ra `direction_vector` **không bao giờ được sinh** (`None`) dù `validate_confirmed_geometry()` yêu cầu. |
| **C05** | Phát hiện Signal ROI (`signal_roi` + YOLO-B) | **PARTIAL** | Kiểm tra bằng mắt xác nhận **trúng chính xác đèn đỏ** trên `cctv_6s_h264` (`0.711`) và `giao_thong_nga_tu` (`0.966`), chặn an toàn `7` dương tính giả trên `test_traffic.mp4`, nhưng bị kẹt ở `estimated` khi `lane_roi=None`, và **thất bại trên `Download.mp4`** (bỏ sót đèn đỏ + số `58` góc trên phải, nhận nhầm mặt đường). |
| **C06** | Ước lượng Stop-Line bằng **YOLO-D** | **FAIL** | **`0/4` dùng được.** `cctv_6s_h264` (`0.042`, rác ở `y=36..161`), `giao_thong_nga_tu` (`0.0162`), `test_traffic` (`0.1496`, mép đáy `y=2159`), `Download` (`0.5691`, bị từ chối `outside_lane_roi` tại `[80,509,227,499]`). Rất may cổng lọc từ chối hoạt động đúng. |
| **C07** | Ước lượng Stop-Line bằng **OpenCV Hough + lọc Crosswalk** | **PARTIAL** | Kiểm tra trực quan xác nhận đường Hough magenta nằm **trùng khít vạch dừng thật** trên `cctv_6s_h264` (`[404,470,578,470]`) và `giao_thong_nga_tu` (`[91,432,480,432]`), nhưng điểm bị giữ ở `0.194`–`0.308` (`candidate`) vì thiếu `lane_roi`/`direction`. Trên `Download.mp4`, `3` cụm crosswalk hồng giả đã triệt tiêu vạch dừng thật. |
| **C08** | Cổng quyết định `AUTO_CONFIRMED` | **PARTIAL** | An toàn tuyệt đối (không xác nhận nhầm), nhưng bị **deadlock ngưỡng**: yêu cầu cả 5 thành phần `>= 0.85` trong khi từng bộ phận hiệu chuẩn tối đa thấp hơn và khóa chéo lẫn nhau. |
| **C09** | An toàn Pipeline & Admin Confirmation | **PASS** | Fail-closed hoàn chỉnh (`StopLineConfig.enabled = is_violation_ready`, `persist_events` khóa cứng, Admin payload được kiểm tra hình học và ghi audit `confirmed_by`/`confirmed_at`). Có 3 lưu ý phụ không gây vi phạm giả (Findings **S1, S2, S3**). |
| **C10** | Artifacts & Reproducibility | **PARTIAL** | Sinh đủ JSON + Overlay MP4 + 4 ảnh evidence JPG trên `4/4` video. Tuy nhiên JSON thiếu `input_video_sha256` và timestamp evidence, và việc re-encode full MP4 làm video 4K `test_traffic.mp4` tốn **`36.04s`**. |
| **C11** | Hiệu chuẩn Confidence trên Ground Truth thật | **NOT VERIFIED** | Chưa có tập Ground Truth hình học gán nhãn trên video thật để hiệu chuẩn confidence (hệ thống tự ghi rõ limitation này). |
| **C12** | Trải nghiệm vẽ/kéo trực tiếp trên Admin UI trình duyệt | **NOT VERIFIED** | API `/api/jobs/<id>/confirm-geometry` đã kiểm toán code/unit test; thao tác vẽ canvas thực tế trên trình duyệt chưa chạy trong phạm vi audit READ-ONLY này. |

---

## 3. Kết quả thực nghiệm & kiểm tra trực quan 4 video thật

| Video | Độ phân giải / Thời lượng | YOLO-A / B / D | Signal ROI (Trực quan) | Lane & Direction | Stop-Line (Trực quan) | Trạng thái cuối | Thời gian |
|---|---|---|---|---|---|---|---|
| **`cctv_6s_h264.mp4`** | `768×576` / `6.0s` (96f) | `78` / `48 (red)` / `50` (rác `0.042`) | `[666,73,707,218]` `estimated (0.711)` — **ĐÚNG ĐÈN ĐỎ** | `lane=null`, `dir=None` (`left:2, right:1, up:1`) | Hough `[404,470,578,470]` `candidate (0.194)` — **ĐÚNG VẠCH DỪNG THẬT** | `NEEDS_CONFIRMATION` (`ready=False`) | `7.30s` |
| **`giao_thong_nga_tu.mp4`** | `552×466` / `1.73s` (52f) | `284` / `28 (red)` / `4` (`0.0162`) | `[488,0,551,146]` `estimated (0.966)` — **ĐÚNG ĐÈN ĐỎ** (+1 box giả lên người đi xe máy) | `lane=null`, `dir=None` (`left:2, up:1`; 18 xe dừng đèn đỏ) | Hough `[91,432,480,432]` `candidate (0.308)` — **ĐÚNG VẠCH DỪNG THẬT** (không nhầm vạch ngựa vằn) | `NEEDS_CONFIRMATION` (`ready=False`) | `5.74s` |
| **`Download.mp4`** | `768×576` / `15.1s` (452f) | `378` / `3 (green)` / `137` (`0.5691` lệch làn) | `null` `candidate (0.498)` — **SAI/BỎ SÓT ĐÈN ĐỎ GÓC TRÊN PHẢI** (2 box giả trên đường) | `lane=validated (0.795)` **KHỚP LÀN LÊN**; `dir=candidate (0.858)` (`up:19, left:10` → `0.594<0.60`) | `null` `unknown (0.0)` — **3 cụm crosswalk hồng giả** chặn vạch dừng thật | `NEEDS_CONFIRMATION` (`ready=False`) | `8.29s` |
| **`test_traffic.mp4`** | `3840×2160` 4K / `8.29s` (497f) | `291` / `13 (8g, 5r)` / `13` (mép đáy `0.1496`) | `null` `candidate (0.454)` — **CHẶN AN TOÀN 7 BOX GIẢ** (trời, Gigamall, biển hiệu) | `lane=null`, `dir=None` (`left:8, right:8, up:3, down:3` → `0.364`) | `null` `unknown (0.0)` — **KHÔNG CÓ VẠCH DỪNG TRONG KHUNG HÌNH** (1 crosswalk giả bọc hàng xe máy) | `NEEDS_CONFIRMATION` (`ready=False`) | **`36.04s`** |

**Bằng chứng ảnh overlay đã kiểm tra trực quan bằng mắt:**
- [cctv_6s_h264_overlay_f50.png](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/overlays/cctv_6s_h264_overlay_f50.png)
- [giao_thong_nga_tu_overlay_f27.png](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/overlays/giao_thong_nga_tu_overlay_f27.png)
- [Download_overlay_f235.png](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/overlays/Download_overlay_f235.png)
- [test_traffic_overlay_f259.png](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/overlays/test_traffic_overlay_f259.png)

---

## 4. Kiểm tra phạm vi Unit Tests hiện tại

| Test Suite | Kết quả chạy độc lập | Giới hạn kiểm thử phát hiện được |
|---|---|---|
| `tests/test_media_analysis_context.py` | **26/26 PASS** | Toàn bộ 26 test dùng quỹ đạo, bounding box, và vạch kẻ **tổng hợp (synthetic/mock)** — chứng minh tốt logic cổng an toàn nhưng không phản ánh domain thật của YOLO-B/D hay cảnh đèn đỏ ít xe chạy. |
| `tests/test_stop_line_geometry.py` | **5/5 PASS** | Dùng mask tổng hợp hình chữ nhật/chéo; không kiểm tra chất lượng suy luận của `models/yoloD/best.pt`. |
| `tests/test_phase4b_pipeline.py` | **20/20 PASS** (chạy qua `unittest discover -s tests`) | Kiểm tra tích hợp API/RBAC/confirmation flow; lưu ý khi chạy trực tiếp theo module path ngoài thư mục `tests/` báo `ModuleNotFoundError: _test_support` nếu không thêm `tests` vào `PYTHONPATH`. |

---

## 5. Phân tích nguyên nhân gốc rễ (Phân tách Model vs Thuật toán vs Đầu vào)

1. **Nguyên nhân từ Model AI (`YOLO-B`, `YOLO-D`):**
   - `YOLO-D`: Domain mismatch nghiêm trọng trên cả 4 video thật (`0/4` đạt yêu cầu).
   - `YOLO-B`: Bỏ sót đèn đỏ lớn có bộ đếm giây `58` trên `Download.mp4` (`3/24` frame green, `0` red) và phát sinh false-positive trên trời/logo/biển hiệu ở video 4K `test_traffic.mp4`.
2. **Nguyên nhân từ Thuật toán Hình học (`source/media_analysis.py` & `app.py`):**
   - **Nghịch lý video đèn đỏ ít xe chạy:** Trên clip vi phạm vượt đèn đỏ (`cctv_6s_h264`, `giao_thong_nga_tu`), đa số xe **tuân thủ và dừng lại**, chỉ 1–2 xe vi phạm di chuyển → không thể đạt `>= 3` (làn) hay `>= 8` (hướng) quỹ đạo di chuyển → khóa chéo làm tụt điểm cả `signal_roi` (dù đạt `0.966`) và Hough `stop_line` (dù nằm đúng vạch thật).
   - **Đánh giá hướng toàn cục thay vì theo approach:** `Download.mp4` có `19` quỹ đạo `up` trong corridor chính (`conf=0.858`), nhưng bị kéo xuống `19/32 = 0.594 < 0.60` vì cộng chung `10` xe chạy ngang `left` ở nhánh khác.
   - **Deadlock ngưỡng `AUTO_CONFIRMED` (`>= 0.85` cho cả 5 thành phần)** + **`direction_vector` luôn là `None`**.
   - **Crosswalk detector tạo false-positive diện rộng** trên `Download.mp4` (`3` cụm hồng) và `test_traffic.mp4` (`1` cụm bọc hàng xe máy).
   - **Finding S2 (False Negative ở Public Analysis):** `vehicle_detection_roi` tính từ 24 frame mẫu được nạp thẳng vào `DetectionFilter` dù chưa xác nhận, cắt mất `25%` lề phải trên `cctv_6s_h264.mp4`.
   - **Finding S1 (`signal_roi_confirmed`):** Cờ `signal_roi_confirmed` ở `app.py:3419-3425` chưa gắn chặt với `decision_state in {"AUTO_CONFIRMED", "ADMIN_CONFIRMED"}`.
   - **Độ trễ 4K:** `write_geometry_artifacts()` re-encode toàn bộ video (`36.04s` trên `test_traffic.mp4`) và JSON thiếu `input_video_sha256` + timestamp.
3. **Nguyên nhân từ Giới hạn Đầu vào (Input Video Limitation):**
   - `test_traffic.mp4` quay rộng toàn cảnh ngã tư Gigamall đông đúc 4 hướng, không có vạch dừng trong khung hình — đây là giới hạn hợp lệ của video đầu vào, hệ thống **bắt buộc phải từ chối tự động xác nhận** và đã làm đúng.

---

## 6. Trả lời trực tiếp 6 câu hỏi chốt kiểm toán

1. **AutoGeometry hiện đã sẵn sàng để tự động chạy hoàn toàn (`AUTO_CONFIRMED`) trên video upload chưa?**
   → **CHƯA.** `0/4` video thật đạt `AUTO_CONFIRMED`. Tuy nhiên, ở mô hình **Assisted AutoGeometry + Admin Confirmation** (tự đề xuất geometry cho Admin kiểm tra 1 bước trước khi bật giám sát vi phạm), hệ thống đã có nền tảng an toàn vững chắc và chỉ cần các bản vá hẹp trong Task 08B.
2. **Thành phần nào `PASS`, `PARTIAL`, `FAIL`, `NOT VERIFIED`?**
   → **`PASS` (2):** Tách biệt Upload vs Live Camera; An toàn Pipeline & Admin Confirmation (fail-closed).  
   → **`PARTIAL` (7):** Road ROI; Lane Polygon; Vehicle Direction; Traffic Signal ROI; OpenCV Hough Stop-Line Fallback; Decision Gate; Artifacts & Reproducibility.  
   → **`FAIL` (1):** YOLO-D Stop-Line Segmentation (`0/4` dùng được trên video thật).  
   → **`NOT VERIFIED` (2):** Hiệu chuẩn confidence trên tập Ground Truth hình học gán nhãn; thao tác vẽ canvas trực tiếp trên Admin UI trình duyệt.
3. **Lỗi chính thuộc về model, thuật toán hình học hay video đầu vào?**
   → **Cả 3, có thể phân tách rõ:** Model chịu trách nhiệm chính cho `YOLO-D` (`0/4`) và `YOLO-B` miss trên `Download.mp4`; Thuật toán hình học chịu trách nhiệm cho khóa chéo trên video đèn đỏ ít xe chạy, gộp direction toàn cục, thiếu `direction_vector`, false-positive crosswalk, và lọc ROI chưa xác nhận ở Public Analysis; Đầu vào chịu trách nhiệm cho `test_traffic.mp4` (không có vạch dừng, giao thông 4 hướng).
4. **Hệ thống hiện có an toàn trước nguy cơ báo vi phạm sai khi AutoGeometry chưa chắc chắn không?**
   → **CÓ (`PASS`).** Cơ chế fail-closed được khóa ở nhiều tầng (`is_violation_ready`, `StopLineConfig.enabled`, `persist_events`, trạng thái `needs_confirmation`, `@require_admin_api`). `0` vi phạm giả và `0` bản ghi DB production bị tạo khi geometry chưa xác nhận.
5. **Trước mốc đóng băng 27–28/11/2026, nên giữ nguyên gì và chỉ sửa gì ở Task 08B?**
   → **Giữ nguyên 100%:** toàn bộ checkpoint YOLO-A/B/C/D, OCR (Task 06A–06C), Validator (Task 07A–07D), Violation Engine lõi, RBAC, DB schema, và cổng fail-closed.  
   → **Chỉ sửa hẹp trong Task 08B** (chi tiết trong [next_task_recommendation.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/next_task_recommendation.md)): (P0) đánh giá direction theo approach + sinh `direction_vector`; bỏ lọc cứng `DetectionFilter` bằng `vehicle_detection_roi` chưa xác nhận; tháo khóa chéo pre-fill cho Signal ROI & Hough stop-line trên clip đèn đỏ ít xe chạy (vẫn giữ `NEEDS_CONFIRMATION`); đồng bộ `signal_roi_confirmed` + lưu `signal_class_counts`; (P1) tối ưu tốc độ overlay 4K + thêm `input_video_sha256`; giảm false-positive crosswalk clusters.
6. **Đánh giá mức độ sẵn sàng bảo vệ đồ án hiện tại?**
   → **Sẵn sàng mức Trung bình – Khá** nếu trình bày trung thực kiến trúc là **"Assisted AutoGeometry với cơ chế Fail-Closed & Admin Confirmation"** (và sẽ đạt mức **Tốt** ngay sau khi hoàn tất Task 08B hẹp trong 1–2 ngày tới). **Tuyệt đối không** tuyên bố là "tự động nhận diện hình học 100% không cần con người" vì bằng chứng `0/4 AUTO_CONFIRMED` và `YOLO-D 0/4` sẽ dễ bị hội đồng phản biện bác bỏ.

---

## 7. Xác nhận toàn vẹn READ-ONLY

Toàn bộ `38` tệp tin được bảo vệ (`app.py`, `source/*`, `tests/*`, `templates/index.html`, `models/yoloA..D/best.pt`, `data/traffic_evidence.db`) đã được đối chiếu SHA-256 trước và sau kiểm toán — xem chi tiết tại [sha256_verification.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08a_autogeometry_audit/sha256_verification.txt). Task 08A dừng tại đây theo đúng chỉ thị; **chưa thực hiện Task 08B**.

