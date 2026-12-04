# TASK 14A — ROOT CAUSE ANALYSIS (RCA)

## 1. Kiến trúc hình học & phân vùng không gian trước Task 14A

Trước Task 14A (sau Task 12A–13B), hệ thống đã có `UnifiedSpatialModel`, `CorridorEnforcementBinding` và đánh giá 5 tầng `VehicleSpatialAssessment`, nhưng còn **5 khoảng trống kỹ thuật thực chất** cản trở việc đóng gói nghiệp vụ kiểm soát vượt đèn đỏ theo từng hành lang:

1. **Thiếu 3 vùng chuyên biệt theo hành lang (Zones 2, 3, 4):**
   - `CorridorEnforcementBinding` mới giữ `corridor_polygon` (Zone 1), `signal_roi` và `stop_line_endpoints`, chưa tách tường minh:
     - **Zone 2 (`stop_line_search_region`):** vùng tìm vạch dừng bị chặn chặt trong biên hành lang thay vì tìm toàn khung hình.
     - **Zone 3 (`post_line_violation_region`):** đa giác nhỏ có phối cảnh ngay **sau** vạch dừng của đúng hành lang đó, không được lan sang làn ngược chiều hay bao trùm toàn ngã tư.
     - **Zone 4 (`warning_region`):** vùng hậu kiểm theo dõi sau Zone 3 để thu thập bằng chứng/crop tốt hơn nhưng tuyệt đối không tự kích hoạt vi phạm.
2. **`ViolationEngine.evaluate()` chưa kiểm chứng điểm tiếp đất nằm trong `post_line_violation_region`:**
   - Trước Task 14A, `ViolationEngine` kiểm tra khoảng cách có hướng qua đoạn `stop_line` hữu hạn và trạng thái đèn đỏ tại thời điểm vượt vạch, nhưng chưa ràng buộc trực tiếp với đa giác Zone 3 (`post_line_violation_region`) của từng hành lang.
3. **Mất hướng đã xác nhận khi tái liên kết track qua khoảng che khuất ngắn (`inherit_track`):**
   - Trong `app.py`, khi `VehicleTrackLedger` tái liên kết `old_tid -> new_tid`, `vehicle_zone_filter.inherit_track()` đã cập nhật `zone_decision`, nhưng `spatial_assessment` không được tính lại theo hướng kế thừa (`zd.direction`), khiến track mới bị tạm giữ ở `corridor_pending` đúng tại frame vượt vạch.
4. **Cắt ROI đèn tín hiệu quá hẹp theo phương ngang cho đèn trụ dọc:**
   - Trong `detect_signals_on_confirmed_roi()`, công thức `pad_x = max(8, roi_w * 0.2)` với đèn trụ dọc hẹp (`37x120 px` trên `cctv_6s_h264.mp4`) tạo dải crop quá mảnh (`scale ~ 3.8x`), làm YOLO-B bỏ lỡ tín hiệu `red_light` ngay trên khung hình đèn đỏ rõ rệt; cân bằng padding theo `max(roi_w, roi_h * 0.25)` khôi phục ngay độ tin cậy `0.77–0.85` mà không bao giờ suy diễn `UNKNOWN -> RED`.
5. **Bố cục hiển thị vi phạm vượt đèn đỏ chưa đạt chuẩn nghiệm thu trực quan:**
   - `draw_traffic_zone()` vẽ vạch dừng màu vàng thay vì đỏ; khung vi phạm chưa tách nhãn đỏ `Vượt đèn đỏ`, nhãn vàng `Loại: Car/Motorcycle/Bus/Truck`, và chưa vẽ inset ảnh crop biển số phóng to riêng cho từng xe kèm OCR ngay bên dưới.

---

## 2. Phân tích thực nghiệm các điểm nghẽn còn tồn tại trên 4 video thực tế (Trung thực tuyệt đối)

### 2.1. `Download.mp4` — Đèn treo ngang trên giàn cao (`x=500..582, y=68..106`)
- **Hiện tượng:** AutoGeometry đạt `lane_roi = validated (0.981)`, `allowed_direction = up (0.955)`, tách đúng `corridor_up_01` (primary) và `corridor_left_01` (crossing), loại đúng 3 cụm crosswalk và phát hiện vạch dừng thực `[17, 508, 308, 508]` (sai số trục `y` chỉ `4.0 px` so với GT thủ công `y=512`), nhưng `signal_roi` vẫn là `unknown`.
- **Nguyên nhân gốc rễ đã xác minh:** Checkpoint YOLO-B V2 hiện đang bị đóng băng (không được huấn luyện lại trong phạm vi Task 14A) được huấn luyện thiên về cụm đèn dọc; cụm đèn ngang gắn trên giàn cao `Download.mp4` không được YOLO-B phát hiện ở full-frame, trong khi biển báo "Cấm đi ngược chiều" bên trái `[125, 100, 145, 130]` đã bị bộ lọc hình học loại bỏ đúng để tránh nhận nhầm.
- **Kết luận an toàn:** Giữ `decision_state = NEEDS_CONFIRMATION`, `0` vi phạm giả. Để tự động hóa đèn ngang cần fine-tune bổ sung dữ liệu đèn ngang cho YOLO-B trong đợt huấn luyện ngoài Task 14A, hoặc Admin xác nhận `signal_roi` thủ công.

### 2.2. `cctv_6s_h264.mp4` — Vi phạm vượt đèn đỏ thật dưới bóng cây & giới hạn của YOLO-A đóng băng
- **Hiện tượng quan sát bằng mắt trên lưới pixel:** Có **1 xe máy thực tế vượt đèn đỏ** (`f25` ở `y2≈555` trước vạch `y=475` → vượt vạch `y=475` trong khoảng `f28–f35` khi đèn đỏ `29→28` → `f45` ở `y2≈360`, `f85` ở `y2≈190`).
- **AutoGeometry (Upload chưa xác nhận):** `signal_roi = validated (0.968, IoU=0.7569)`, `stop_line = candidate [404, 470, 578, 470]` (sai số `y` chỉ `5.0 px` so với GT `y=475`), nhưng do clip 6 giây chỉ có 1–2 phương tiện di chuyển nên không đủ tối thiểu 6–8 quỹ đạo độc lập để xác thực `lane_roi`/`allowed_direction` → giữ đúng `NEEDS_CONFIRMATION`, `0` vi phạm giả.
- **Thử nghiệm `ADMIN_CONFIRMED` trên DB tạm:** Dù `signal_roi` nhận đèn đỏ ổn định (`0.77–0.85`), 4 vùng (`Z1/Z2/Z3/Z4`) khớp chính xác mặt đường (`cctv_6s_h264_admin_confirmed_4zones_f35.png`), hệ thống vẫn ghi nhận `0` sự kiện trên DB tạm do **detector YOLO-A đóng băng bị mất phát hiện xe máy liên tục 5 khung hình (`f33–f37`)** đúng lúc xe máy đi qua bóng râm tán cây cắt ngang vạch dừng (ByteTrack tạo Track ID mới `4` sau gap ở `f38`, rồi mất tiếp đến `f45` tạo Track ID `5`).
- **Kết luận trung thực:** Đây là giới hạn có thật của checkpoint YOLO-A đóng băng trong điều kiện tương phản bóng râm mạnh + video 16 fps, không được phép hạ ngưỡng an toàn hay giả lập sự kiện. Luồng positive end-to-end đầy đủ được chứng minh rõ bằng fixture tổng hợp tách biệt hoàn toàn với video thực.

### 2.3. `giao_thong_nga_tu.mp4` & `test_traffic.mp4`
- `giao_thong_nga_tu.mp4` (`52 frames`, 1.73s): `signal_roi = validated (0.989, IoU=0.875)`, `stop_line = candidate [91, 432, 480, 432]` (sai số `y` chỉ `3.0 px` so với GT `y=435`). Hai xe máy phía trước đứng yên (xe giữa `59-K2 894.26` đã dừng sẵn trên vạch đi bộ từ `f0`), nên không có luồng quỹ đạo đủ để tự xác thực làn/hướng và không có sự kiện vượt vạch mới → `NEEDS_CONFIRMATION`, `0` vi phạm (đúng nghiệp vụ).
- `test_traffic.mp4` (4K, ngã tư đông hỗn hợp trước Gigamall): `road_y_min_ratio = 0.7708` (`road_roi IoU = 0.8200`), không có đèn tín hiệu giám sát một nhánh hay vạch dừng đơn lẻ → `NEEDS_CONFIRMATION`, `0` vi phạm (đúng nghiệp vụ).
