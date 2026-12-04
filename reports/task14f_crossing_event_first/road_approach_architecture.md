# TASK 14F — ROAD, APPROACH & CROSSING-EVENT-FIRST ARCHITECTURE

## 1. Chuyển dịch kiến trúc cốt lõi

Trước TASK 14F:
```
YOLO-A toàn frame -> Tracking toàn bộ xe -> Filtering -> ViolationEngine
```

Sau TASK 14F:
```
Road Topology (one_way / two_way / multi_approach / unknown)
  -> Target Approach / Lane Corridor (độc lập theo hướng)
  -> YOLO-B Signal Monitoring (timeline theo frame + advisory HUD nhất quán)
  -> Local Stop-line Crossing Gate (pre-line strip -> segment -> post-line strip)
  -> Crossing Candidate Event (contact point + signed distance + direction + signal AT crossing frame)
  -> ViolationEngine Red-Light Validation (không nhận xe bắt đầu sau vạch, không nhận xe vượt lúc xanh/vàng)
  -> Event-First YOLO-A Vehicle Classification + Bicycle/Non-Motor Guard
  -> YOLO-C Plate Detection + Multi-frame OCR + Plate Validation
  -> Evidence Bundle (Vehicle Crop, Plate Crop, Original Frame, Annotated Frame, Video) -> DB / Violation-Only UI
```

## 2. Các tầng không gian & quy tắc ràng buộc

1. **Road ROI (không phải detection scope cuối cùng):**
   - Đa giác phối cảnh mặt đường (`source/spatial_intelligence.py`) chỉ giới hạn bề mặt đường tổng thể (bỏ pillarbox, đường chân trời xa, vỉa hè/cửa hàng).
   - Khi một approach đã có **Local Crossing Gate**, các phương tiện ở xa ngoài vùng gate (`not gate.in_zone(contact)`) bị loại trực tiếp (`outside_local_crossing_gate`) trước khi đi vào `TrackLedger`, `CropBuffer` và `ViolationEngine`.
2. **Target Approach & Road Topology (`source/media_analysis.py`, `source/spatial_intelligence.py`):**
   - Phân tách `one_way`, `two_way`, `multi_approach`, `unknown` bằng `classify_road_topology()`.
   - Mỗi `CorridorEnforcementBinding` liên kết độc lập: `corridor_id` + `corridor_polygon` + `allowed_direction` + `signal_roi` + `stop_line_endpoints` + `post_line_violation_region`.
   - Đường hai chiều tuyệt đối không dùng chung stop-line/signal giữa hai chiều đối nghịch; xe ở làn đối diện hoặc cắt ngang không vào được `CrossingGate` của approach đang giám sát.
3. **Stop-line Candidates (`source/stop_line_background.py` + `source/media_analysis.py`):**
   - Kết hợp 3 nguồn đề xuất ứng viên: `YOLO-D` (segmentation), `OpenCV Hough` (đa khung hình), và `background_paint` (trích xuất từ ảnh nền trung vị thời gian `median_gray` bằng vertical top-hat + horizontal opening, lọc vạch người đi bộ bằng solidity >= 0.80 và độ dốc).
   - Mọi ứng viên từ cả 3 nguồn đều phải đi qua cùng cổng kiểm định hình học `_evaluate_stop_line_candidate()` (loại crosswalk, lề đường, nhánh khác; không tự bịa tọa độ khi thiếu bằng chứng).
4. **Local Stop-line Crossing Gate (`source/crossing_gate.py`):**
   - Một `CrossingGate` gắn với đúng một approach (`corridor_id`, `stop_line_id`, `direction`, hai đầu mút `p1, p2`).
   - Vùng cục bộ gồm:
     - **Pre-line observation strip:** chiều sâu `pre_depth = max(120px, 0.28 * axis_extent)` phía trước vạch.
     - **Stop-line segment:** tính bằng khoảng cách có dấu `signed_distance(pt)` và tham số đoạn `segment_param(pt) ∈ [-0.10, 1.10]` (hỗ trợ mọi hướng `up/down/left/right` và vạch nghiêng góc bất kỳ, không dùng global Y).
     - **Post-line confirmation strip:** chiều sâu `post_depth = max(60px, 0.12 * axis_extent)` ngay sau vạch.
   - Điều kiện phát sinh `CrossingCandidate`:
     - `first_side == "pre"` (xe bắt đầu sau vạch không bao giờ tạo crossing).
     - `pre_count >= 2` quan sát trước vạch trong vùng gate.
     - Chuyển dịch có dấu `prev_sd < 0.0 <= cur_sd`, vector chuyển động khớp `allowed_direction`, và nằm trên đoạn vạch dừng.
     - Truy xuất trạng thái đèn **tại đúng frame crossing** (`signal_at(crossing_frame_index)`): nếu cửa sổ ngay trước crossing có `green` -> phân loại `crossing_green`, tuyệt đối không thăng cấp thành `crossing_red`.
5. **Event-First Vehicle Classification & Bicycle Protection (`source/event_classifier.py`):**
   - Chỉ chạy xác minh lại YOLO-A trên bộ crop tốt nhất của chính sự kiện vượt đèn đỏ (`verify_vehicle_class_on_crops`).
   - Do checkpoint YOLO-A hiện tại chỉ có 4 lớp `{bus, car, motorbike, truck}` (không có lớp `bicycle`), mọi phương tiện 2 bánh (`motorcycle`) đều phải có **bằng chứng biển số thực tế từ YOLO-C** (`plate_evidence=True`); nếu không có bằng chứng biển số -> phân loại `EXCLUDED_NON_MOTOR_UNVERIFIED` và không tạo hồ sơ vi phạm xe cơ giới.
6. **Hiển thị Video & Web UI (`app.py`, `templates/index.html`):**
   - Chế độ công khai (chưa xác nhận): không vẽ khung xanh Road ROI rộng và không vẽ candidate nét đứt trên video thường (chỉ bật khi `show_debug_overlay=True`); HUD hiển thị trạng thái đèn đồng nhất với box đèn YOLO-B phát hiện (`display_signal_state`) mà vẫn giữ `ViolationEngine` fail-closed.
   - Chế độ xác nhận: vẽ đường **LIỀN màu đỏ** `Vạch dừng`, vùng `Vùng vi phạm` bán trong suốt đúng làn, khung đỏ `Vượt đèn đỏ` + loại xe + inset biển số chỉ cho xe vi phạm thật.
   - Bảng kết quả `Kết quả nhận diện giao thông`: chỉ hiển thị hồ sơ vi phạm vượt đèn đỏ đã xác nhận; ẩn hoàn toàn dòng debug `Pipeline / OCR / Frame / Detection counts` khỏi giao diện công khai (chỉ hiển thị trong `adminView`).
