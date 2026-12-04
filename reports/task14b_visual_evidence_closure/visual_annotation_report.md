# TASK 14B — VISUAL VIOLATION ANNOTATION REPORT

## 1. Bố cục hiển thị vi phạm vượt đèn đỏ đã triển khai (`draw_confirmed_violation_annotation`)

Hàm `draw_confirmed_violation_annotation()` trong `app.py` chỉ được gọi **sau khi `ViolationEngine` xác nhận sự kiện vượt đèn đỏ hợp lệ** (không bao giờ vẽ khung đỏ khi xe mới được detect, dừng chờ đèn, đi vào vùng vi phạm mà không vượt vạch, hoặc đi làn đối diện/bên kia đường).

Mỗi phương tiện vi phạm hợp lệ được vẽ độc lập gồm:
1. **Bounding box màu đỏ (`(0, 0, 255)`, dày 3px)** bao quanh toàn bộ phương tiện + **điểm tiếp đất (`contact_point`)** tròn đỏ viền trắng tại `(cx, y2)`.
2. **Nhãn cảnh báo màu đỏ `Vượt đèn đỏ · ID <track_id>`** phía trên bounding box trên dải nền tối chống chói.
3. **Nhãn loại phương tiện màu vàng** (`Loại: Car`, `Loại: Motorcycle`, `Loại: Bus`, `Loại: Truck`) ngay dưới dòng `Vượt đèn đỏ` (kèm `corridor_id` khi bật `show_debug_overlay`).
4. **Ảnh crop biển số phóng to dạng inset riêng** trích từ frame tốt nhất của đúng Track/Journey đó (`resolve_violation_plate_from_crops`), đóng khung viền vàng nằm gọn bên trong vùng xe (với ô tô rộng) hoặc ngay phía trên nhãn cảnh báo (với xe máy hẹp như `cctv_6s_h264.mp4`).
5. **Chuỗi OCR (`OCR: <biển số>` hoặc `OCR: UNKNOWN`)** hiển thị ngay bên dưới ảnh crop phóng to. Không bao giờ tự tạo biển số giả khi OCR không đạt ngưỡng hợp lệ.
6. **Stop-line segment màu đỏ (`Vạch dừng`)** + **vùng `post_line_violation_region` bán trong suốt màu đỏ** vẽ đúng theo từng hành lang được xác nhận.

## 2. Xác minh trực quan trên ảnh trích xuất thực tế từ 4 video CCTV thật

Toàn bộ ảnh đều được trích xuất trực tiếp từ video gốc trong `datasets/test_videos/` (không dùng ảnh Internet):

- **`1795532625420_...confirmed_violation_vid1.jpg` (VinFast sedan vượt đèn đỏ):**
  - Khoanh đỏ duy nhất xe VinFast (`Vượt đèn đỏ · ID 2`, `Loại: Car`), inset phóng to rõ biển số thực `47A-395.30` bên trong khung xe kèm `OCR: UNKNOWN` (do crop 67x28 px nén CCTV khiến Tesseract không đạt ngưỡng auto-accept).
  - Xe máy áo xanh dừng trước vạch giữ nguyên khung vàng bình thường (`Xe máy`), xe tải xanh chạy cắt ngang bị lọc loại — **0 cảnh báo giả**.
- **`1795532625428_...confirmed_violation_vid1.jpg` (Toyota Innova vượt đèn đỏ):**
  - Khoanh đỏ duy nhất Toyota Innova (`Vượt đèn đỏ · ID 1`, `Loại: Car`), inset phóng to biển số 2 dòng thực bên trong khung xe, xe tải xanh đi ngược chiều bên trái không bị khoanh đỏ — **0 cảnh báo giả**.
- **`1795532625410_...confirmed_violation_vid1.jpg` (Toyota Vios TẬP LÁI vượt đèn đỏ):**
  - Khoanh đỏ duy nhất xe Vios (`Vượt đèn đỏ · ID 2`, `Loại: Car`); YOLO-C crop biển phụ chữ nhật `TẬP LÁI` phía sau xe, OCR trung thực hiển thị `OCR: UNKNOWN`; xe máy chạy phía xa không bị cảnh báo nhầm.
- **`cctv_6s_h264_confirmed_violation_vid1.jpg` (Xe máy vượt đèn đỏ):**
  - Khoanh đỏ duy nhất xe máy vi phạm (`Vượt đèn đỏ · ID 5`, `Loại: Motorcycle`); do bbox xe máy hẹp, inset crop biển số tự động đặt gọn phía trên dải tiêu đề để không che khuất xe.

## 3. Cô lập đa phương tiện & chống nhầm lẫn biển số
- Dữ liệu `violation_plate_crop`, `violation_plate_text`, `violation_vehicle_type`, `violation_corridor_id` được lưu riêng theo từng khóa `track_id` trong `track_history[track_id]`.
- Đã kiểm thử tự động trong `test_confirmed_violation_visual_layout_and_multi_vehicle_plate_isolation` xác nhận 2 xe vi phạm cùng lúc có 2 khung đỏ, 2 nhãn và 2 inset crop biển số hoàn toàn tách biệt (không lẫn pixel giữa hai xe).
