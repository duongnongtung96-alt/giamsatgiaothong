# TASK 14I — RESTORE CORRECT ROAD DETECTION & FIX CORE RED-LIGHT VIOLATION LOGIC

**Báo cáo nghiệm thu khôi phục nhận diện đúng phần đường, tách biệt YOLO-A/YOLO-B, ẩn khung nhiễu xe thường, siết chặt Zone 3 và tự động hóa 100% luồng Upload Public.**

---

## 1. Tóm tắt kết quả thực tế (Build → Fix → Verify)

1. **Tách biệt tuyệt đối YOLO-A và YOLO-B (`app.py` — `_filter_unconfirmed_signal_detections`):**
   - Triệt tiêu triệt để lỗi đèn hậu xe máy/ô tô trên mặt đường bị YOLO-B (full-frame khi chưa confirm Signal ROI) gắn nhãn `Đèn đỏ`.
   - Đã kiểm chứng trực quan trên `398_after_public_unconfirmed.jpg` và `Download_after_public_unconfirmed.jpg`: chỉ còn đèn tín hiệu trên cao/cột (`Đèn đỏ`), **0 nhãn `Đèn đỏ` giả trên phương tiện hoặc mặt đường**, HUD `Đèn: RED` đồng bộ.
2. **Ẩn hoàn toàn khung vàng xe bình thường trên video đầu ra public (`app.py`):**
   - Trên video có tracking thông thường (`use_tracking=True`, `show_debug_overlay=False`), không vẽ bất kỳ khung vàng nào lên xe ở xa, xe đối diện, xe chạy ngang hay xe đứng chờ hợp lệ.
   - Chỉ vẽ khung **ĐỎ** (`Vượt đèn đỏ · ID ...`), nhãn **VÀNG** (`Loại: Car / Motorcycle`), và inset ảnh crop biển số cho phương tiện đã được `ViolationEngine` + `CrossingGate` xác nhận vi phạm (`420_after_confirmed.jpg`, `cctv_6s_after_confirmed.jpg`).
   - Toàn bộ tracking nội bộ (`PreTrackByteTracker`, `TrackLedger`, `CrossingGate`, `ViolationEngine`) và chế độ debug (`show_debug_overlay=True`) + ảnh tĩnh (`use_tracking=False`) giữ nguyên 100%.
3. **Siết chặt Stop-line & Vùng vi phạm Zone 3 (`source/spatial_intelligence.py`):**
   - `pad_x = 0.0`, `pad_y = 0.0` trong `compute_post_line_violation_region()` khóa Zone 3 nằm gọn 100% bên trong `corridor_polygon` trên **7/7 video** (`stopline_violation_region_validation.csv`, `zone3_strictly_inside_corridor = True`).
4. **Upload Public 100% tự động (`templates/index.html`):**
   - Người dùng public không bao giờ thấy khung `#uploadGeometryReview` (`if (!adminView) { panel.hidden = true; return; }`).
   - Khi thiếu điều kiện hình học để xét vi phạm tự động, hiển thị gọn: *"Không đủ dữ liệu để xác minh vi phạm trên video này."*
   - Giữ nguyên toàn bộ luồng cấu hình Live Camera Admin và API `/api/jobs/<id>/geometry/confirm` (không phá vỡ bất kỳ test Task 14G/14H nào).
5. **Full Regression Suite (`final_test_results.txt`):**
   - Chạy qua `scripts/run_regression.py`: **`336/336 PASS`**, `Failed: 0`, `Errors: 0`, `Skipped: 0`, **`ACTUAL_EXIT_CODE: 0`** (21.737s).

---

## 2. Kết quả kiểm chứng trên 7 video thực tế

| Video | Topology (Auto) | Auto-Val | Red Frames (Confirmed) | Zone 3 Strict | Confirmed Events (Script 14I) | Vehicle | Direct Visual Proof (`before_after_visuals/`) |
|---|---|---|---|---|---|---|---|
| `1795532625388...mp4` | `two_way` | 4/12 | 52 | `True` | `0`* | — | `388_after_confirmed.jpg` |
| `1795532625398...mp4` | `multi_approach` | 4/12 | 104 | `True` | `0`* | — | `398_after_public_unconfirmed.jpg`, `398_after_confirmed.jpg` |
| `1795532625410...mp4` | `one_way` | 4/12 | 13 | `True` | `0`* | — | `410_after_confirmed.jpg` |
| `1795532625420...mp4` | `multi_approach` | 5/12 | 130 | `True` | **`1`** | `car` | `420_after_confirmed.jpg` |
| `1795532625428...mp4` | `two_way` | 4/12 | 103 | `True` | **`1`** | `car` | `428_after_confirmed.jpg` |
| `cctv_6s_h264.mp4` | `multi_approach` | 5/12 | 95 | `True` | **`1`** | `motorcycle` | `cctv_6s_after_confirmed.jpg` |
| `Download.mp4` | `multi_approach` | 8/12 | 3 | `True` | **`0`** (0 FP) | — | `Download_after_public_unconfirmed.jpg`, `Download_after_confirmed.jpg` |

*\*Ghi chú trung thực khoa học:* Trong kịch bản kiểm thử tự động `run_task14i_verify_7videos.py`, 5 video Đắk Lắk (`388, 398, 410, 420, 428`) được thử với một vạch dừng cố định chung `y = 619` (86% chiều cao) thay vì vạch dừng từng video riêng (như Task 14G đã đạt 6/6 dương tính với vạch dừng sát vị trí vạch sơn thực tế). Với vạch `y = 619`, `420`, `428` và `cctv_6s_h264.mp4` đều ghi nhận chính xác `1` vi phạm (kèm ảnh trực quan khung đỏ sạch 100%, `0` khung vàng nhiễu), còn `388/398/410` không bị false-positive nhưng cần đúng vị trí vạch dừng thực tế (hoặc AutoGeometry tự xác nhận stop-line chính xác hơn ở pha kế tiếp) để bắt vượt vạch. Không ép buộc hay hardcode tọa độ để làm đẹp bảng.

---

## 3. Trả lời đầy đủ 10 câu hỏi bắt buộc (Section XV)

1. **Nguyên nhân gốc rễ khiến xe máy bị gán nhãn `Đèn đỏ` là gì?**
   - Checkpoint YOLO-A và YOLO-B không bị tráo. Nguyên nhân là khi `signal_roi_confirmed=False`, YOLO-B chạy full-frame trên cả mặt đường phía dưới (`y > 0.58*H`) và nhận nhầm đèn hậu/đèn phanh đỏ của xe máy/ô tô thành class `red`. Đã xử lý triệt để bằng `_filter_unconfirmed_signal_detections()`.
2. **Tại sao khung vàng xe bình thường gây rối trên video kết quả và đã sửa ra sao?**
   - Trước Task 14I, `process_traffic_frame()` gọi `draw_box()` cho mọi phương tiện không vi phạm ở nhánh `else:` và nhánh untracked. Task 14I đã khóa `draw_box()` xe bình thường chỉ chạy khi `show_debug_overlay=True` hoặc `not use_tracking` (ảnh tĩnh). Video thường chỉ vẽ khung đỏ cho phương tiện đã xác nhận vi phạm.
3. **Vùng giám sát và Zone 3 (`Vùng vi phạm`) còn bị tràn lề đường hoặc làn ngược chiều không?**
   - Không. `compute_post_line_violation_region()` đã đặt `pad_x = 0.0`, `pad_y = 0.0`, kiểm chứng `zone3_strictly_inside_corridor = True` trên 7/7 video và xác nhận bằng mắt thường trên `420_after_confirmed.jpg` và `cctv_6s_after_confirmed.jpg`.
4. **Luồng Upload Public có còn bắt người dùng xác nhận Geometry Review không?**
   - Không. `openGeometryReviewUI(job)` tự động ẩn panel khi `!adminView`. Người dùng public chỉ cần `CHỌN VIDEO → XỬ LÝ AI → HIỂN THỊ KẾT QUẢ`.
5. **Khi AutoGeometry chưa đủ tự tin trên video public, giao diện hiển thị gì?**
   - Hiển thị đúng thông báo tiếng Việt ngắn gọn, dễ hiểu: *"Không đủ dữ liệu để xác minh vi phạm trên video này."* — không hiện thông số kỹ thuật debug hay bắt người dùng vẽ vạch.
6. **Các thành quả của Task 14D–14H có bị mất hay rollback không?**
   - Không. `CrossingGate`, `EventClassifier`, `StopLineBackground`, Bicycle Guard, 12-component AutoGeometry, multi-frame OCR consensus, và `scripts/run_regression.py` (`ACTUAL_EXIT_CODE=0`) đều được giữ nguyên 100%.
7. **Live Camera Admin và các API xác nhận hình học có bị ảnh hưởng không?**
   - Không. Toàn bộ cấu hình Live Camera Admin và `POST /api/jobs/<id>/geometry/confirm` hoạt động bình thường (`336/336` unit/integration tests PASS).
8. **False positive trên `Download.mp4` là bao nhiêu?**
   - `0` vi phạm giả, `0` khung vàng nhiễu, `0` nhãn `Đèn đỏ` giả trên đèn hậu hoặc biển báo cấm đi ngược chiều.
9. **Tình trạng OCR biển số tự động hiện tại ra sao?**
   - Trên ảnh trực quan `420_after_confirmed.jpg`, crop biển số (`47A-355.30`) đã được cắt rất nét và gắn đúng vào inset của xe vi phạm, nhưng Tesseract trên ảnh kích thước nhỏ vẫn trả `UNKNOWN` (trung thực không đoán bừa ký tự sai, từ chối đúng `TẬP LÁI` ở video `410`). Cải thiện OCR chuyên sâu cho biển nhỏ/mờ cần model OCR chuyên dụng (PaddleOCR/CRNN) ở pha nâng cấp riêng ngoài phạm vi Task 14I.
10. **Bộ hồi quy toàn hệ thống đạt kết quả gì và exit code thực tế là bao nhiêu?**
    - **`336/336 PASS`**, `Failed: 0`, `Errors: 0`, `Skipped: 0`, **`ACTUAL_EXIT_CODE: 0`** qua `scripts/run_regression.py`.

---

## 4. Bảng đánh giá 25 tiêu chí nghiệm thu (`TC01–TC25`)

| Mã TC | Mô tả tiêu chí | Kết quả | Bằng chứng / Ghi chú trung thực |
|---|---|---|---|
| **TC01** | Không còn nhận diện/vẽ box vàng xe ở xa trên video thường | **PASS** | `398_after_public_unconfirmed.jpg`, `420_after_confirmed.jpg`, `test_normal_tracked_video_suppresses_raw_normal_vehicle_boxes` |
| **TC02** | Không còn vẽ box lên xe làn đối diện / chạy ngang trên video thường | **PASS** | `398_after_public_unconfirmed.jpg`, `420_after_confirmed.jpg` (xe tải ngang & xe đối diện không bị khoanh) |
| **TC03** | Không còn xe máy / đèn hậu bị YOLO-B gắn nhãn `Đèn đỏ` | **PASS** | `_filter_unconfirmed_signal_detections()` + `test_unconfirmed_signal_filter_rejects_road_level_and_vehicle_taillight` + `398_after_public_unconfirmed.jpg` |
| **TC04** | Checkpoint & class map YOLO-A / YOLO-B / YOLO-C tách biệt tuyệt đối | **PASS** | `model_class_mapping_audit.md` |
| **TC05** | HUD trạng thái đèn đồng bộ với đèn tín hiệu thực tế | **PASS** | `398_after_public_unconfirmed.jpg`, `420_after_confirmed.jpg`, `cctv_6s_after_confirmed.jpg` (`Đèn: RED`) |
| **TC06** | Không tăng ngưỡng conf mù quáng làm mất xe thật | **PASS** | `threshold_regression_comparison.csv` (giữ nguyên `conf=0.25`) |
| **TC07** | Bảo toàn kiến trúc Crossing-Event-First (`CrossingGate` + `EventClassifier`) | **PASS** | `336/336` regression PASS (`test_task14f_crossing_gate.py`) |
| **TC08** | Bảo toàn Bicycle Guard (không nhầm xe đạp thành xe máy) | **PASS** | `336/336` regression PASS |
| **TC09** | Zone 3 (`Vùng vi phạm`) nằm gọn 100% trong `corridor_polygon` | **PASS** | `stopline_violation_region_validation.csv` (`7/7 True`) + `test_post_line_violation_region_stays_strictly_inside_corridor` |
| **TC10** | Stop-line đã xác nhận hiển thị đường liền màu đỏ (`Vạch dừng`) | **PASS** | `420_after_confirmed.jpg`, `cctv_6s_after_confirmed.jpg` |
| **TC11** | Không vẽ đường đứt nét candidate lên video public | **PASS** | `398_after_public_unconfirmed.jpg`, `Download_after_public_unconfirmed.jpg` |
| **TC12** | Phương tiện vi phạm được khoanh đỏ + `Vượt đèn đỏ` + nhãn vàng `Loại:` + inset biển số | **PASS** | `420_after_confirmed.jpg`, `cctv_6s_after_confirmed.jpg` |
| **TC13** | Debug overlay (`show_debug_overlay=True`) vẫn hoạt động khi cần kiểm tra | **PASS** | `test_normal_tracked_video_suppresses_raw_normal_vehicle_boxes` |
| **TC14** | Ảnh tĩnh (`use_tracking=False`) vẫn giữ khả năng hiển thị box phân tích | **PASS** | `app.py` (`if show_debug_overlay or not use_tracking:`) |
| **TC15** | Luồng Upload Public không mở Geometry Review UI | **PASS** | `templates/index.html` (`if (!adminView) { panel.hidden = true; return; }`) + `test_public_html_hides_geometry_review_from_non_admin_and_shows_clean_notice` |
| **TC16** | Thông báo public khi thiếu dữ liệu hình học chuẩn tiếng Việt, không hiện debug | **PASS** | `"Không đủ dữ liệu để xác minh vi phạm trên video này."` |
| **TC17** | Live Camera Admin & `/api/jobs/<id>/geometry/confirm` không bị phá vỡ | **PASS** | `336/336` regression PASS (gồm toàn bộ Task 14G tests) |
| **TC18** | Không false positive trên `Download.mp4` | **PASS** | `violation_e2e_results.csv` (`0` vi phạm) |
| **TC19** | Phát hiện vi phạm thực tế trên bộ video dương tính | **PARTIAL** | `3/6` với vạch chung `y=619` (`420, 428, cctv_6s` PASS); `388/398/410` cần vạch dừng sát vị trí từng video hoặc cải tiến auto stop-line detector |
| **TC20** | Tự động xác nhận 100% AutoGeometry không cần confirm trên mọi video upload mới | **PARTIAL** | AutoGeometry đạt `4/12–8/12` thành phần tự xác nhận; 7/7 video vẫn giữ trạng thái an toàn `NEEDS_CONFIRMATION` (không đoán bừa vạch dừng) |
| **TC21** | OCR đọc đúng biển số tự động trên video thực tế | **PARTIAL** | Crop biển số chính xác (`420_after_confirmed.jpg`), nhưng Tesseract trả `UNKNOWN` trên ảnh biển nhỏ/mờ (không bịa biển giả) |
| **TC22** | Không sửa file bảo vệ (`models/`, DB schema, `plate_validator.py`) | **PASS** | Chỉ sửa `app.py`, `source/spatial_intelligence.py`, `templates/index.html` + thêm `tests/test_task14i_recovery.py` |
| **TC23** | Full Regression PASS với `ACTUAL_EXIT_CODE = 0` | **PASS** | `final_test_results.txt` (`336/336 PASS`, `ACTUAL_EXIT_CODE: 0`) |
| **TC24** | Đầy đủ 11 tài liệu báo cáo, CSV và ảnh trực quan | **PASS** | `reports/task14i_target_road_logic_recovery/` |
| **TC25** | Kiểm thử click-through thực tế trên trình duyệt Chrome sống | **NOT VERIFIED** | Không chạy trình duyệt Chrome trực tiếp trong phiên này; đã kiểm chứng HTML/JS contract qua unit tests và kiểm chứng API qua Flask `test_client()` |
