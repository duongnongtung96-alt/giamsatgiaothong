# TASK 14E — ROOT CAUSE ANALYSIS OF USER-OBSERVED REGRESSION

## 1. Bối cảnh sự cố thực tế

Sau TASK 14D, người dùng tải video thực tế:
`datasets/test_videos/1795532625398_213613169602811173_4786259612591525823.mp4`
lên giao diện Web công khai (chế độ `source_mode="upload"`, `decision_state="NEEDS_CONFIRMATION"`), và ghi nhận trực tiếp 10 lỗi thực tế:

1. YOLO nhận diện quá nhiều phương tiện ở xa, không thuộc phạm vi giám sát.
2. Bounding box xuất hiện trên vỉa hè, lề đường, bãi đỗ và biển hiệu cửa hàng (ví dụ: biển hiệu xanh bên trái `[155, 290, 193, 333]` bị gán nhãn `Ô tô`; xe máy đỗ phía xa `[440, 205, 480, 275]`).
3. Phương tiện ở đường đối diện / nhánh khác xuất hiện trong kết quả.
4. Video kết quả không hiển thị rõ Stop-line hoặc trạng thái Stop-line.
5. Không hiển thị Post-line Violation Region (Zone 3).
6. Quá trình phương tiện vượt qua Stop-line không rõ ràng trực quan.
7. Không có khung đỏ cảnh báo vi phạm (cần giữ nguyên quy tắc fail-closed: chỉ vẽ khung đỏ khi có xác nhận vượt đèn đỏ thật).
8. Bảng kết quả liệt kê tới 16 xe bình thường kèm `"Chưa đọc được"`, `"Chưa phát hiện biển số"` và cột `"Trạng thái nhận dạng"`.
9. Thiếu ảnh crop riêng của phương tiện vi phạm trong bảng kết quả.
10. Bảng kết quả vẫn mang cấu trúc danh sách detection chung thay vì bảng **Chỉ hiển thị phương tiện vượt đèn đỏ** (`Kết quả nhận diện giao thông`).

---

## 2. Truy vết nguyên nhân gốc (Code-Level Root Cause)

### Nguyên nhân 1 — Unconfirmed Upload vô hiệu hóa bộ lọc không gian và xây dựng `road_roi` quá rộng
- Tại `app.py` (khoảng dòng 4009–4032), khi `decision_state != "AUTO_CONFIRMED"` và chưa `ADMIN_CONFIRMED`, `DetectionFilter` bị tắt (`road_y_min_ratio=None`, `enable_perspective_filter=False`, `lane_roi=None`).
- Tại `source/spatial_intelligence.py` (`build_spatial_model_from_upload_context`), `road_roi` trước đó chỉ sao chép trực tiếp hộp `vehicle_detection_roi` (trên video `398` là `[64, 130, 1087, 720]` — bao trùm luôn cả viền pillarbox đen, biển hiệu xanh vỉa hè trái, xe máy đỗ phía trước cửa hàng ở `y = 205..275` và xe tải/xe máy xa tít ở đường chân trời).
- Tại `source/spatial_intelligence.py` (`assess_vehicle_spatial_context`), nhánh `not spatial_model.geometry_confirmed` ép `keep_for_tracking = True` cho gần như mọi detection, khiến ảnh BEFORE frame 78 trên video `398` giữ lại tới `753/922` detections (81.7%) và tạo ra 16 tracks.

### Nguyên nhân 2 — Thiếu phân tách Road Topology và thiếu phối cảnh Road ROI
- `source/media_analysis.py` chưa có trường `road_topology` (`one_way` / `two_way` / `multi_approach` / `unknown`) và chưa lưu `active_content_bbox` nhất quán từ khung hình mẫu để loại bỏ viền đen pillarbox khỏi biên mặt đường.
- `_estimate_road_y_min()` trước đó lấy đồng đều mọi detection kể cả xe đỗ tĩnh ở phía xa/vỉa hè thay vì ưu tiên track đang di chuyển trên mặt đường.

### Nguyên nhân 3 — Thiếu overlay Stop-line / Zone 3 và thiếu trạng thái rõ ràng khi chưa xác nhận
- Tại `app.py` (`process_traffic_frame`), khi `zone.enabled == False` (`stop_line_overlay = None`), khung hình hoàn toàn không vẽ Road ROI, không hiển thị ứng viên Stop-line (nếu có) và không có nhãn `"Vạch dừng: CHƯA XÁC ĐỊNH"`.
- Khi `zone.enabled == True`, chỉ vẽ đoạn vạch dừng mà chưa tô lớp bán trong suốt cho vùng hậu vạch dừng (`post_line_violation_region` — Zone 3) với nhãn `"Vùng vi phạm"`.

### Nguyên nhân 4 — Giao diện kết quả tiêu thụ `recognition_results` thay vì `violation_events`
- Tại `templates/index.html`, hàm `renderRecognitionResults()` trước đó đọc `job.stats.recognition_results` (toàn bộ 16 track bình thường trên video `398`), hiển thị cột `"Trạng thái nhận dạng"` cùng thông báo `"Chưa phát hiện biển số"` / `"Chưa đọc được"`.
- Tại `app.py` (`process_video`), mảng `stats["violation_events"]` chưa đính kèm đầy đủ `violation_id`, `vehicle_crop_path`, `plate_crop_path`, `evidence_path`, `original_frame_path`, `violation_video_path`, `corridor_id`, `ocr_confidence`, `raw_ocr` để giao diện hiển thị ảnh crop phương tiện và mở hộp thoại hồ sơ chi tiết.

---

## 3. Khắc phục đã triển khai trong TASK 14E

1. **`source/media_analysis.py`**:
   - Bổ sung `road_topology` (`one_way` / `two_way` / `multi_approach` / `unknown`) qua `classify_road_topology()` (không ép topology khi thiếu bằng chứng quỹ đạo).
   - Bổ sung `active_content_bbox` đồng thuận đa khung hình để loại bỏ viền đen pillarbox.
   - Ưu tiên track di chuyển khi ước lượng `road_y_min`.
2. **`source/spatial_intelligence.py`**:
   - Xây dựng `road_roi` dạng **hình thang phối cảnh mặt đường** (tách khỏi `vehicle_detection_roi` thô): bỏ pillarbox, cắt bỏ vùng chân trời xa (`y < max(road_y_top, 0.36*H)` trên khung hình CCTV chuẩn `H >= 420`), và thu gọn biên vỉa hè / cửa hàng hai bên.
   - Đính kèm `candidate_stop_line` và `candidate_post_line_region` vào `UnifiedSpatialModel` khi chưa xác nhận.
   - Tại `assess_vehicle_spatial_context()`, loại bỏ `noise_box`, `off_road_or_sidewalk`, `distant_beyond_monitoring_scope` (`keep_for_tracking = False`) ngay cả ở chế độ upload chưa xác nhận, đồng thời vẫn bảo toàn xe hợp lệ ở xa nằm **bên trong** corridor đã xác nhận (`distant_valid`).
3. **`app.py`**:
   - Bổ sung `_draw_dashed_line()` và `_draw_dashed_polygon()`.
   - Khi đã xác nhận (`zone.enabled`): vẽ Stop-line màu đỏ đậm (`"Vạch dừng"`) + vùng Zone 3 `post_line_violation_region` bán trong suốt màu đỏ (`"Vùng vi phạm"`).
   - Khi chưa xác nhận: vẽ đường viền hình thang Road ROI nét đứt mảnh + ứng viên Stop-line nét đứt vàng/cam (`STOP-LINE CANDIDATE`) nếu có, hoặc nhãn HUD `"Vạch dừng: CHƯA XÁC ĐỊNH"` (tuyệt đối không tự bịa vạch dừng và giữ nguyên `stop_line_overlay=None` cho hợp đồng fail-closed).
   - Bổ sung đầy đủ metadata bằng chứng (`violation_id`, `vehicle_crop_path`, `plate_crop_path`, `evidence_path`, `original_frame_path`, `violation_video_path`, `event_type="RED_LIGHT_VIOLATION"`) vào `stats["violation_events"]`.
4. **`templates/index.html`**:
   - Đặt tiêu đề khu vực kết quả: **`Kết quả nhận diện giao thông`**.
   - Xóa hoàn toàn cột `Trạng thái nhận dạng` và danh sách xe bình thường.
   - Lọc nghiêm ngặt `job.stats?.violation_events` qua `isConfirmedRedLightViolation()`:
     - Nếu 0 vi phạm: chỉ hiển thị `Không phát hiện phương tiện vượt đèn đỏ.` (không dựng bảng).
     - Nếu >= 1 vi phạm: hiển thị đúng 6 cột `STT | Thời gian | Loại phương tiện | Biển số | Ảnh chứng cứ | Chi tiết`, có ảnh crop phương tiện bấm phóng to và nút `Xem hồ sơ` mở modal đủ 4 ảnh bằng chứng + video.
