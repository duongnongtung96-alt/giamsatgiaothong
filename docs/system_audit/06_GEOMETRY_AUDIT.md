# 06 – GEOMETRY & MONITORING REGION FORENSIC AUDIT

## 1. Phân tách rõ ràng: Video/Ảnh Upload vs Live Camera

Hệ thống **tách biệt tuyệt đối** cơ chế hình học giữa hai chế độ (không dùng chung ROI/vạch dừng của camera cho video upload và không chạy AutoGeometry cho live camera):

| Thành phần hình học | Video / Ảnh Upload (`source_mode="upload"`) | Live Camera (`source_mode="camera"`) |
|---|---|---|
| **Nguồn cấu hình** | **AutoGeometry tự ước lượng độc lập** cho chính file upload qua `estimate_upload_context()` (`source/media_analysis.py:L2352`) hoặc `estimate_image_geometry()` (`L4380`) | **Bắt buộc Admin hiệu chỉnh thủ công** theo `camera_id` qua UI `Camera giao thông` và lưu trong bảng SQLite `camera_zones` (`source/camera_config_service.py:L474`) |
| **AutoGeometry có hỗ trợ Live Camera không?** | **CÓ** (dành riêng cho upload) | **KHÔNG.** Live camera chỉ đọc cấu hình đã lưu trong `camera_zones` (tự động scale theo tỷ lệ `reference_width × reference_height` sang độ phân giải khung hình thực tế) |
| **Xác nhận thủ công bổ sung** | Tùy chọn qua Geometry Review UI (`POST /api/jobs/<job_id>/confirm-geometry`, `app.py:L6634`) khi trạng thái là `NEEDS_CONFIRMATION` | Bắt buộc cấu hình đủ trước khi kích hoạt phát hiện vi phạm (`stop_line_configured=1`) |
| **Nơi lưu trữ geometry** | In-memory `UPLOAD_JOB_CONTEXTS[job_id]` (`app.py:L157`) + file JSON tạm trong `results/web_outputs/geometry/` | Bền vững trong bảng SQLite `camera_zones` (131 bản ghi lịch sử phiên bản theo `camera_id`, lấy bản ghi mới nhất theo `id DESC`) |

---

## 2. Năm thành phần hình học lõi & Mô hình không gian 3 vùng (`UnifiedSpatialModel`)

Cả Upload (`build_spatial_model_from_upload_context`, `source/spatial_intelligence.py:L576`) và Live Camera (`build_spatial_model_from_camera_zone`, `L962`) đều chuyển về cùng một cấu trúc `UnifiedSpatialModel` (`L138`) gồm:

1. **Road / Vehicle Detection ROI (`vehicle_detection_roi`):** Khung hình chữ nhật `[x1, y1, x2, y2]` xác định vùng mặt đường giám sát để `DetectionFilter` lọc bỏ xe nền/ngoài phạm vi trước khi vào ByteTrack.
2. **Signal ROI (`signal_roi`):** Vùng đèn giao thông `[x1, y1, x2, y2]` gắn với approach. Trên upload, được ước lượng bằng gom cụm theo thời gian các detection YOLO-B đã lọc phát sáng (`is_luminous_traffic_light`) và liên kết làn (`compute_signal_lane_association`).
3. **Lane / Approach Corridor ROI (`lane_roi`):** Đa giác làn đường hướng tới vạch dừng, loại trừ làn ngược chiều (`opposite_direction`) và làn cắt ngang (`cross_traffic`).
4. **Allowed Direction & Direction Vector (`allowed_direction`, `direction_vector`):** Một trong 4 hướng `up`, `down`, `left`, `right` kèm vector `[x1, y1, x2, y2]` xác định chiều hợp lệ đi qua vạch dừng.
5. **Stop Line (`stop_line`):** Đoạn thẳng `[x1, y1, x2, y2]` (hỗ trợ ngang, dọc, nghiêng). Trên upload:
   - **Ưu tiên 1:** Segmentation mask từ **YOLO-D** (`source/stop_line_geometry.py`), chỉ nhận khi đạt `support_frames >= 5`, `solidity >= 0.85`, `temporal_consistency >= 0.80`, `crosswalk_likelihood <= 0.15` (`source/media_analysis.py:L3668-L3678`).
   - **Ưu tiên 2 (Fallback):** OpenCV Canny/Hough trên nền trung vị (`source/stop_line_background.py`) với lọc bỏ vạch người đi bộ (crosswalk).
   - Nếu không đủ bằng chứng hình học ở cả 2 nguồn → `decision_state = NEEDS_CONFIRMATION`, `is_violation_ready = False`, hệ thống **fail-closed** không tạo sự kiện vi phạm.

Từ 5 thành phần trên, `source/spatial_intelligence.py` dựng 3 vùng con cho mỗi hành lang (`CorridorEnforcementBinding`):
- **Zone 1 (`stop_line_search_region`, `L341`):** Vùng tiếp cận trước vạch dừng.
- **Zone 2 (`warning_region`, `L492`):** Vùng cảnh báo sát vạch.
- **Zone 3 (`post_line_violation_region`, `L387`):** Vùng sau vạch dùng kiểm chứng `in_post_line_region` trong `ViolationEngine.evaluate()` (`source/violation_engine.py:L372-L384`).
