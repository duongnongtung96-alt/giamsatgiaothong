# TASK 14E — ROAD SCOPE FILTERING, STOP-LINE VISUALIZATION & VIOLATION-ONLY RESULT UI

**Báo cáo nghiệm thu kỹ thuật & Đối chiếu 7 video thực tế**

---

## 1. Tóm tắt kết quả tổng thể

TASK 14E đã triển khai trực tiếp trên pipeline hiện hữu (không tạo pipeline song song, không thay đổi checkpoint YOLO, không sửa production DB hay `plate_validator.py`) nhằm khắc phục toàn bộ 10 vấn đề thực tế người dùng phát hiện trên video `1795532625398_213613169602811173_4786259612591525823.mp4` và chuẩn hóa toàn hệ thống trên 7 video thực tế:

| Hạng mục | Kết quả trước TASK 14E (BEFORE) | Kết quả sau TASK 14E (AFTER) |
|---|---|---|
| Video `398` (chế độ công khai chưa xác nhận) | `753/922` detections giữ lại (chỉ lọc `18.3%`), `16` tracks; dính biển hiệu xanh bên trái (`Ô tô`), xe máy vỉa hè/phía xa; bảng kết quả liệt kê `16` xe bình thường với `"Chưa phát hiện biển số"` & cột `"Trạng thái nhận dạng"` | `303/922` detections giữ lại (**lọc `67.1%`**), còn `5` tracks mặt đường gần; **biển hiệu xanh vỉa hè & xe phía xa biến mất hoàn toàn** trên frame 78; hiển thị hình thang Road ROI + `Vạch dừng: CHƯA XÁC ĐỊNH`; bảng kết quả **0 dòng xe thường**, hiển thị `"Không phát hiện phương tiện vượt đèn đỏ."` |
| Video `398` (chế độ xác nhận hình học) | `1` vi phạm, thiếu tô vùng Zone 3 trên video & thiếu `vehicle_crop_path`/`violation_id` trong `stats.violation_events` | **Lọc `79.7%`** (`198/975` detections), xe máy đi ngược chiều bên trái **không bị đóng khung**; vẽ vạch dừng đỏ `"Vạch dừng"` + vùng hậu vạch dừng bán trong suốt `"Vùng vi phạm"` + khung đỏ `"Vượt đèn đỏ · ID 2"` + `"Loại: Car"` + inset biển số; `violation_events` có đủ `violation_id=1`, `vehicle_crop_path`, `plate_crop_path`, `evidence_path`, `original_frame_path` |
| 6/6 video dương tính (`388, 398, 410, 420, 428, cctv_6s_h264`) | `6/6` phát hiện vi phạm | **Bảo toàn `6/6` phát hiện vi phạm** (`1` event/video), `6/6` có `vehicle_crop_exists=True`, `annotated_exists=True`, `original_exists=True`; `410` giữ nguyên từ chối biển giả `TẬP LÁI` |
| Video âm tính (`Download.mp4`) | `0` vi phạm | **Bảo toàn `0` vi phạm (0 false positives)**, hiển thị `STOP-LINE CANDIDATE` nét đứt vàng/cam (không tạo khung đỏ giả), bảng UI hiển thị `"Không phát hiện phương tiện vượt đèn đỏ."` |
| Regression Test Suite | `299/299 PASS` | **`309/309 PASS`** (`+10` unit/integration tests mới cho TASK 14E, `0` lỗi) |
| Bảo vệ tài sản (SHA-256) | Baseline 28 file | **`24/24` tài sản bảo vệ khớp 100%** (`13` checkpoints `.pt`, `data/traffic_evidence.db`, `plate_validator.py`, `violation_engine.py`, ...), `4/4` backup khớp 100%, `0` sửa đổi ngoài phạm vi |

---

## 2. Kết quả kiểm chứng trên 7 video thực tế

### 2.1. Phân loại Road Topology & Perspective Road ROI (`road_topology_per_video.csv`)

| Video | Độ phân giải | Active Content BBox | Road Topology | `road_y_min_ratio` | Decision State (Unconfirmed) |
|---|---|---|---|---|---|
| `1795532625388...mp4` | `1280x720` | `[145, 0, 1135, 720]` | `two_way` | `0.455` | `NEEDS_CONFIRMATION` |
| `1795532625398...mp4` | `1280x720` | `[126, 0, 1154, 720]` | `multi_approach` | `0.3335` | `NEEDS_CONFIRMATION` |
| `1795532625410...mp4` | `1280x720` | `[138, 0, 1134, 720]` | `one_way` | `0.2934` | `NEEDS_CONFIRMATION` |
| `1795532625420...mp4` | `1280x720` | `[129, 0, 1144, 720]` | `multi_approach` | `0.1949` | `NEEDS_CONFIRMATION` |
| `1795532625428...mp4` | `1280x720` | `[138, 0, 1142, 720]` | `two_way` | `0.2222` | `NEEDS_CONFIRMATION` |
| `cctv_6s_h264.mp4` | `768x576` | `[0, 0, 768, 576]` | `multi_approach` | `0.18` | `NEEDS_CONFIRMATION` |
| `Download.mp4` | `768x576` | `[0, 0, 768, 576]` | `multi_approach` | `0.2667` | `NEEDS_CONFIRMATION` |

### 2.2. Hiệu quả lọc Detection theo Road ROI & Corridor (`detection_filter_comparison.csv`)

| Video | Unconfirmed (Kept / Raw) | Tỷ lệ lọc Unconfirmed | Unconfirmed Tracks | Confirmed (Kept / Raw) | Tỷ lệ lọc Confirmed | Confirmed Tracks |
|---|---|---|---|---|---|---|
| `1795532625388...mp4` | `357 / 864` | **`58.7%`** | `3` | `298 / 896` | **`66.7%`** | `4` |
| `1795532625398...mp4` | `303 / 922` (BEFORE: `753/922`) | **`67.1%`** (BEFORE: `18.3%`) | `5` (BEFORE: `16`) | `198 / 975` | **`79.7%`** | `4` |
| `1795532625410...mp4` | `311 / 582` | **`46.6%`** | `4` | `218 / 665` | **`67.2%`** | `2` |
| `1795532625420...mp4` | `483 / 1090` | **`55.7%`** | `11` | `269 / 1145` | **`76.5%`** | `3` |
| `1795532625428...mp4` | `119 / 528` | **`77.5%`** | `3` | `268 / 543` | **`50.6%`** | `3` |
| `cctv_6s_h264.mp4` | `23 / 314` | **`92.7%`** | `3` | `14 / 319` | **`95.6%`** | `3` |
| `Download.mp4` | `6637 / 7218` | `8.0%` *(xem mục hạn chế)* | `105` | `6637 / 7218` | `8.0%` | `105` |

> **Đánh giá trung thực về `Download.mp4`:** Do `Download.mp4` là ngã ba cực đông với 2 corridor ứng viên kéo dài lên tận nửa trên giao lộ, các xe chờ ở nhánh trên vẫn nằm trong candidate corridor nên tỷ lệ lọc ở chế độ chưa xác nhận mới đạt `8.0%` (quan sát trực quan trên `Download_after_unconfirmed_f60.jpg`). Tuy nhiên video này giữ nguyên `0` vi phạm giả và không vẽ khung đỏ sai.

### 2.3. Bằng chứng ảnh crop & kết quả bảng Violation-Only (`violation_only_result_validation.csv`, `evidence_crop_validation.csv`)

| Video | Violation Events (UI) | `violation_id` | `vehicle_crop` | `plate_crop` | `annotated` | `original` | Crossing (s) | Trạng thái |
|---|---|---|---|---|---|---|---|---|
| `1795532625388...mp4` | `1` (Car, Track 1) | `1` | `True` | `True` | `True` | `True` | `0.555s` | **PASS** |
| `1795532625398...mp4` | `1` (Car, Track 2) | `1` | `True` | `True` | `True` | `True` | `2.728s` | **PASS** |
| `1795532625410...mp4` | `1` (Car, Track 2) | `1` | `True` | `False` *(từ chối `TẬP LÁI`)* | `True` | `True` | `2.424s` | **PASS** |
| `1795532625420...mp4` | `1` (Car, Track 2) | `1` | `True` | `True` | `True` | `True` | `1.203s` | **PASS** |
| `1795532625428...mp4` | `1` (Car, Track 1) | `1` | `True` | `True` | `True` | `True` | `0.453s` | **PASS** |
| `cctv_6s_h264.mp4` | `1` (Motorcycle, Track 5) | `1` | `True` | `True` | `True` | `True` | `2.019s` | **PASS** |
| `Download.mp4` | `0` (empty state UI) | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` | **PASS** |

---

## 3. Đối chiếu trực quan ảnh BEFORE vs AFTER (`before_after_screenshots/`)

1. **`398_before_unconfirmed_f78.jpg` vs `1795532625398_21_after_unconfirmed_f78.jpg`**:
   - Biển hiệu xanh trên vỉa hè trái (`[155, 290, 193, 333]` từng bị gán nhãn `Ô tô`): **đã biến mất hoàn toàn**.
   - Hai xe máy phía xa qua ngã tư/cửa hàng: **đã biến mất hoàn toàn**.
   - Khung hình hiển thị viền hình thang phối cảnh Road ROI nét đứt mảnh ôm sát mặt đường + trạng thái HUD `Vạch dừng: CHƯA XÁC ĐỊNH` (fail-closed trung thực).
2. **`1795532625398_21_after_confirmed_f82.jpg`**:
   - Xe máy đi ngược chiều ở làn đối diện bên trái: **không bị đóng khung**.
   - Xe KIA Carnival trắng vượt vạch dừng khi đèn đỏ: hiển thị đầy đủ **Vạch dừng màu đỏ (`Vạch dừng`)**, **Vùng vi phạm bán trong suốt màu đỏ (`Vùng vi phạm`)**, **khung đỏ bao quanh xe**, nhãn **`Vượt đèn đỏ · ID 2`** màu đỏ, **`Loại: Car`** màu vàng, chấm trắng footpoint vượt vạch và ảnh inset crop biển số.
3. **`1795532625388_21_after_confirmed_f16.jpg`**:
   - Xe tải/máy kéo phía xa, xe đỗ vỉa hè, người đi xe đạp phía trên: **đã bị loại sạch**.
   - Xe máy dừng chờ đúng luật phía sau vạch dừng giữ khung vàng `Xe máy` (không bị gán vi phạm oan); xe SUV trắng vượt vạch dừng khi đèn đỏ nhận đúng khung đỏ + `Vạch dừng` + `Vùng vi phạm` + inset biển số.
4. **`Download_after_unconfirmed_f60.jpg`**:
   - Hiển thị rõ hình thang Road ROI + `STOP-LINE CANDIDATE` nét đứt màu vàng/cam và vùng hậu vạch ứng viên, tuyệt đối không vẽ khung đỏ vi phạm giả.

---

## 4. Trả lời đầy đủ 10 câu hỏi bắt buộc (Section XI)

1. **Nguyên nhân gốc khiến video `398` trước TASK 14E phát hiện nhiều xe ngoài phạm vi, vỉa hè và biển hiệu?**
   - Ở chế độ upload chưa xác nhận (`NEEDS_CONFIRMATION`), `DetectionFilter` bị vô hiệu hóa, `road_roi` sao chép thô hình chữ nhật `vehicle_detection_roi` (`[64, 130, 1087, 720]`, phủ cả pillarbox, vỉa hè và chân trời), và `assess_vehicle_spatial_context()` ép `keep_for_tracking = True` cho gần như mọi detection.
2. **Road Topology được phân loại như thế nào cho 7 video và có ép buộc khi thiếu dữ liệu không?**
   - Hàm `classify_road_topology()` trong `source/media_analysis.py` phân loại thành `one_way`, `two_way`, `multi_approach`, `unknown` dựa trên quỹ đạo chuyển động thực sự; trả về `unknown` khi tổng số track chuyển động `< 2` (tuyệt đối không ép topology). Trên 7 video: `410` -> `one_way`; `388, 428` -> `two_way`; `398, 420, cctv_6s_h264, Download` -> `multi_approach`.
3. **Làm sao phân tách vỉa hè / biển hiệu / xe quá xa mà không hardcode tọa độ theo từng video?**
   - `estimate_upload_context()` tự tính `active_content_bbox` (loại bỏ pillarbox đen bằng phân tích cường độ cột ảnh), kết hợp `_estimate_road_y_min()` ưu tiên track chuyển động, và `build_spatial_model_from_upload_context()` dựng hình thang phối cảnh tổng quát dựa theo tỷ lệ kích thước khung hình (`H >= 420`) cùng quy tắc `distant_beyond_monitoring_scope` (`by_norm < 0.38` và `rel_h < 0.11` ngoài corridor).
4. **Xe hợp lệ ở xa nằm bên trong hành lang giám sát (confirmed corridor) có bị mất không?**
   - Không. Quy tắc `distant_beyond_monitoring_scope` chỉ áp dụng khi `not in_corridor`; xe máy nhỏ ở xa nhưng nằm trong confirmed corridor vẫn được phân loại `distant_valid` với `keep_for_tracking = True` (được kiểm chứng bởi `test_task13a`, `test_task13b`, `test_task14e_scope_stopline_ui` và `6/6` video dương tính).
5. **Trạng thái Stop-line & Post-line Violation Region (Zone 3) được hiển thị khác nhau thế nào giữa Confirmed và Unconfirmed?**
   - **Confirmed (`zone.enabled=True`):** vẽ vạch dừng màu đỏ đậm (`Vạch dừng`) + đa giác bán trong suốt màu đỏ vùng hậu vạch dừng (`Vùng vi phạm` — Zone 3).
   - **Unconfirmed (`zone.enabled=False`):** vẽ hình thang Road ROI nét đứt mảnh; nếu có ứng viên Stop-line không phải crosswalk thì vẽ nét đứt vàng/cam `STOP-LINE CANDIDATE` + candidate Zone 3; nếu chưa có thì hiển thị nhãn HUD `Vạch dừng: CHƯA XÁC ĐỊNH` (không tự bịa vạch dừng).
6. **Hệ thống có vẽ khung đỏ cảnh báo vi phạm khi chưa xác nhận vượt đèn đỏ thật không?**
   - Tuyệt đối không. Quy tắc fail-closed được giữ nguyên: khung đỏ, nhãn `Vượt đèn đỏ` và inset biển số chỉ xuất hiện sau khi `ViolationEngine` xác nhận crossing hợp lệ trong corridor đã liên kết đèn đỏ & vạch dừng.
7. **Bảng kết quả Web UI đã loại bỏ danh sách xe bình thường và cột `"Trạng thái nhận dạng"` chưa?**
   - Đã loại bỏ hoàn toàn. Tiêu đề cố định là **`Kết quả nhận diện giao thông`**, nguồn dữ liệu chuyển từ `recognition_results` sang `job.stats?.violation_events` lọc qua `isConfirmedRedLightViolation()`, không còn cột `Trạng thái nhận dạng` và không còn các dòng `"Chưa đọc được"` / `"Chưa phát hiện biển số"` cho xe thường.
8. **Khi không có vi phạm vượt đèn đỏ, giao diện hiển thị gì?**
   - Không dựng bảng; chỉ hiển thị đúng thông báo: **`Không phát hiện phương tiện vượt đèn đỏ.`**.
9. **Khi có vi phạm vượt đèn đỏ, bảng có đủ 6 cột và ảnh crop phương tiện bấm xem hồ sơ chi tiết không?**
   - Có. Bảng gồm đúng 6 cột: `STT | Thời gian | Loại phương tiện | Biển số | Ảnh chứng cứ | Chi tiết`. Cột `Ảnh chứng cứ` hiển thị thumbnail ảnh crop phương tiện thật (`vehicle_crop_path`, fallback `evidence_path`) và nút `Xem hồ sơ` mở modal hiển thị đầy đủ 4 ảnh bằng chứng (`Vehicle Crop`, `Plate Crop`, `Original Frame`, `Annotated Frame`) + video bằng chứng.
10. **Những thành quả nào từ TASK 14D được bảo toàn và còn tồn tại hạn chế trung thực nào?**
    - Bảo toàn 100%: `6/6` video dương tính có vi phạm, `0` false positives trên `Download.mp4`, từ chối `TẬP LÁI` trên `410`, nhận diện đèn ngang trên `Download.mp4`, tách biệt Public Upload và Live Camera Admin, toàn bộ `24/24` tài sản bảo vệ khớp SHA-256.
    - Hạn chế trung thực: (a) Trên `Download.mp4` (chế độ unconfirmed), xe chờ phía trên giao lộ nằm trong candidate corridor nên tỷ lệ lọc mới đạt `8.0%`; (b) Kiểm thử click-through trên trình duyệt Chrome thực tế (`chrome_devtools`) chưa thực hiện được do môi trường hiện thiếu `DevToolsActivePort` (đã xác minh đầy đủ qua Flask `test_client()` HTML contract và kiểm tra trực quan 5 ảnh chụp frame đầu ra); (c) Video upload công khai vẫn giữ `decision_state="NEEDS_CONFIRMATION"` (chưa tự động đạt `AUTO_CONFIRMED` vì bảo toàn fail-closed khi thiếu bằng chứng stop-line tự động đủ độ tin cậy).

---

## 5. Bảng đối chiếu 25 tiêu chí nghiệm thu (`TC01–TC25`)

| Mã TC | Mô tả tiêu chí | Kết quả | Bằng chứng xác minh |
|---|---|---|---|
| **TC01** | Phân loại `road_topology` (`one_way`/`two_way`/`multi_approach`/`unknown`) không ép buộc | **PASS** | `road_topology_per_video.csv` + `TestTask14ERoadTopology` (4/4 pass) |
| **TC02** | Loại bỏ viền đen pillarbox khỏi biên mặt đường (`active_content_bbox`) | **PASS** | `road_topology_per_video.csv` (`388..428` đều tách pillarbox `~126..1154`) |
| **TC03** | Dựng `road_roi` hình thang phối cảnh không hardcode theo video | **PASS** | `source/spatial_intelligence.py` + ảnh `398_after_unconfirmed_f78.jpg` & `Download_after_unconfirmed_f60.jpg` |
| **TC04** | Loại bỏ xe quá xa ngoài phạm vi giám sát (đường chân trời) | **PASS** | `detection_filter_comparison.csv` (`398`: lọc `67.1%` unconf / `79.7%` conf; `cctv_6s`: `92.7%` / `95.6%`) |
| **TC05** | Loại bỏ bounding box trên vỉa hè, lề đường, biển hiệu cửa hàng (`398` biển xanh `[155,290,193,333]`) | **PASS** | So sánh trực quan `398_before_unconfirmed_f78.jpg` vs `1795532625398_21_after_unconfirmed_f78.jpg` + unit test |
| **TC06** | Không đưa xe làn đối diện vào luồng vi phạm / kết quả confirmed | **PASS** | `1795532625398_21_after_confirmed_f82.jpg` (xe máy đi ngược chiều bên trái không bị đóng khung) |
| **TC07** | Giữ nguyên xe hợp lệ ở xa nằm bên trong confirmed corridor (`distant_valid`) | **PASS** | `test_confirmed_corridor_still_keeps_distant_valid_motorcycle` + `test_task13a` + `test_task13b` PASS |
| **TC08** | Giảm mạnh detection rác ở chế độ unconfirmed trên đa dạng video | **PARTIAL** | Đạt `46.6%–92.7%` trên 6/7 video; trên `Download.mp4` chỉ đạt `8.0%` do 2 candidate corridor mở rộng lên nhánh trên |
| **TC09** | Vẽ Stop-line màu đỏ đậm (`Vạch dừng`) ở chế độ confirmed | **PASS** | `stopline_violation_zone_validation.csv` (`6/6`) + ảnh `398_after_confirmed_f82.jpg`, `388_after_confirmed_f16.jpg` |
| **TC10** | Vẽ Post-line Violation Region (Zone 3) bán trong suốt màu đỏ (`Vùng vi phạm`) ở chế độ confirmed | **PASS** | `stopline_violation_zone_validation.csv` (`6/6`) + ảnh `398_after_confirmed_f82.jpg`, `388_after_confirmed_f16.jpg` |
| **TC11** | Ở chế độ unconfirmed: hiển thị `STOP-LINE CANDIDATE` nét đứt nếu có hoặc `Vạch dừng: CHƯA XÁC ĐỊNH` (không tự bịa) | **PASS** | `Download_after_unconfirmed_f60.jpg` (`STOP-LINE CANDIDATE`) + `398_after_unconfirmed_f78.jpg` (`Vạch dừng: CHƯA XÁC ĐỊNH`) |
| **TC12** | Không vẽ khung đỏ vi phạm giả khi chưa xác nhận crossing hợp lệ | **PASS** | `398_after_unconfirmed_f78.jpg` + `Download_after_unconfirmed_f60.jpg` + `Download.mp4 = 0` events |
| **TC13** | Khung đỏ + nhãn `Vượt đèn đỏ` + `Loại: <Vehicle>` màu vàng + inset biển số đúng chuẩn khi có vi phạm | **PASS** | `1795532625398_21_after_confirmed_f82.jpg` & `1795532625388_21_after_confirmed_f16.jpg` |
| **TC14** | Tiêu đề mục kết quả là `Kết quả nhận diện giao thông` | **PASS** | `templates/index.html` `#resultSectionTitle` + `TestTask14EViolationOnlyUI` |
| **TC15** | Loại bỏ hoàn toàn cột `Trạng thái nhận dạng` và các dòng xe bình thường (`Chưa đọc được` / `Chưa phát hiện biển số`) | **PASS** | `templates/index.html` + `TestTask14EViolationOnlyUI` (`assertNotIn("Trạng thái nhận dạng")`) |
| **TC16** | Bảng Violation-Only có đúng 6 cột `STT \| Thời gian \| Loại phương tiện \| Biển số \| Ảnh chứng cứ \| Chi tiết` | **PASS** | `templates/index.html` + `TestTask14EViolationOnlyUI` |
| **TC17** | Trạng thái 0 vi phạm hiển thị đúng `Không phát hiện phương tiện vượt đèn đỏ.` (không dựng bảng) | **PASS** | `templates/index.html` (`#noViolationNotice`) + `violation_only_result_validation.csv` |
| **TC18** | Đính kèm đầy đủ `violation_id`, `vehicle_crop_path`, `plate_crop_path`, `evidence_path`, `original_frame_path` vào `stats.violation_events` | **PASS** | `app.py` + `violation_only_result_validation.csv` (`6/6` `True`) |
| **TC19** | Toàn bộ 6/6 vi phạm đều sinh file ảnh crop phương tiện (`vehicle_crop`), ảnh gốc (`original`) và ảnh chú thích (`annotated`) tồn tại trên đĩa | **PASS** | `evidence_crop_validation.csv` (`6/6` `vehicle_crop_exists=True`, `annotated_exists=True`, `original_exists=True`) |
| **TC20** | Nút `Xem hồ sơ` & ảnh thumbnail mở modal hiển thị đủ 4 ảnh bằng chứng + video | **PASS** | `templates/index.html` (`openViolationDetailFromEvent`, `renderEvidenceCard`) + `TestTask14EViolationOnlyUI` |
| **TC21** | Kiểm thử tương tác bấm chuột trực tiếp trên trình duyệt Chrome sống | **NOT VERIFIED** | Công cụ `chrome_devtools` không khả dụng trong môi trường hiện tại (`ENOENT DevToolsActivePort`); đã xác minh qua Flask `test_client()` và kiểm tra ảnh khung hình xuất trực tiếp |
| **TC22** | Bảo toàn thành quả TASK 14D: `6/6` video dương tính phát hiện đủ `1` vi phạm và `0` false positives trên `Download.mp4` | **PASS** | `violation_only_result_validation.csv` (`7/7 PASS`) |
| **TC23** | Bảo toàn từ chối biển giả `TẬP LÁI` trên `410` và tách biệt Public Upload vs Live Camera | **PASS** | `evidence_crop_validation.csv` (`410`: `plate=UNKNOWN`, `plate_crop_exists=False`) + `test_admin_features` PASS |
| **TC24** | Toàn bộ bộ kiểm thử tự động (unit + integration) PASS 100% | **PASS** | `test_results.txt`: **`Ran 309 tests in 37.039s — OK`** (`0` failures, `0` errors) |
| **TC25** | Toàn bộ tài sản bảo vệ (13 checkpoints `.pt`, `data/traffic_evidence.db`, `plate_validator.py`, ...) và backup trước khi sửa nguyên vẹn SHA-256 | **PASS** | `sha256_verification.txt`: **`protected_matched=24, unexpected_changes=0, expected_modified=4, backups_verified=4/4`** |

---

## 6. Danh mục 13 sản phẩm bàn giao (`reports/task14e_detection_scope_ui_closure/`)

1. `task14e_report.md`
2. `root_cause_regression.md`
3. `road_topology_per_video.csv`
4. `lane_corridor_validation.csv`
5. `stopline_violation_zone_validation.csv`
6. `detection_filter_comparison.csv`
7. `violation_only_result_validation.csv`
8. `evidence_crop_validation.csv`
9. `before_after_screenshots/` (`5` ảnh chụp thực tế BEFORE/AFTER)
10. `test_results.txt` (`309/309 PASS`)
11. `sha256_verification.txt` (`24/24` protected MATCH, `4/4` backup MATCH)
12. `change_log.md`
13. `rollback_instructions.md`
