# 04 – VEHICLE TRACKING FORENSIC AUDIT

## 1. Kiến trúc pipeline Tracking thực tế

Chuỗi xử lý từ ảnh đầu vào đến Track ID ổn định trong `app.py` và `source/`:

```text
Frame BGR
  → YOLO-A predict (imgsz=640, conf=0.35)
  → normalize_result_boxes() [source/detection_types.py:L49]
  → DetectionFilter (lọc theo Road ROI / kích thước tối thiểu) [source/vehicle_zones.py:L270]
  → PreTrackByteTracker (Ultralytics BYTETracker bên trong) [source/vehicle_zones.py:L458]
  → VehicleTrackLedger (gán vehicle_journey_id, nối lại ID khi bị nhảy) [source/track_ledger.py:L52]
  → VehicleZoneFilter & UnifiedSpatialModel (đánh giá làn, hướng, quyền giám sát)
  → CrossingGate & ViolationEngine
```

---

## 2. Xác minh từng thành phần Tracking

### 2.1. Khởi tạo và cô lập ByteTrack
- **Vị trí khởi tạo:**
  - Luồng video upload: `vehicle_tracker = PreTrackByteTracker(frame_rate=fps)` tại `app.py:L5265` (mỗi job video tạo 1 instance mới hoàn toàn).
  - Luồng live camera: khởi tạo riêng trong từng `CameraRuntimeBundle` tại `source/camera_config_service.py:L625` (mỗi `camera_id` có tracker riêng, không chia sẻ trạng thái giữa các camera hay giữa upload và live).
  - Hàm reset bổ sung: `reset_tracking_state(model)` tại `app.py:L890`.
- **Cơ chế hoạt động của `PreTrackByteTracker` (`source/vehicle_zones.py:L458`):**
  - Nhận đầu vào là các detection **đã được lọc bởi `DetectionFilter`** (đóng gói qua `_FilteredByteTrackInput` tại `source/vehicle_zones.py:L441`) để xe ngoài vùng giám sát không làm nhiễu bộ ghép Kalman/Hungarian của ByteTrack.
  - Trả về `list[Detection]` có gán `track_id: int` dương.

### 2.2. Quản lý Track ID, Lost Track & Duplicate Track
- **Duy trì track & lịch sử hành trình (`VehicleTrackLedger`, `source/track_ledger.py:L52`):**
  - Mỗi track được liên kết vào một thực thể hành trình `_Entity` (`source/track_ledger.py:L35`) có mã `vehicle_journey_id`.
  - Khi ByteTrack xảy ra **ID switch** ngắn hạn (do che khuất thoáng qua), `VehicleTrackLedger` đối chiếu vị trí/vận tốc/IoU/lớp xe để kế thừa `vehicle_journey_id` cũ thay vì tạo xe mới.
  - Khi phát hiện re-association:
    - `ViolationEngine.evaluate()` (`source/violation_engine.py:L269-L275`) tự động tra `self.journey_to_track[journey_id]` để chuyển tiếp lịch sử `armed / distance / recorded` sang `track_id` mới (`reassociated_from_track_id`).
    - `CrossingGate.inherit_track(old_track_id, new_track_id)` (`source/crossing_gate.py:L229-L249`) sao chép lịch sử `pre_count`, `obs`, `emitted` sang ID mới.
- **Xử lý Lost Track & Stale Track:**
  - `ViolationEngine.prune_stale(frame_index, max_missing_frames=30)` (`source/violation_engine.py:L233-L243`) giải phóng trạng thái crossing khi track mất tích quá 30 frame.
  - Nếu khoảng cách thời gian giữa 2 lần thấy cùng track có `gap <= 0` hoặc `gap > 1.0` giây (`source/violation_engine.py:L276-L279`), `previous` bị đặt về `None` — **tuyệt đối không suy diễn vượt vạch qua khoảng đứt gãy thời gian dài**.
  - Trong `CrossingGate.observe()` (`source/crossing_gate.py:L278-L280`), nếu `(frame_index - state.last_frame) > self.max_gap_frames` (mặc định `20` frame), lịch sử cục bộ của track được reset mới.
- **Chống Duplicate Track / Duplicate Event:**
  - `ViolationEngine.recorded_journeys: set[int]` (`source/violation_engine.py:L184`, `L388-L391`, `L471-L472`) đảm bảo dù ByteTrack đổi `track_id` sau khi xe đã vượt vạch, cùng một `vehicle_journey_id` **không bao giờ** tạo sự kiện vi phạm thứ 2.
  - `CrossingGate.observe()` (`source/crossing_gate.py:L262-L270`) kiểm tra `state.emitted` để mỗi track chỉ phát ra tối đa 1 `CrossingCandidate`.

### 2.3. Liên kết Track với Biển số
- Trong `process_video()` / live loop, mỗi track hợp lệ tích lũy các crop chất lượng cao vào `track_crop_buffer` (gắn khóa `track_id` và `journey_id`).
- Khi vi phạm được xác nhận (`app.py:L3979-L4000`), `resolve_violation_plate_from_crops()` chỉ chạy YOLO-C trên **các crop phương tiện của đúng `track_id`/`journey_id` đó** — không lấy nhầm biển số từ xe kế cận ở cùng khung hình.
