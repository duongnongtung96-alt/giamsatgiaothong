# TASK 14I — Model & Class Mapping Audit (YOLO-A / YOLO-B / YOLO-C)

## 1. Kiểm tra tách biệt checkpoint và class map

| Model | Checkpoint Path | Class Map thực tế | Vai trò duy nhất |
|---|---|---|---|
| **YOLO-A** | `models/yoloA/best.pt` | `{0: 'bus', 1: 'car', 2: 'motorbike', 3: 'truck'}` (alias `motorbike → motorcycle` qua `VEHICLE_CLASS_ALIASES`) | Phát hiện phương tiện giao thông |
| **YOLO-B** | `models/yoloB/best.pt` | `{0: 'green', 1: 'red', 2: 'yellow'}` (ánh xạ qua `SIGNAL_CLASS_STATES`) | Phát hiện trạng thái đèn tín hiệu giao thông |
| **YOLO-C** | `models/yoloC/best.pt` | `{0: 'license_plate'}` | Phát hiện vùng biển số xe trên crop phương tiện vi phạm |

- **Xác nhận:** Không có lỗi tráo file checkpoint hay trùng lặp class map giữa YOLO-A và YOLO-B. `validate_three_model_config()` kiểm tra chặt chẽ trước khi khởi chạy.

## 2. Nguyên nhân gốc rễ hiện tượng "xe máy bị gắn nhãn `Đèn đỏ`" trên ảnh thực tế

- Trong `app.py` (`process_traffic_frame()`), khi `signal_roi_confirmed == False` (luồng upload tự động chưa có `signal_roi` xác nhận), `signal_detector.predict(**predict_kwargs_b)` chạy trên **toàn bộ khung hình (full-frame)**, bao gồm cả nửa dưới mặt đường (`y > 0.58 * H`).
- Trên các video giao thông thực tế (như video `398`), đèn hậu / đèn phanh màu đỏ rực của xe máy hoặc ô tô đang dừng/di chuyển trên mặt đường có đặc trưng màu đỏ tròn tương tự bóng đèn giao thông khi nhìn ở độ phân giải nhỏ.
- Kết quả: YOLO-B phát hiện nhầm đèn hậu xe trên mặt đường thành class `red`, và vòng lặp vẽ ở `app.py` lập tức vẽ box màu vàng/cyan kèm nhãn **`Đèn đỏ`** trực tiếp lên thân xe máy!

## 3. Biện pháp xử lý tại `app.py` (Task 14I)

Đã bổ sung hàm `_filter_unconfirmed_signal_detections()` trong `app.py` và áp dụng **trước** bước `detect_signal_state()`, `display_signal_state` và bước vẽ nhãn đèn:

1. **Khi `signal_roi_confirmed == True`:** giữ nguyên kết quả YOLO-B từ crop ROI đèn đã xác nhận (không can thiệp).
2. **Khi `signal_roi_confirmed == False` (full-frame):**
   - Loại bỏ mọi box đèn có tâm dọc `cy > 0.58 * frame_height` (đèn tín hiệu giao thông luôn treo trên cột/giá long môn ở phần trên khung hình, không bao giờ nằm trên mặt đường phía dưới).
   - Loại bỏ mọi box đèn có tâm `(cx, cy)` nằm lọt bên trong bất kỳ bbox phương tiện nào từ `raw_normalized_a` (`car`, `motorcycle`/`motorbike`, `truck`, `bus`, `bicycle`).

## 4. Kiểm chứng đơn vị

Đã kiểm chứng trực tiếp qua `tests/test_task14i_recovery.py`:
- `test_unconfirmed_signal_filter_rejects_road_level_and_vehicle_taillight`: giữ đúng đèn trên cao `(580, 40, 610, 95)`, loại bỏ 100% box `red` nằm trong bbox xe máy/ô tô và box `red` ở nửa dưới mặt đường.
- `test_confirmed_signal_roi_is_not_filtered_by_unconfirmed_guard`: bảo toàn nguyên vẹn hành vi khi `signal_roi_confirmed=True`.
