# TASK 13A — ARCHITECTURE BEFORE & AFTER (END-TO-END PIPELINE AUDIT)

## 1. Sơ đồ luồng thực tế toàn hệ thống (sau Task 13A)

```mermaid
flowchart TD
    A["Input Frame (Upload Video / Live Camera)"] --> B["YOLO-A: Vehicle Detector (Full Frame)"]
    B --> C["Layer 1: DetectionFilter (Spatial Support + Perspective + Aspect Noise + NMS)"]
    C --> D["PreTrackByteTracker (ByteTrack)"]
    D --> E["Layer 2: VehicleZoneFilter (Corridor Membership + Multi-Frame Direction + Edge Grace)"]
    E --> F["VehicleTrackLedger (Stable vehicle_journey_id + TrackCropBuffer)"]
    F --> G["UnifiedSpatialModel & CorridorEnforcementBinding (source/spatial_intelligence.py)"]

    A --> H["YOLO-B: Signal Detector (Confirmed Signal Crop OR Full Frame)"]
    H --> I["Signal Temporal Clustering & Corridor Association (Task 12B + 13A)"]
    I --> G

    A --> J["YOLO-D Mask + OpenCV Hough Fallback + Multi-Feature Crosswalk Rejection"]
    J --> G

    G --> K{"GeometryDecision Gate + Corridor Enforcement Ready?"}
    K -- "No (NEEDS_CONFIRMATION / Ambiguous / Unlinked)" --> L["Public Analysis / Display Only (0 Violations, 0 OCR)"]
    K -- "Yes (AUTO_CONFIRMED / ADMIN_CONFIRMED + Bound Corridor + Aligned Direction)" --> M["Layer 3: ViolationEngine (Stop-Line Crossing + Red Signal Consistency)"]
    M -- "No Violation" --> L
    M -- "Confirmed Violation Event" --> N["YOLO-C Plate Detection (On-Demand Best Vehicle Crop)"]
    N --> O["Tesseract OCR + Context-Aware VN Plate Validator (Task 07C)"]
    O --> P["ViolationRecordService -> Evidence Bundle + SQLite DB (Task 11A)"]
```

---

## 2. Bảng trách nhiệm và phạm vi thực thi của từng Module

| Module / Giai đoạn | Phạm vi chạy | Vùng ROI / Dữ liệu sử dụng | Trách nhiệm chính | Thay đổi ở Task 13A |
|---|---|---|---|---|
| **YOLO-A** (`models/yoloA/best.pt`) | Toàn khung hình (`imgsz=640`) | Không cắt crop đầu vào | Phát hiện sơ bộ phương tiện (`car`, `motorcycle`, `truck`, `bus`) | Giữ nguyên checkpoint, không huấn luyện lại |
| **Layer 1: `DetectionFilter`** (`source/vehicle_zones.py`) | Trước ByteTrack | `Confirmed Enforcement Region` khi đã xác nhận; tắt lọc ROI/phối cảnh cứng khi chưa xác nhận | Loại hộp lỗi (`degenerate`, `oversized`, `extreme_aspect_noise`), khử trùng lặp NMS; lọc ngoài hành lang & phối cảnh chỉ khi đã xác nhận | Bổ sung lọc `extreme_aspect_noise`; nới ngưỡng xe nhỏ ở xa **bên trong** corridor xác nhận (`rel_h >= 0.030`) |
| **`PreTrackByteTracker`** (`source/vehicle_zones.py`) | Sau Layer 1 | Các detection đã qua `DetectionFilter` | Duy trì `track_id` liên tục qua các frame, chịu che khuất ngắn (`track_buffer=30`) | Giữ nguyên |
| **Layer 2: `VehicleZoneFilter`** (`source/vehicle_zones.py`) | Sau ByteTrack | `corridor_rois` + `allowed_direction` / `tracking_direction` | Phân loại `allowed_direction`, `opposite_direction`, `cross_traffic`, `outside_lane`, `direction_pending`, giữ grace biên (`edge_grace_frames=3`) | Giữ nguyên hợp đồng `evaluate_bbox_in_roi` đồng nhất với Layer 1 |
| **`VehicleTrackLedger`** (`source/track_ledger.py`) | Sau Layer 2 | Tracks hợp lệ | Hợp nhất ID-switch thành `vehicle_journey_id` ổn định + lưu crop tốt nhất (`TrackCropBuffer`) | Giữ nguyên |
| **`UnifiedSpatialModel` & `assess_vehicle_spatial_context`** (`source/spatial_intelligence.py`) | Khởi tạo từ `MediaAnalysisContext` / `camera_zones` & đánh giá từng đối tượng | 4 lớp tách biệt: `Road ROI`, `Enforcement Corridors`, `Detection Support Region`, `Confirmed Enforcement Region` | Chuẩn hóa 4 lớp không gian có version/provenance; xây dựng `CorridorEnforcementBinding` (corridor ↔ direction ↔ signal ↔ stop-line); phân loại chọn lọc 10 nhóm phương tiện | **MỚI ở Task 13A** |
| **YOLO-B** (`models/yoloB/best.pt`) | Crop mở rộng quanh `signal_roi` **chỉ khi `signal_roi_confirmed=True`**; ngược lại toàn frame | `signal_roi` đã xác nhận | Nhận diện trạng thái đèn đỏ/vàng/xanh; loại cụm nhiễu, liên kết đúng corridor | Không gán đèn corridor A cho corridor B (`CorridorEnforcementBinding`) |
| **YOLO-D / Hough Stop-Line** (`source/stop_line_geometry.py`, `source/media_analysis.py`) | Toàn frame ở bước `estimate_upload_context` (24 frame mẫu) | `road_y_min`, `corridor_polygon`, crosswalk clusters | Lọc mask YOLO-D lỗi, fallback Hough, loại crosswalk đa đặc trưng | Ràng buộc không gian theo từng corridor trong `CorridorEnforcementBinding` |
| **`GeometryDecision` Gate** (`source/media_analysis.py`, `app.py`) | Trước vòng xử lý video | 5 component statuses + `spatial_model.has_enforcement_ready_corridor` | Khóa fail-closed `StopLineConfig.enabled`, `signal_roi_confirmed`, `persist_events` | Bổ sung yêu cầu `has_enforcement_ready_corridor` |
| **Layer 3: `ViolationEngine`** (`source/violation_engine.py`) | Sau Layer 2 & Ledger | Chỉ nhận track trong corridor xác nhận, đúng hướng, khi `StopLineConfig.enabled=True` | Xác nhận vượt vạch dừng khi đèn đỏ nhất quán | Giữ nguyên logic Task 03/04 |
| **YOLO-C + OCR + Validator** (`app.py`, `source/plate_validator.py`) | **Chỉ chạy on-demand trên crop xe vi phạm** sau khi `ViolationEngine` xác nhận | Best vehicle crop từ `TrackCropBuffer` | Đọc và kiểm định biển số Việt Nam; tuyệt đối không chạy hàng loạt trên xe ngoài hành lang | Giữ nguyên (được kiểm chứng `0` lời gọi trên xe ngoài hành lang/ngược chiều) |
| **Evidence / DB** (`source/violation_record_service.py`) | Chỉ khi `persist_events=True` và `is_violation_ready=True` | Hồ sơ vi phạm & bằng chứng | Lưu chống trùng lặp theo `vehicle_journey_id` | Giữ nguyên |

---

## 3. So sánh kiến trúc Trước và Sau Task 13A

| Khía cạnh | Trước Task 13A | Sau Task 13A |
|---|---|---|
| **Mô hình không gian** | `road_roi` trỏ trùng `vehicle_detection_roi`; chưa có đối tượng tách biệt 4 lớp có phiên bản & nguồn gốc | `UnifiedSpatialModel` tách rõ 4 lớp `SpatialRegion`: `road_roi`, `enforcement_corridors`, `detection_support_region`, `confirmed_enforcement_region` |
| **Quan hệ đối tượng (Corridor ↔ Signal ↔ Stop-line)** | Thông tin phân tán ở `signal_clusters`, `target_corridors`, `geometry_candidates` | `CorridorEnforcementBinding` liên kết tường minh từng corridor với hướng, cụm đèn và vạch dừng riêng; chặn dùng chéo giữa corridor A và B |
| **Lọc xe theo phối cảnh & hình dạng** | Chưa chặn box tỷ lệ cực đoan (`aspect > 7.5`); xe nhỏ ở xa trong corridor (`rel_h < 0.055`) dễ bị loại | Chặn `extreme_aspect_noise`; bảo toàn xe máy nhỏ hợp lệ ở xa trong corridor (`distant_valid`, `rel_h >= 0.030`); phân loại rõ 10 nhóm đối tượng |
| **Cổng `ViolationEngine`** | Dựa trên `gate.is_violation_ready` tổng quát | Kết hợp `gate.is_violation_ready` **AND** `spatial_model.has_enforcement_ready_corridor` (chặn association mơ hồ/chưa liên kết) |
| **Overlay chẩn đoán** | Chỉ vẽ geometry cơ bản (corridor, signal, stop-line) | `draw_spatial_intelligence_overlay` hiển thị đủ 12 lớp (4 vùng không gian, bbox theo phân loại, contact point, Track ID, direction, corridor, signal, stop-line, lý do giữ/loại) |
