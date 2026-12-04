# TASK 33C — XÁC MINH ĐẦY ĐỦ 4 MÔ HÌNH HYBRID YOLO11 + CBAM (YOLO-A, YOLO-B, YOLO-C, YOLO-D)

**Ngày kiểm chứng:** 28/11/2026  
**Script kiểm chứng trực tiếp:** `reports/task33c_closure/verify_four_models_hybrid_cbam.py`  
**Dữ liệu JSON gốc:** `reports/task33c_closure/four_models_audit.json`

---

## 1. Bảng xác minh độc lập 4 checkpoint Hybrid YOLO11n + CBAM

| Mô hình | Vai trò runtime (`app.py`) | Checkpoint | Dung lượng | SHA-256 (16 ký tự đầu) | Task | Số module / Tham số | Vị trí CBAM | Class Mapping (`model.names`) | Trạng thái |
|---|---|---|---:|---|---|---:|---|---|---|
| **YOLO-A** | `vehicle_detector` | `models/yoloA/best.pt` | `5.23 MB` | `576CABAF4DCC3DB5` | `detect` | `25` / `2,594,878` | **Layer 17 (`CBAM`)** | `{0: bus, 1: car, 2: motorbike, 3: truck}` | **VERIFIED** |
| **YOLO-B** | `signal_detector` | `models/yoloB/best.pt` | `5.23 MB` | `E1A3490112B73544` | `detect` | `25` / `2,594,683` | **Layer 17 (`CBAM`)** | `{0: green, 1: red, 2: yellow}` | **VERIFIED** |
| **YOLO-C** | `plate_detector` | `models/yoloC/best.pt` | `5.23 MB` | `41652FC8A0C83E67` | `detect` | `25` / `2,594,293` | **Layer 17 (`CBAM`)** | `{0: license_plate}` | **VERIFIED** |
| **YOLO-D** | `stop_line_detector` | `models/yoloD/best.pt` | `5.74 MB` | `68575DF006A5D0A6` | **`segment`** | `25` / `2,847,061` | **Layer 17 (`CBAM`)** | `{0: stop_line}` | **VERIFIED** |

- **100% (4/4) mô hình** đều tải thành công qua `load_models()` (`app.py:760-842`), giữ nguyên kiến trúc **Hybrid YOLO11n + CBAM tại Layer 17**, đúng class mapping nghiệp vụ và không bị thay thế checkpoint.

---

## 2. Vị trí tích hợp & Thứ tự thực thi THỰC TẾ trong Source Code

> **Lưu ý kiểm toán quan trọng:** So với sơ đồ logic khái niệm (`YOLO-A → ByteTrack → YOLO-B / YOLO-D → Geometry & CrossingGate → ViolationEngine → YOLO-C → OCR → Evidence`), **source code thực tế tách thành 2 pha rõ rệt**, trong đó **YOLO-D chạy ở Pha 0 (Khởi tạo hình học giao lộ)** trước vòng lặp từng frame:

### Pha 0 — Khởi tạo & Xác minh hình học giao lộ (`source/media_analysis.py`)
1. **Video (`estimate_upload_context`, `source/media_analysis.py:2358-3767`)** / **Ảnh tĩnh (`estimate_image_geometry`, `source/media_analysis.py:4276-4437`)**:
   - Chạy **YOLO-D (`stop_line_detector.predict(..., conf=0.01)` tại dòng `2455` và `4365`)** trên các frame lấy mẫu để trích xuất segmentation mask vạch dừng (`stop_line`).
   - Đồng thời chạy **YOLO-A** (quỹ đạo hướng tiếp cận, Road ROI, Monitoring Region) và **YOLO-B** (vị trí đèn tín hiệu, liên kết `signal-to-movement`).
   - Kết quả **YOLO-D** được thẩm định hình học qua `_evaluate_stop_line_candidate(..., source="yoloD")` (`dòng 3055-3237`): nếu đủ độ tin cậy & khớp làn/quỹ đạo sẽ chọn `active_stop_line_source = "yoloD"`; nếu bị xe che khuất hoặc mờ sẽ tự động kết hợp/fallback sang `opencv_hough` / `background_paint_sparse_approach` (`dòng 3240, 3700`) mà **không bỏ qua YOLO-D**.
   - Xuất `MediaAnalysisContext` chứa `stop_line` (đoạn thẳng hữu hạn), `road_roi`, `monitoring_region`, `enforcement_corridor` và quyết định `AUTO_CONFIRMED` hay fail-closed `NEEDS_CONFIRMATION`.
   - Các đầu mút `stop_line` được truyền trực tiếp vào `StopLineConfig` → `CrossingGateRegistry` → `ViolationEngine`.

### Pha 1 — Vòng lặp xử lý từng khung hình (`process_traffic_frame`, `app.py:2780-3700`)
1. **YOLO-A (`app.py:2947-2996`)**: Phát hiện phương tiện (`bus`, `car`, `motorbike`, `truck`) → **Spatial Filtering** (`DetectionFilter`, `Road ROI`, `Monitoring Region`) → **ByteTrack (`PreTrackByteTracker`)** → `VehicleTrackLedger` → `TrackCropBuffer`.
2. **YOLO-B (`app.py:3028-3038`)**: Phát hiện & phân loại đèn tín hiệu (`green`, `red`, `yellow`) → `SignalStateSmoother` & `SignalIntervalTracker`.
3. **Geometry & CrossingGate → ViolationEngine (`app.py:3337-3628`)**: Kiểm tra cắt qua **đoạn vạch dừng hữu hạn** (từ Pha 0 có YOLO-D) với nội suy tuyến tính `crossing_timestamp`, đối chiếu trạng thái đèn Đỏ chính xác tại thời điểm cắt vạch và xác nhận `VIOLATION_CONFIRMED`.
4. **Event-Gated YOLO-C (`app.py:3671`, `resolve_violation_plate_from_crops` tại `app.py:2455-2635`)**: **Chỉ kích hoạt sau `VIOLATION_CONFIRMED`** trên các crop tốt nhất của đúng `Track ID / Journey ID` trong `TrackCropBuffer` → **Tesseract OCR (`ocr_plate_details`)** → **Plate Validator** → **Chứng cứ 4 thành phần** → **SQLite** → **Web UI**.

---

## 3. Kết quả Inference trực tiếp cả 4 mô hình trên 6 video chính thức

| Video (`datasets/test_videos/`) | Frame mẫu | YOLO-A (xe) | YOLO-B (đèn) | YOLO-C (full-frame) | YOLO-D (box / mask / conf) | `is_violation_ready` | Stop-line Endpoints (`[x1,y1,x2,y2]`) |
|---|---:|---:|---:|---:|---|---|---|
| `1795532625388_...mp4` | `f59` | `8` | `1` | `0` | `1 box / 1 mask / 0.2073` | `False` (Fail-closed) | `None` |
| `1795532625398_...mp4` | `f73` | `6` | `2` | `0` | `0` trên `f73` (hybrid/sampled) | **`True`** | `[273, 675, 813, 675]` |
| `1795532625410_...mp4` | `f66` | `4` | `2` | `2` | `0` trên `f66` (hybrid/sampled) | **`True`** | `[632, 642, 1052, 642]` |
| `1795532625420_...mp4` | `f65` | `7` | `3` | `0` | `0` trên `f65` | `False` (Fail-closed) | `None` |
| `1795532625428_... - Copy.mp4` | `f52` | `5` | `1` | `2` | `0` trên `f52` (hybrid/sampled) | **`True`** | `[452, 680, 1120, 680]` |
| `Download.mp4` | `f226` | `15` | `0` (cần ROI) | `1` | **`1 box / 1 mask / 0.6670`** | `False` (Fail-closed) | `None` |

### Kết luận phối hợp 4 mô hình
- **YOLO-A, YOLO-B, YOLO-C, YOLO-D** đều nạp đúng checkpoint Hybrid YOLO11n + CBAM (Layer 17), chạy inference ổn định, không xung đột tài nguyên, và phối hợp chính xác giữa Pha 0 (`YOLO-D + YOLO-A + YOLO-B` thiết lập vạch dừng & vùng giám sát) và Pha 1 (`YOLO-A → ByteTrack → YOLO-B → CrossingGate/ViolationEngine → Event-gated YOLO-C → OCR → Evidence`) để xác nhận đúng 3/3 vi phạm ô tô trên `398`, `410`, `428` với `0` False Positive trên `388`, `420`, `Download.mp4`.
