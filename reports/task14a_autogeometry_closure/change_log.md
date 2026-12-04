# TASK 14A — CHANGE LOG

## Các file mã nguồn được sửa (4 file, nằm đúng phạm vi cho phép)

1. **`source/spatial_intelligence.py`**
   - Bổ sung 3 hàm dựng hình học 4 vùng xác định, độc lập độ phân giải và bám phối cảnh:
     - `compute_stop_line_search_region()` (Zone 2 — vùng tìm vạch dừng giới hạn trong hành lang).
     - `compute_post_line_violation_region()` (Zone 3 — đa giác nhỏ ngay sau vạch dừng theo hướng `up`/`down`/`left`/`right`, cắt ngang theo biên hành lang để không bao giờ tràn sang làn ngược chiều hay toàn ngã tư).
     - `compute_warning_region()` (Zone 4 — vùng hậu kiểm theo dõi sau Zone 3, không bao giờ tự kích hoạt vi phạm).
   - Mở rộng `CorridorEnforcementBinding` và `as_dict()` (giữ mặc định tương thích ngược 100%) với đủ trường bắt buộc: `road_roi`, `lane_roi`, `detection_corridor`, `stop_line_segment`, `stop_line_search_region`, `post_line_violation_region`, `warning_region`, `association_status`, `geometry_status`, `confidence`, `source`, `evidence_frames`.
   - Bổ sung trường chẩn đoán `in_post_line_violation_region` và `in_warning_region` trên `VehicleSpatialAssessment` (chỉ phục vụ chẩn đoán, không tự sinh vi phạm).
   - Nâng cấp `draw_spatial_intelligence_overlay()` hiển thị rõ cả 4 vùng (`Z1`, `Z2:SL_SEARCH`, `Z3:VIOL_ZONE`, `Z4:WARN`), liên kết đèn/vạch dừng, phân loại phương tiện và HUD 5 tầng.

2. **`source/media_analysis.py`**
   - Gắn trường metadata đầy đủ cho từng ứng viên vạch dừng trong `estimate_upload_context()`: `corridor_id`, `start_point`, `end_point`, `surface_line_class` (`stop_line`, `pedestrian_crossing`, `lane_marking`, `road_edge`, `shadow_or_texture_noise`), `status`, `temporal_support`, `in_stop_line_search_region`, `evidence_frames`.
   - Tính và đính kèm `stop_line_search_region`, `post_line_violation_region`, `warning_region` lên từng mục trong `corridor_directions` để lưu trọn vẹn vào `geometry_artifacts/<video>_geometry.json`.
   - Nâng cấp `draw_geometry_overlay()` vẽ bổ sung Zone 2, Zone 3 và Zone 4 vào video overlay và ảnh bằng chứng của `write_geometry_artifacts()`.

3. **`source/violation_engine.py`**
   - Bổ sung tham số tùy chọn tương thích ngược `post_line_violation_region: Sequence[int] | None = None` vào `ViolationEngine.evaluate()`.
   - Khi cung cấp Zone 3, yêu cầu điểm tiếp đất `(cx, y2)` sau vạch dừng (hoặc điểm lấy mẫu ngay sau giao điểm vạch dừng đối với xe đi nhanh qua dải mỏng trong 1 khung hình) phải nằm chặt bên trong `post_line_violation_region` của hành lang đó.
   - Ghi nhận `crossing_point` và `in_post_line_violation_region` trong `ViolationEngine.history`.

4. **`app.py`**
   - Cân bằng padding ngang trong `detect_signals_on_confirmed_roi()` cho đèn trụ dọc hẹp (`max(roi_w, roi_h * 0.25)`) mà vẫn giữ nguyên quy tắc không suy diễn `UNKNOWN -> RED`.
   - Thêm `detect_plate_crop_with_bbox()` (giữ `estimate_plate_from_crop()` tương thích ngược) để truyền tọa độ `plate_bbox_in_vehicle_crop` từ frame tốt nhất vào `crop_meta`.
   - Chuyển `post_line_violation_region` từ `CorridorEnforcementBinding` vào `violation_engine.evaluate()` trong `process_traffic_frame()`.
   - Cập nhật lại `spatial_assessment` ngay sau khi `vehicle_zone_filter.inherit_track()` tái liên kết thành công track qua gap ngắn.
   - Xây dựng `draw_confirmed_violation_annotation()` và cập nhật `draw_traffic_zone()` đáp ứng đủ 8 yêu cầu hiển thị nghiệm thu vi phạm vượt đèn đỏ (vạch dừng màu đỏ, tùy chọn hiển thị `post_line_violation_region`, khung đỏ quanh xe, nhãn `Vượt đèn đỏ` màu đỏ, `Loại: Car/Motorcycle/Bus/Truck` màu vàng, inset ảnh crop biển số phóng to riêng từng xe + OCR ngay bên dưới; chỉ vẽ khi `ViolationEngine` đã xác nhận).
   - Lưu kèm ảnh gốc chưa chú thích (`original_frame_*.jpg`) vào thư mục evidence của phiên và ghi `original_frame_path`, `corridor_id`, `post_line_violation_region`, `plate_bbox` vào `raw_metadata` mà không thay đổi schema SQLite hay `ViolationRecordService`.

## File kiểm thử mới thêm (1 file)

5. **`tests/test_task14a_autogeometry_closure.py`** (17 test cases)
   - Kiểm thử 4 vùng hình học trên đủ 4 hướng (`up`, `down`, `left`, `right`) và đầy đủ schema `CorridorEnforcementBinding`.
   - Kiểm thử đủ 12 kịch bản âm tính bắt buộc (0 vi phạm giả).
   - Kiểm thử luồng positive tổng hợp end-to-end (`ADMIN_CONFIRMED` → vượt vạch vào Zone 3 khi đèn đỏ → YOLO-C/OCR on-demand → sự kiện đầy đủ metadata).
   - Kiểm thử đủ 8 yêu cầu trực quan nghiệm thu + cô lập ảnh crop biển số đa phương tiện + không tô đỏ khi xe chỉ đi vào Zone 3 mà không vượt vạch hợp lệ.

## Các thành phần được bảo vệ tuyệt đối (0 thay đổi, đã xác minh SHA-256)
- Toàn bộ checkpoint `models/yoloA/best.pt`, `models/yoloB/best.pt`, `models/yoloC/best.pt`, `models/yoloD/best.pt`
- Database production `data/traffic_evidence.db` và schema SQLite
- Mapping YOLO-B V2 (`0=green, 1=red, 2=yellow`)
- `source/plate_validator.py`, `source/camera_config_service.py`, `source/violation_record_service.py`, `source/track_ledger.py`, `templates/index.html`
