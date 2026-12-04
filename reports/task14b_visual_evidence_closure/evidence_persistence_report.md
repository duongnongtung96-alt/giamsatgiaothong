# TASK 14B — EVIDENCE PERSISTENCE & INTEGRITY REPORT

## 1. Cấu trúc gói bằng chứng theo từng `violation_id`

Không thay đổi schema SQLite hiện tại của bảng `violations` (bảo toàn tương thích ngược 100% với dữ liệu cũ và Task 11A). Mỗi sự kiện vi phạm hợp lệ lưu trọn vẹn gói bằng chứng gắn với cùng `violation_id`:

1. **`original_frame`** (`raw_metadata.original_frame_path`, trả ra top-level `original_frame_path` ở Admin API): Ảnh toàn cảnh gốc chưa vẽ overlay, lưu nguyên vẹn trong `outputs/evidence/<session_id>/original_frame_<frame>_track_<tid>.jpg`.
2. **`annotated_frame`** (`evidence_path`): Ảnh toàn cảnh đã vẽ khung đỏ, nhãn `Vượt đèn đỏ`, loại xe, inset crop biển số + OCR, vạch dừng và `post_line_violation_region`.
3. **`vehicle_crop`** (`vehicle_crop_path`): Ảnh crop sắc nét nhất của đúng phương tiện vi phạm (`TrackCropBuffer` tách biệt theo `track_id`/`journey_id`).
4. **`plate_crop`** (`plate_crop_path`): Ảnh crop vùng biển số do YOLO-C cắt trên đúng crop của phương tiện vi phạm (chỉ chạy on-demand sau khi `ViolationEngine` xác nhận).
5. **`ocr_result`**: `plate`, `raw_ocr`, `ocr_confidence`, `ocr_validation_status`, `plate_classification`, `verification_status`.
6. **`violation_video`** (`result_path` / `violation_video_path`): Video đầu ra chứa diễn biến trước, trong và sau khi vượt vạch dừng.
7. **Metadata liên kết đầy đủ:** `violation_id`, `track_id`, `vehicle_journey_id`, `corridor_id`, `stop_line_id`, `signal_cluster_id`, `frame_index`, `crossing_frame_index`, `crossing_timestamp_seconds`, `signal_state_at_crossing`, `source_path`, `camera_id`, `evidence_integrity_status`.

## 2. Xác minh thực tế sau Reload & OpenCV Decode

- **Trên 4 video CCTV thật có bản ghi vi phạm (`evidence_integrity_results.csv`):**
  - `4/4` hồ sơ đạt `integrity_status = verified`, `healthy = True`.
  - `4/4` xác minh đọc thành công bằng OpenCV (`cv2.imdecode`) cho **cả 4 tệp ảnh** (`original_frame`, `annotated_frame`, `vehicle_crop`, `plate_crop`) và có `video_evidence_present = True`.
  - `4/4` truy xuất lại thành công khi khởi tạo mới hoàn toàn đối tượng `ViolationRecordService` đọc lại từ SQLite (mô phỏng khởi động lại server).
- **Trên kiểm thử tự động HTTP + Reload (`test_evidence_bundle_persists_and_retrieves_after_service_reload_and_http`):**
  - Tạo hồ sơ → khởi tạo lại `ViolationRecordService` → truy xuất `/api/admin/violations/<id>` và `/api/admin/violations/<id>/evidence` → tải toàn bộ 4 URL ảnh qua `/results/...` đều trả `HTTP 200` và giải mã ảnh hợp lệ bằng OpenCV.
  - Khách chưa đăng nhập (Customer/Guest) bị chặn `HTTP 403` với mọi API quản trị và đường dẫn ảnh bằng chứng nội bộ.

## 3. Thư mục mẫu bằng chứng thực tế
Toàn bộ bằng chứng thật trích xuất từ 4 video CCTV được lưu tại `reports/task14b_visual_evidence_closure/evidence_examples/`:
- `1795532625410_..._vid1/` (`original_frame.jpg`, `annotated_frame.jpg`, `vehicle_crop.jpg`, `plate_crop.jpg`, `record.json`)
- `1795532625420_..._vid1/`
- `1795532625428_..._vid1/`
- `cctv_6s_h264_vid1/`
