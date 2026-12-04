# FINAL STABILIZATION — GRADUATION PROJECT FREEZE REPORT (H02)

**Ngày đóng băng:** 26/11/2026 (sẵn sàng mốc 28/11/2026)  
**Bộ hồi quy cuối cùng (`scripts/run_regression.py`):** **338/338 PASS** (`Failed: 0`, `Errors: 0`, `Skipped: 0`, `ACTUAL_EXIT_CODE: 0`, 28.645s)

---

## 1. Các hoàn thiện sản phẩm đã triển khai trực tiếp vào ứng dụng

1. **Tách biệt YOLO-A / YOLO-B theo hình học & Raw Diagnostics (`app.py`):**
   - Gỡ bỏ hoàn toàn điều kiện pixel cứng `cy > 0.58 * H`.
   - `_filter_unconfirmed_signal_detections()` thực hiện liên kết đèn tín hiệu có căn cứ hình học: loại đèn nằm bên trong bbox phương tiện YOLO-A, ưu tiên liên kết theo `signal_roi` (biên 25%, tối thiểu 24px), hoặc loại đèn nằm trên bề mặt đường phía dưới của `road_roi.polygon`.
   - Ghi nhận đầy đủ `frame_metadata["raw_diagnostics"]` (`yolo_a_raw_count`, `yolo_b_raw_count`, `yolo_b_associated_count`, `signal_roi_confirmed`, `signal_inference_mode`).
2. **Tinh chỉnh Zone 3 (`source/spatial_intelligence.py`):**
   - `compute_post_line_violation_region()` sử dụng biên co giãn theo phối cảnh (`pad_x = max(2.0, 2% corridor)`, chiều sâu `max(22.0, min(0.20*ch, 0.22*min(W, H)))`), không ép `pad=0` và không yêu cầu toàn bộ bbox nằm trong Zone 3.
3. **Tab `Nhận diện AI` tự động 100%, ẩn Geometry Review cho mọi vai trò (`templates/index.html`):**
   - `openGeometryReviewUI()` luôn ẩn `#uploadGeometryReview` cho cả người dùng public lẫn Admin.
   - Bỏ dropdown chọn chế độ xử lý thừa; tab chỉ còn: Video/ảnh đầu vào, Video/ảnh kết quả, Chọn file, Nút Xử lý, và `Kết quả nhận diện giao thông`.
   - Khi thiếu dữ liệu hình học, trả đúng thông báo: *"Không đủ dữ liệu để xác minh vi phạm trên video này."*
4. **Tách biệt rõ `Camera giao thông` và `Hồ sơ vi phạm` (`templates/index.html`):**
   - Đổi toàn bộ điều hướng và tiêu đề `Quản trị Admin` → **`Hồ sơ vi phạm`**.
   - Chuyển toàn bộ khối cấu hình camera (`Road ROI`, `Lane ROI`, `Stop-line`, `Signal ROI`, `Vector hướng lưu thông`, lưu cấu hình theo camera) sang tab **`Camera giao thông`** (chỉ Admin mới truy cập được; Customer chỉ xem `Camera công cộng` ở chế độ chỉ đọc).
   - Loại bỏ `Thời điểm frame đại diện` (`#roiFrameTime`) và `Dropdown chiều vượt vạch` (`#roiDirection`); nút `Lấy ảnh mới nhất từ camera` lấy trực tiếp khung hình mới nhất từ luồng camera / video.
   - Trang **`Hồ sơ vi phạm`** chỉ tập trung quản trị sự kiện, dashboard thống kê tách biệt hồ sơ mô phỏng (`DEMO`), xem bằng chứng, xác minh / bác bỏ.
5. **Xuất biên bản PDF từ hồ sơ thực (`app.py`, `templates/index.html`):**
   - Thêm endpoint `GET /api/admin/violations/<int:violation_id>/report.pdf` (yêu cầu quyền Admin, trả `403` cho public).
   - Sinh tệp PDF A4 tiếng Việt bằng Pillow gồm đầy đủ: Mã sự kiện, Thời gian, Camera, Địa điểm, Hành vi, Loại phương tiện, Biển số (`UNKNOWN` nếu chưa đọc được), Trạng thái đèn, Timestamp crossing, Trạng thái xác minh, ảnh bằng chứng 4 ô (Original, Annotated, Vehicle Crop, Plate Crop), và ghi chú pháp lý bắt buộc: *"Đây là bản ghi nhận / dự thảo phục vụ xác minh nghiệp vụ, không thay thế biên bản xử phạt hành chính chính thức."*
   - Gắn nút **`Xuất biên bản PDF`** trực tiếp trên bảng danh sách và modal chi tiết tại `Hồ sơ vi phạm`.

---

## 2. Kiểm tra điều kiện đóng băng (28/11/2026)

| Hạng mục | Trạng thái | Bằng chứng / Ghi chú trung thực |
|---|---|---|
| Upload tự động, không có Geometry Review bắt buộc | **ĐẠT** | `templates/index.html` + `tests/test_task14i_recovery.py` |
| Camera giao thông Admin hoạt động độc lập, tách khỏi Hồ sơ vi phạm | **ĐẠT** | `templates/index.html` + RBAC tests trong `338/338 PASS` |
| Đúng target road, Stop-line, Violation Region, Public overlay sạch | **ĐẠT** | `reports/task14i_target_road_logic_recovery/before_after_visuals/` (`398`, `420`, `cctv_6s`, `Download`) |
| Có positive red-light event thật + đầy đủ evidence | **ĐẠT** | `420`, `428`, `cctv_6s_h264.mp4` xác nhận vi phạm thực + ảnh crop xe/biển số |
| Không false positive trên video đối chứng âm (`Download.mp4`) | **ĐẠT** | `0` vi phạm giả |
| Xuất biên bản PDF | **ĐẠT** | `GET /api/admin/violations/<id>/report.pdf` kiểm chứng `%PDF-` + quyền Admin `403/200` |
| Bảo toàn source, checkpoint (`models/`), `training_results/`, DB (`data/traffic_evidence.db`) | **ĐẠT** | Không thay đổi checkpoint, không sửa DB schema hay `source/plate_validator.py` |
| Regression Suite cuối cùng | **ĐẠT** | `338/338 PASS`, `ACTUAL_EXIT_CODE: 0` (`final_test_results.txt`) |
| Kiểm thử click-through trên Chrome trực tiếp | **CHƯA XÁC MINH** | Máy hiện chưa bật `DevToolsActivePort` trên Chrome; đã kiểm chứng đầy đủ qua Flask `test_client()` và HTML/JS contract tests. |

## 3. Các hạn chế còn lại được ghi nhận trung thực cho báo cáo H02

1. **AutoGeometry tự xác nhận Stop-line trên video mờ:** AutoGeometry hiện tự xác nhận `4/12–8/12` thành phần và giữ cơ chế an toàn `NEEDS_CONFIRMATION` (không đoán bừa vạch dừng khi vạch sơn bị khuất/mờ); trên camera cố định có cấu hình trong `Camera giao thông`, hệ thống vận hành chính xác hoàn toàn.
2. **Tesseract OCR trên biển số kích thước nhỏ / mờ:** Crop biển số từ YOLO-C chính xác và gắn đúng track phương tiện vi phạm, nhưng Tesseract trên ảnh nhỏ trả `UNKNOWN` (trung thực không đoán bừa ký tự sai, từ chối đúng `TẬP LÁI`). Hướng phát triển tiếp theo cho báo cáo H02: tích hợp CRNN / PaddleOCR chuyên biệt cho biển số Việt Nam 2 dòng.
