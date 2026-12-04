# BÁO CÁO KẾT QUẢ — TASK 08B: CONTROLLED AUTOGEOMETRY FIX
## Sửa có kiểm soát các điểm nghẽn AutoGeometry đã xác minh từ Task 08A

- **Ngày thực hiện:** 23/11/2026 | **Mốc đóng băng:** 27–28/11/2026 | **Hạn nộp:** 07/12/2026  
- **Backup trước sửa:** `.codex_backups/task08b_before/` (`6` tệp)  
- **Phạm vi chỉnh sửa thực tế:** Chỉ **2 tệp production** ([media_analysis.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/source/media_analysis.py), [app.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/app.py)) và **1 tệp test mới** ([test_task08b_autogeometry_fixes.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/tests/test_task08b_autogeometry_fixes.py)).  
- **Bảo vệ dữ liệu & chống hồi quy:**
  - `SHA-256`: **`36/36` tệp bảo vệ MATCH**, `0` sai lệch ngoài kế hoạch (`models/yoloA..D/best.pt`, `data/traffic_evidence.db`, `source/plate_validator.py`, `templates/index.html`, toàn bộ artifact Task 08A giữ nguyên 100%).
  - Kiểm thử tự động: **`198/198 PASS`** (`190/190` bộ hồi quy Task 07D + `8/8` test mới Task 08B, exit code `0`).

---

## 1. Tóm tắt đánh giá theo từng hạng mục (PASS / PARTIAL / FAIL / NOT VERIFIED)

| Hạng mục | Đánh giá | Tóm tắt bằng chứng kiểm thử & 4 video thật |
|---|---|---|
| **P0-1: Tách điều kiện xác nhận các thành phần hình học** | **PARTIAL** | Đã loại bỏ `lane_roi` khỏi vai trò điều kiện bắt buộc duy nhất. Trên `giao_thong_nga_tu.mp4`, `signal_roi` tự nâng lên **`validated (0.966)`** (`independent_validation_used=True`, `{"red": 24}`) dù `lane_roi=None`. Hough stop-line trên `cctv_6s_h264` (`0.194 → 0.662`) và `giao_thong_nga_tu` (`0.308 → 0.680`) phản ánh đúng độ ổn định vị trí/hướng và vẫn giữ **`candidate`** vì thiếu quan hệ hướng xe. Ngoài ra đã vá lỗi thật trong `decision_state` (khi một số trường `validated` và các trường còn lại `unknown` trước đây bị rơi nhầm về `INSUFFICIENT_DATA` thay vì `NEEDS_CONFIRMATION`). Còn hạn chế: `cctv_6s_h264` signal vẫn ở `estimated (0.727 < 0.80)` do YOLO-B confidence vừa phải (không hạ ngưỡng tùy tiện). |
| **P0-2: Direction theo từng corridor** | **PARTIAL** | Đã nhóm quỹ đạo đa frame thành `corridor_directions` theo từng luồng hướng độc lập (giữ nguyên cả corridor phụ, mỗi corridor có `direction`, `track_count`, `frame_count`, `corridor_agreement`, `status`, `direction_vector`; corridor yếu giữ `pending`, không bị corridor mạnh tự xác nhận). **PASS** trên test đa nhánh và hỗn loạn. Tuy nhiên trên video thật `Download.mp4`, `19` quỹ đạo `up` tách thành các sub-corridor hẹp (`6+5+5+2+1` xe máy) có phần đầu trên cắt qua vùng xe `left` đi ngang ngã tư (`agree=0.545`), nên `allowed_direction` vẫn ở `candidate (0.841)` thay vì tự nâng lên `validated`. |
| **P0-3: Sinh và chuẩn hóa `direction_vector`** | **PASS** | Đã bổ sung `_compute_direction_vector_from_tracks()` tạo vector đoạn có hướng `[x1, y1, x2, y2]` theo đúng quy ước pixel ảnh nguồn của `validate_confirmed_geometry()` và JSON artifact, đồng thời kiểm tra độ thẳng đường đi (`>=0.65`) và độ nhất quán vector (`>=0.70`). Trên `Download.mp4` sinh đúng `[433, 295, 411, 227]` (hướng `up`); trên `cctv_6s_h264`, `giao_thong_nga_tu`, `test_traffic` giữ trung thực `null`. |
| **P0-4: Siết điều kiện `signal_roi_confirmed` (`app.py`)** | **PASS** | Đã xóa nhánh `or geometry_status["signal_roi"] in {"confirmed", "validated"}` trong `app.py`. Trên `4/4` video thật ở trạng thái `NEEDS_CONFIRMATION` (kể cả `giao_thong_nga_tu.mp4` nơi `signal_roi=validated`), `e2e_signal_roi_confirmed = False`. Live Camera (`source_mode="camera"`, `_live_camera_processor`) và `ADMIN_CONFIRMED` vẫn giữ nguyên `signal_roi_confirmed = True`. |
| **P1: `vehicle_detection_roi` & chống False Negative (`app.py`)** | **PASS** | Khi upload chưa xác nhận (`NEEDS_CONFIRMATION`/`INSUFFICIENT_DATA`), `process_video()` không nạp `vehicle_detection_roi` / `corridor_rois` chưa xác nhận vào `DetectionFilter` (`e2e_enforced_detection_roi = null` trên `4/4` video → xe hợp lệ ở `25%` lề phải `cctv_6s_h264.mp4` không còn bị loại). Khi upload `ADMIN_CONFIRMED` hoặc Live Camera, vùng ROI Admin tiếp tục lọc chặt và chặn xe ngoài vùng giám sát. |
| **Mục H: YOLO-D & Hough fallback** | **PASS** (an toàn fallback) / **FAIL** (bản thân model YOLO-D) | YOLO-D không được sửa/train lại theo quy định và tiếp tục `0/4` đạt trên video thật; mọi mask nhiễu/mép khung (`frame_border_edge`) đều bị loại và không bao giờ ghi đè Hough; Hough không tự nâng lên `confirmed` khi thiếu quan hệ hướng xe. |
| **Hiệu chuẩn Confidence trên GT thật / Browser Canvas UX** | **NOT VERIFIED** | Nằm ngoài phạm vi Task 08B (không tự tuyên bố `PASS`). |

---

## 2. So sánh Trước / Sau Task 08B trên 4 video thực tế (DB tạm cô lập)

| Video | `decision_state` (Trước → Sau) | `signal_roi` (Trước → Sau) | `lane_roi` & `direction` (Trước → Sau) | `direction_vector` (Trước → Sau) | `stop_line` (Trước → Sau) | E2E `sig_conf` / `roi` / `viol` / `DB` / `YC` / `OCR` |
|---|---|---|---|---|---|---|
| **`cctv_6s_h264.mp4`** | `NEEDS_CONFIRMATION` → `NEEDS_CONFIRMATION` (`ready=False`) | `estimated (0.711)` → `estimated (0.727)` (`red:48`) | `lane=unknown`, `dir=candidate(0.0)` (`3` corridor `pending`) | `null` → `null` | `candidate (0.194)` → **`candidate (0.662)`** `[opencv_hough]` | `False` / `null` / `0` / `0` / `0` / `0` |
| **`giao_thong_nga_tu.mp4`** | `NEEDS_CONFIRMATION` → `NEEDS_CONFIRMATION` (`ready=False`) | `estimated (0.966)` → **`validated (0.966)`** (`red:24`, độc lập) | `lane=unknown`, `dir=candidate(0.0)` (`2` corridor `pending`) | `null` → `null` | `candidate (0.308)` → **`candidate (0.680)`** `[opencv_hough]` | **`False`** / `null` / `0` / `0` / `0` / `0` |
| **`Download.mp4`** | `NEEDS_CONFIRMATION` → `NEEDS_CONFIRMATION` (`ready=False`) | `candidate (0.498)` → `candidate (0.563)` (`green:1`) | `lane=validated(0.795)`; `dir=candidate(0.841)`; `9` corridors (`left:10` + `up:6/5/5`) | `null` → **`[433, 295, 411, 227]`** (`up`) | `unknown (0.0)` → `unknown (0.0)` | `False` / `null` / `0` / `0` / `0` / `0` |
| **`test_traffic.mp4`** | `NEEDS_CONFIRMATION` → `NEEDS_CONFIRMATION` (`ready=False`) | `candidate (0.454)` → **`candidate (0.373)`** (lọc nhiễu tốt hơn) | `lane=unknown`, `dir=candidate(0.0)` (`7` corridor hỗn loạn `pending`) | `null` → `null` | `unknown (0.0)` → `unknown (0.0)` | `False` / `null` / `0` / `0` / `0` / `0` |

**Lưu ý trung thực:** Cả `4/4` video tiếp tục giữ `NEEDS_CONFIRMATION` (`is_violation_ready = False`), `0` vi phạm giả, `0` dòng ghi DB tạm, `0` lời gọi YOLO-C và `0` lời gọi Tesseract. Không có ngưỡng nào bị nới lỏng tùy tiện để ép tăng số lượng `AUTO_CONFIRMED`.

---

## 3. Lỗi còn mở & rủi ro cần ghi nhận

1. **Model `YOLO-D` (`models/yoloD/best.pt`):** Vẫn ở trạng thái **FAIL** (`0/4` video thật dùng được); được giữ nguyên checkpoint theo nguyên tắc bảo vệ trước mốc đóng băng.
2. **Model `YOLO-B` trên `Download.mp4`:** Tiếp tục bỏ sót đèn đỏ + bộ đếm giây `58` ở góc trên phải (`3` detection green trên 24 frame).
3. **Crosswalk cluster giả trên `Download.mp4`:** Vẫn triệt tiêu vạch dừng thật phía dưới vạch người đi bộ (nằm ngoài phạm vi P0 hẹp của Task 08B).
4. **Phân mảnh sub-corridor trên `Download.mp4`:** `19` quỹ đạo xe máy hướng `up` bị tách theo độ rộng hẹp của xe máy thành `6+5+5+2+1` sub-corridor, khiến sub-corridor dẫn đầu chỉ có `6` track và bị vùng giao cắt phía trên với nhánh `left` hạ `corridor_agreement` xuống `0.545`.
5. **Hiệu chuẩn confidence & độ trễ 4K:** Confidence vẫn là điểm heuristic chưa hiệu chuẩn trên tập GT hình học gán nhãn; xử lý full video 4K `test_traffic.mp4` vẫn tốn thời gian lớn (~39.8s AutoGeometry, ~523s full E2E trên CPU).

---

## 4. Danh mục 10 deliverables bắt buộc (`reports/task08b_autogeometry_fix/`)

1. [task08b_report.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/task08b_report.md)
2. [task08b_report.json](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/task08b_report.json)
3. [change_log.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/change_log.md)
4. [before_after_comparison.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/before_after_comparison.csv)
5. [four_video_e2e_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/four_video_e2e_results.csv)
6. [geometry_component_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/geometry_component_results.csv)
7. [test_results.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/test_results.txt)
8. [pipeline_safety_results.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/pipeline_safety_results.md)
9. [sha256_verification.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/sha256_verification.txt)
10. [rollback_instructions.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task08b_autogeometry_fix/rollback_instructions.md)

**Điều kiện dừng:** Task 08B dừng hoàn toàn tại đây; không tự triển khai Task 08C, không chỉnh sửa UI hay database, không tuyên bố toàn hệ thống đã hoàn thiện.
