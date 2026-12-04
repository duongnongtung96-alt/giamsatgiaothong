# TASK 14B — CHANGE LOG

## Các file mã nguồn được sửa (3 file, giữ nguyên toàn bộ kết quả Task 14A)

1. **`app.py`**
   - Hoàn thiện `draw_confirmed_violation_annotation()`: bổ sung điểm tiếp đất (`contact_point`), nhãn `OCR: <biển số>` / `OCR: UNKNOWN` ngay dưới inset ảnh crop biển số phóng to, căn chỉnh vị trí inset linh hoạt bên trong bbox (ô tô) hoặc phía trên tiêu đề (xe máy hẹp), chỉ hiển thị `corridor_id` trong chế độ debug (`show_debug=show_debug_overlay`).
   - Truyền bổ sung `stop_line_id` và `signal_cluster_id` từ `VehicleSpatialAssessment` vào `events` và lưu vào `raw_metadata` của bản ghi vi phạm.

2. **`source/violation_record_service.py`**
   - Mở rộng `inspect_evidence_integrity()` kiểm tra giải mã OpenCV thực tế cho cả `original_frame_path` (lấy từ `raw_metadata`, không đổi schema SQLite).
   - Mở rộng `row_to_dict(public=False)` và `get_violation_evidence()` trả về tường minh `original_frame_path`, `violation_video_path`, `corridor_id`, `stop_line_id`, `signal_cluster_id`, `ocr_confidence`, `ocr_validation_status`, `verification_status`, `signal_state_at_crossing` (giữ nguyên toàn bộ cơ chế che giấu nội bộ của `public=True`).

3. **`templates/index.html`**
   - Bổ sung cột **Ảnh chứng cứ** (`.evidence-thumb`) và hiển thị hành vi **Vượt đèn đỏ** trực tiếp trên bảng danh sách vi phạm (`#adminEvents`).
   - Bổ sung **Modal chi tiết hồ sơ vi phạm** (`#violationDetailBody`, `openViolationDetailModal`) gọi `GET /api/admin/violations/<id>` hiển thị đồng thời: ảnh toàn cảnh gốc, ảnh đã annotate, ảnh crop phương tiện, ảnh crop biển số, video bằng chứng, OCR + confidence, frame/timestamp, trạng thái đèn lúc crossing, corridor/track và trạng thái xác minh.
   - Mở rộng `evidenceUrl()` hỗ trợ thêm tên file `.mp4` kết quả sang `/results/<name>` để video bằng chứng phát trực tiếp trong modal chi tiết.

## File kiểm thử mới thêm (1 file)
4. **`tests/test_task14b_visual_evidence_ui.py`**
   - Kiểm thử visual annotation (`contact_point`, `OCR: <plate>`, `OCR: UNKNOWN`), lưu trữ & truy xuất 4 ảnh bằng chứng sau khi reload `ViolationRecordService` và qua HTTP `/results/...`, xác minh RBAC 403 cho khách và kiểm tra đầy đủ phần tử UI danh sách/chi tiết/AI trên `/admin`.

## Các thành phần bảo vệ (0 thay đổi, đã đối chiếu SHA-256)
- Toàn bộ checkpoint `models/yoloA..D/best.pt`
- Database production `data/traffic_evidence.db` và schema SQLite
- `source/plate_validator.py`, `source/camera_config_service.py`, `source/spatial_intelligence.py`, `source/media_analysis.py`, `source/violation_engine.py`, `source/track_ledger.py`, `source/model_config.py`
