# TASK 14I — Known-Good Logic Comparison (Task 14D → 14E → 14F → 14G → 14H → 14I)

## 1. Mục tiêu so sánh

Phân tích sự tiến hóa của logic nhận diện phương tiện, đèn tín hiệu, stop-line, vùng vi phạm (Zone 3) và luồng giao diện Upload qua các mốc Task 14D → 14I để phân biệt:
- Những cải tiến **đúng hướng** cần giữ nguyên.
- Những điểm **lệch nghiệp vụ / hồi quy hiển thị** đã xuất hiện khi chạy thực tế trên Web UI và cách Task 14I khắc phục triệt để.

## 2. Bảng đối chiếu chi tiết theo từng thành phần

| Thành phần | Task 14D | Task 14E | Task 14F | Task 14G | Task 14H | Task 14I (Khôi phục & Chuẩn hóa) |
|---|---|---|---|---|---|---|
| **Kiến trúc phát hiện phương tiện** | YOLO-A + PreTrackByteTracker + 4-Zone SpatialIntelligence | Thêm Road Scope Filtering (lọc xe ngoài đường/quá xa) | **Crossing-Event-First** (`CrossingGate` + `EventClassifier` + `StopLineBackground`) | Giữ nguyên | Giữ nguyên | **Giữ nguyên 100%** kiến trúc Crossing-Event-First + Bicycle Guard |
| **Hiển thị box phương tiện trên video thường** | Vẽ box vàng cho mọi xe đủ điều kiện | Vẽ box vàng cho mọi xe đủ điều kiện | Vẽ box vàng cho xe trong corridor + box đỏ cho xe vi phạm | Giữ nguyên | Giữ nguyên | **Ẩn hoàn toàn box vàng xe bình thường** trên video tracked thường (`show_debug_overlay=False`); chỉ vẽ box đỏ `Vượt đèn đỏ` + `Loại: ...` + plate inset cho xe đã xác nhận vi phạm |
| **Phân tách YOLO-A / YOLO-B khi chưa confirm Signal ROI** | Full-frame YOLO-B, không lọc vùng mặt đường | Giữ nguyên | Đồng bộ HUD với YOLO-B lit lamps | Giữ nguyên | Giữ nguyên | **Thêm `_filter_unconfirmed_signal_detections()`**: loại mọi box tín hiệu có `cy > 0.58*H` hoặc nằm trong bbox xe YOLO-A → triệt tiêu lỗi đèn hậu xe máy/ô tô bị gán nhãn `Đèn đỏ` |
| **Zone 3 (Post-line Violation Region)** | Polygon sau vạch dừng theo `allowed_direction` | Giữ nguyên | Giữ nguyên | Giữ nguyên | Giữ nguyên | **Siết `pad_x = 0.0`, `pad_y = 0.0`** trong `compute_post_line_violation_region()` → Zone 3 nằm gọn 100% trong corridor, không tràn lề đường hoặc làn ngược chiều |
| **Luồng Upload Public trên Web UI** | Upload tự động, không bắt vẽ | Upload tự động + Violation-Only Result UI | Giữ nguyên | Mở `#uploadGeometryReview` cho cả public & admin khi `needs_confirmation=True` | Hiển thị 12-component breakdown trên panel Geometry Review | **Upload Public 100% tự động**: `openGeometryReviewUI()` tự ẩn khi `!adminView`; khi thiếu dữ liệu hình học chỉ hiện thông báo gọn *"Không đủ dữ liệu để xác minh vi phạm trên video này."* (vẫn giữ nguyên API & Admin workflow) |
| **OCR đa khung hình & Chống `TẬP LÁI`** | Single-best OCR | Giữ nguyên | Thêm Bicycle Guard | Giữ nguyên | Thêm `_char_level_multiframe_consensus()` | **Giữ nguyên 100%** + giữ nguyên `source/plate_validator.py` |
| **Regression Runner Exit Code** | PowerShell `2>&1 \| Tee-Object` dễ trả exit 1 | Giữ nguyên | Giữ nguyên | Giữ nguyên | `scripts/run_regression.py` (`ACTUAL_EXIT_CODE=0`) | **Giữ nguyên 100%** |

## 3. Kết luận kỹ thuật

- **Không rollback mù quáng**: toàn bộ thành quả đúng của Task 14D–14H (`CrossingGate`, `EventClassifier`, `StopLineBackground`, 12-component AutoGeometry, multi-frame OCR consensus, `scripts/run_regression.py`) được bảo toàn nguyên vẹn.
- **Khắc phục trúng 4 nguyên nhân gốc rễ** gây ra 12 biểu hiện lỗi trên giao diện thực tế người dùng chụp lại:
  1. Lọc triệt để false-positive `Đèn đỏ` từ đèn hậu xe trên mặt đường khi YOLO-B chạy full-frame.
  2. Tắt hoàn toàn box vàng xe bình thường trên video đầu ra public (chỉ giữ cho `show_debug_overlay=True` và ảnh tĩnh `use_tracking=False`).
  3. Khóa Zone 3 hoàn toàn bên trong `corridor_polygon` (`pad_x = pad_y = 0.0`).
  4. Ẩn Geometry Review khỏi người dùng public, khôi phục trải nghiệm `CHỌN VIDEO → XỬ LÝ AI → HIỂN THỊ KẾT QUẢ`.
