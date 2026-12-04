# TASK 13B — RUNTIME DATAFLOW & 5-TIER ELIGIBILITY AUDIT

## 1. So sánh Thực thi Runtime: Trước Task 13B vs Sau Task 13B

### Trước Task 13B (Kết quả Audit trung thực từ source code)
- `build_spatial_model_from_upload_context()` và `build_spatial_model_from_camera_zone()` mới chỉ được gọi trong `process_video()` để kiểm tra cờ tổng `has_enforcement_ready_corridor` và xuất JSON.
- `process_traffic_frame()` **chưa nhận** `spatial_model` và **chưa gọi** `assess_vehicle_spatial_context()`.
- Hệ quả thực tế trong runtime trước Task 13B:
  - Trên `Download.mp4`: track `cross_traffic` chỉ được tô màu trong script đánh giá, còn trong `process_traffic_frame()` vẫn đi vào cùng `TrackLedger` chung (chỉ dừng nhờ `StopLineConfig.enabled=False`).
  - Trên `giao_thong_nga_tu.mp4`: 16 đối tượng `off_road_or_sidewalk` (xe máy đỗ vỉa hè/bên kia đường) chỉ bị tô màu xám trong overlay đánh giá, nhưng trong runtime thực vẫn vào `TrackLedger` và `TrackCropBuffer`.
  - Trên video có nhiều corridor đã xác nhận: `ViolationEngine` chưa kiểm tra `CorridorEnforcementBinding` theo từng `corridor_id` nên chưa khóa cứng việc đối chiếu `binding.signal_roi == active_signal_roi` và `binding.stop_line_endpoints` cho từng track.

### Sau Task 13B (Thực thi thực chất trong `app.process_traffic_frame`)
`process_video()` (cả `upload` và `camera`) và `_live_camera_processor()` (Live Camera Task 10A) đều truyền `spatial_model` thực vào `process_traffic_frame(..., spatial_model=...)`, và từng bounding box thực sự đi qua chuỗi 5 tầng quyết định độc lập:

```mermaid
flowchart TD
    A["Tier A: YOLO-A Raw Detection (full frame)"] --> B["Layer 1: DetectionFilter (degenerate/oversized/aspect_noise/NMS + confirmed ROI)"]
    B --> C["PreTrackByteTracker (ByteTrack -> track_id)"]
    C --> D["Layer 2: VehicleZoneFilter + assess_vehicle_spatial_context() IN RUNTIME"]
    D --> E{"Tier B: spatially_eligible?"}
    E -- "No (noise_box / off_road_or_sidewalk / unstable)" --> X1["Excluded from TrackLedger, CropBuffer & ViolationEngine (forget_track)"]
    E -- "Yes" --> F{"Tier C: tracking_eligible?"}
    F -- "No (opposing_lane / cross_traffic)" --> X2["Excluded from Corridor TrackLedger, CropBuffer & ViolationEngine (forget_track)"]
    F -- "Yes (corridor_aligned / edge_valid / distant_valid / pending / occluded_grace)" --> G["TrackLedger + TrackCropBuffer (Corridor-isolated)"]
    G --> H{"Tier D: enforcement_eligible? (confirmed region + primary corridor + same_direction + seen>=2)"}
    H -- "No (corridor_pending / occluded_grace / unconfirmed)" --> X3["Display/Track Only — ViolationEngine NOT CALLED (0 OCR)"]
    H -- "Yes" --> I{"Tier E: violation_eligible? (binding.enforcement_ready + signal_roi & stop_line match THIS corridor)"}
    I -- "No (wrong signal/stopline or ambiguous binding)" --> X4["Blocked before ViolationEngine (0 OCR)"]
    I -- "Yes" --> J["Layer 3: ViolationEngine.evaluate() -> Crossing + Red Signal Consistency"]
    J -- "Confirmed Violation" --> K["On-Demand YOLO-C + Tesseract OCR + Validator -> Evidence/DB"]
```

---

## 2. Bảng quy tắc phân tầng cho toàn bộ 10 nhóm phân loại Spatial

| Nhóm `object_category` | Tier B (`spatially_eligible`) | Tier C (`tracking_eligible` -> `TrackLedger`) | Tier D (`enforcement_eligible`) | Tier E (`violation_eligible` -> `ViolationEngine`) | Cho phép `YOLO-C / OCR` |
|---|---|---|---|---|---|
| `corridor_aligned` | **True** | **True** | **True** (chỉ khi confirmed + primary + `seen>=2`) | **True** (khi signal & stop-line bound khớp corridor) | Chỉ khi vượt đèn đỏ |
| `corridor_edge_valid` | **True** | **True** | **True** (chỉ khi confirmed + primary + `seen>=2`) | **True** (khi signal & stop-line bound khớp corridor) | Chỉ khi vượt đèn đỏ |
| `distant_valid` | **True** | **True** | **True** (chỉ khi confirmed + primary + `seen>=2`) | **True** (khi signal & stop-line bound khớp corridor) | Chỉ khi vượt đèn đỏ |
| `corridor_pending` | **True** | **True** | **False** | **False** | **False** (0 lần) |
| `occluded_grace` | **True** | **True** | **False** | **False** | **False** (0 lần) |
| `opposing_lane` | **True** | **False** (loại khỏi `TrackLedger`) | **False** | **False** | **False** (0 lần) |
| `cross_traffic` | **True** | **False** (loại khỏi `TrackLedger`) | **False** | **False** | **False** (0 lần) |
| `off_road_or_sidewalk` | **False** | **False** (loại khỏi `TrackLedger` & `CropBuffer`) | **False** | **False** | **False** (0 lần) |
| `noise_box` | **False** | **False** | **False** | **False** | **False** (0 lần) |
| `unstable_detection` | **False** | **False** | **False** | **False** | **False** (0 lần) |
