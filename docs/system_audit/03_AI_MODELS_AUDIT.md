# 03 – AI MODELS FORENSIC AUDIT (YOLO-A / YOLO-B / YOLO-C / YOLO-D & OCR)

Tất cả thông số dưới đây được trích xuất trực tiếp bằng cách load 4 checkpoint hiện hành qua `app.load_models()` (`app.py:L800-L863`) và kiểm tra đối chiếu với `source/model_config.py`.

---

## 1. Bảng tổng hợp 4 mô hình đang chạy thực tế

| Thuộc tính | YOLO-A (Vehicle) | YOLO-B (Traffic Light) | YOLO-C (License Plate) | YOLO-D (Stop Line) |
|---|---|---|---|---|
| **Role contract** | `vehicle_detector` (`required=True`) | `traffic_light_detector` (`required=True`) | `plate_detector` (`required=True`) | `stop_line_detector` (`required=False`) |
| **Checkpoint path** | `models/yoloA/best.pt` | `models/yoloB/best.pt` | `models/yoloC/best.pt` | `models/yoloD/best.pt` |
| **SHA-256 (16 ký tự)** | `AF0D61101F345B00` (50K) | `E1A3490112B73544` (V2) | `41652FC8A0C83E67` (Hybrid) | `68575DF006A5D0A6` (40E) |
| **YAML kiến trúc** | `models/yoloA/yolo11n_cbam_vehicle_A.yaml` | `models/yoloB/yolo11n_cbam_traffic_light_B.yaml` | `models/yoloC/yolo11n_cbam_plate.yaml` | `models/yoloD/yolo11n-seg-cbam.yaml` |
| **Task** | `detect` | `detect` | `detect` | `segment` |
| **Tổng layers / CBAM** | `25` layers / **CBAM Layer 17** | `25` layers / **CBAM Layer 17** | `25` layers / **CBAM Layer 17** | `25` layers / **CBAM Layer 17** |
| **Head inputs (`f`)** | `Detect(f=[17, 20, 23])` | `Detect(f=[17, 20, 23])` | `Detect(f=[17, 20, 23])` | `Segment(f=[17, 20, 23])` |
| **Parameters** | `2,594,878` | `2,594,683` | `2,594,293` | `2,847,061` |
| **GFLOPs (`imgsz=640`)** | `6.50` | `6.50` | `6.50` | `9.79` |
| **Class ID & Names** | `0:bus, 1:car, 2:motorbike, 3:truck` | `0:green, 1:red, 2:yellow` | `0:license_plate` | `0:stop_line` |
| **CBAM module origin** | `ultralytics.nn.modules.conv.CBAM` (`.venv`) | `ultralytics.nn.modules.conv.CBAM` | `ultralytics.nn.modules.conv.CBAM` | `ultralytics.nn.modules.conv.CBAM` |
| **Validator lúc load** | `validate_class_mapping` + `validate_cbam_compatibility(17)` | `validate_class_mapping` + `validate_cbam_compatibility(17)` | `validate_class_mapping` + `validate_cbam_compatibility(17)` | + `validate_segmentation_compatibility` |
| **Trạng thái** | **VERIFIED** | **VERIFIED** | **VERIFIED** | **VERIFIED** |

---

## 2. Kiểm toán chi tiết từng mô hình

### 2.1. YOLO-A – Vehicle Detection
- **Cấu hình runtime mặc định:** `imgsz_a = 640`, `conf_a = 0.35` (`templates/index.html:L125-L126`, `app.py:L7280`). Không truyền tham số `iou` tường minh trong `predict()` nên dùng mặc định của Ultralytics (`iou=0.7`).
- **Ánh xạ lớp:** `VEHICLE_CLASS_ALIASES = {"motorbike": "motorcycle"}` (`source/model_config.py:L25`) dùng để thống nhất nhãn nghiệp vụ.
- **Lọc không gian & tích hợp Tracking:** Trước khi đưa vào `PreTrackByteTracker`, detection đi qua `DetectionFilter` (`source/vehicle_zones.py:L270`) để lọc theo `vehicle_detection_roi` (Road ROI) và loại box quá nhỏ/nhiễu. Sau tracking, kết hợp `VehicleZoneFilter` và `UnifiedSpatialModel` để phân loại làn/hướng.
- **Xác minh bổ sung trên sự kiện:** Khi có vi phạm, `verify_vehicle_class_on_crops()` (`source/event_classifier.py:L30`, gọi tại `app.py:L4002`) chạy lại YOLO-A trên crop xe để loại trừ đối tượng phi cơ giới.

### 2.2. YOLO-B – Traffic Light Detection
- **Cấu hình runtime mặc định:** `imgsz_b = 640`, `conf_b = 0.25` (`TRAFFIC_LIGHT_CONFIDENCE_THRESHOLD = 0.25`, `source/model_config.py:L22`). Khi đã có `signal_roi` được xác nhận, `detect_signals_on_confirmed_roi()` (`app.py:L1193-L1310`) cắt vùng `signal_roi` (có padding 20%), phóng to tối thiểu cạnh nhỏ `256px` (tối đa `4x`), suy luận ở `roi_imgsz = min(imgsz_b, 480)` và ánh xạ bbox ngược về tọa độ ảnh gốc.
- **Tối ưu đèn ngang (C3 — Task 34B):** Nếu `signal_roi` đã xác nhận có dạng nằm ngang (`roi_w > 1.25 * roi_h`), chạy thêm nhánh xoay 90° theo chiều kim đồng hồ (`cv2.ROTATE_90_CLOCKWISE`, `app.py:L1275-L1310`) và đảo tọa độ ngược lại; đèn dọc không bị xoay.
- **Class mapping:** `0:green -> green_light -> "green"`, `1:red -> red_light -> "red"`, `2:yellow -> yellow_light -> "yellow"` (`source/model_config.py:L21-L31`).
- **Lọc nhiễu & phân biệt mũi tên rẽ phải:**
  - `is_luminous_traffic_light()` (`source/signal_aspects.py:L244`) loại các vật thể không phát sáng (biển báo phản quang, bảng hiệu).
  - `suppress_overlapping_signal_detections()` (`source/signal_aspects.py:L327`) khử các bbox đèn chồng lấn.
  - `analyze_signal_head_aspects()` (`source/signal_aspects.py:L154`) & `classify_green_arrow_direction()` (`L26`) tách trường hợp cụm đèn gồm **đèn tròn ĐỎ + mũi tên XANH rẽ phải** để tránh nhận nhầm cả cụm thành Đèn Xanh đi thẳng.
- **Temporal smoothing & trạng thái `UNKNOWN`:** `SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=4)` (`source/violation_engine.py:L500-L573`, khởi tạo tại `app.py:L5294`). Khi mất detection quá `max_hold_frames` hoặc đang đổi màu chưa đủ `minimum_votes`, smoother trả về `"unknown"` (**fail-closed**: tuyệt đối không suy diễn `"unknown"` thành `"red"`).
- **Liên kết đèn với làn đường:** Thực hiện thông qua `compute_signal_lane_association()` (`source/media_analysis.py:L488`) và `CorridorEnforcementBinding` (`source/spatial_intelligence.py:L69`).

### 2.3. YOLO-C – License Plate Detection & Tesseract OCR
- **Thời điểm kích hoạt (ĐÃ XÁC MINH CHÍNH XÁC):**
  - **Trong video & live camera:** YOLO-C và OCR **KHÔNG chạy trên mọi frame hay theo chu kỳ**. Chúng **CHỈ được gọi bên trong nhánh `if should_violate:`** tại `app.py:L3979-L4000` (gọi `resolve_violation_plate_from_crops()`).
  - **Trong ảnh tĩnh (`process_image`):** Bị khóa bởi cổng `ocr_gating_status` (`app.py:L4823`) — chỉ chạy OCR trên ảnh cận cảnh biển số (`CLOSEUP_PLATE_LOOKUP`), tắt trên ảnh toàn cảnh giao thông chưa có crossing.
  - **API kiểm thử riêng:** `POST /api/plate-ocr-test` (`app.py:L6553`) cho phép Admin kiểm thử trực tiếp YOLO-C (`conf=0.22`) + OCR trên 1 ảnh.
- **Cơ chế chọn crop & liên kết biển số với phương tiện:**
  - Trong suốt hành trình track, hệ thống lưu bộ đệm crop phương tiện `track_crop_buffer` theo `track_id` / `journey_id`.
  - Khi vi phạm được xác nhận, `resolve_violation_plate_from_crops()` (`app.py:L2720-L2900`) chạy `detect_plate_crop_with_bbox(..., conf=0.18, imgsz=640)` (`app.py:L1700-L1708`) trên tối đa `max_ocr_plate_crops = 8` crop xe rõ nhất của chính phương tiện đó, xếp hạng ứng viên theo độ nét/kích thước/confidence, hỗ trợ ghép trung vị đa frame (temporal median) để khử nhiễu chuyển động.
- **Tiền xử lý OCR, Engine & Chuẩn hóa:**
  - Engine: **Tesseract OCR** (`pytesseract.image_to_data(..., output_type=Output.DICT)`, hỗ trợ tách biển 2 dòng `top_strip`/`bot_strip` tại `app.py:L2435-L2436`).
  - Chuẩn hóa & kiểm chứng cú pháp: `validate_vietnamese_plate()` / `normalize_ocr_text_safe()` (`source/plate_validator.py:L487`, `L1343`). Nếu OCR thất bại hoặc sai cú pháp biển số Việt Nam, hệ thống trả `plate = "UNKNOWN"` (vẫn giữ lại `raw_ocr` và `ocr_confidence` để Admin kiểm tra thủ công, **không tự bịa ký tự**).

### 2.4. YOLO-D – Stop Line Segmentation
- **Vai trò thực tế:** YOLO-D **KHÔNG trực tiếp quyết định vi phạm** và là model tùy chọn (`required=False` trong `source/model_config.py:L183`).
- **Luồng sử dụng:**
  1. Trong `estimate_upload_context()` (`source/media_analysis.py:L2352`), YOLO-D chạy trên các frame lấy mẫu → trả segmentation mask lớp `stop_line`.
  2. `extract_stop_line_candidates()` (`source/stop_line_geometry.py:L152`) chuyển mask sang polygon, tính `solidity`, góc nghiêng `orientation_deg`, và fit đoạn thẳng 2 đầu mút `(x1, y1, x2, y2)`.
  3. `StopLineStabilizer` (`source/stop_line_geometry.py:L199`) tổng hợp theo thời gian qua nhiều frame (`temporal_consistency`).
  4. **Xử lý khi YOLO-D không phát hiện hoặc bị lọc loại** (như trên video `398` và `410` có `yolo_d_status = rejected_low_confidence`): Hệ thống tự fallback sang `estimate_stop_line_candidates()` bằng **OpenCV Canny/Hough trên nền trung vị** (`source/stop_line_background.py:L21`) kết hợp kiểm tra loại trừ vạch người đi bộ (`crosswalk_likelihood`). Nếu cả 2 đều không đạt chuẩn, `stop_line = None`, `decision_state = NEEDS_CONFIRMATION` và `ViolationEngine` không kích hoạt (**fail-closed**).
