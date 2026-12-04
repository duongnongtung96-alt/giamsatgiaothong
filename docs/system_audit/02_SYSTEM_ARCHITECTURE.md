# 02 – SYSTEM ARCHITECTURE AUDIT

## 1. Kiến trúc tổng thể thực tế (dựa 100% trên dependency & execution flow trong code)

Hệ thống theo kiến trúc **Monolithic Layered Web + AI Inference** chạy trên 1 tiến trình Python/Flask (có `INFERENCE_LOCK` và `LIVE_CAMERA_LOCK` kiểu `RLock` tại `app.py:L159-L160` để tránh xung đột suy luận đồng thời):

```mermaid
flowchart TD
    UI["Frontend SPA (templates/index.html + Vanilla JS)"]
    API["Flask Web & REST API Layer (app.py: 30 routes + 4 CLI)"]
    Auth["Session Auth & RBAC (admin_accounts + Werkzeug hash)"]

    subgraph GeometryLayer["Geometry & Spatial Layer"]
        AutoGeom["AutoGeometry - Upload Only (source/media_analysis.py)"]
        CamCfg["CameraConfigService - Live Camera Only (source/camera_config_service.py)"]
        Spatial["UnifiedSpatialModel (source/spatial_intelligence.py)"]
    end

    subgraph AIPipeline["4-Model AI + Tracking + Violation Pipeline (app.py + source/)"]
        YoloA["YOLO-A: Vehicle Detection (models/yoloA/best.pt)"]
        FilterTrack["DetectionFilter + PreTrackByteTracker + VehicleTrackLedger"]
        YoloB["YOLO-B: Traffic Light Detection (models/yoloB/best.pt)"]
        SignalProc["signal_aspects + SignalStateSmoother"]
        YoloD["YOLO-D: Stop-line Segmentation (models/yoloD/best.pt) + OpenCV Hough Fallback"]
        GateEngine["CrossingGateRegistry + ViolationEngine"]
        YoloC["YOLO-C: Plate Detection (models/yoloC/best.pt) - Triggered ONLY on Confirmed Violation"]
        OCR["Tesseract OCR + plate_validator.py"]
    end

    subgraph StorageLayer["Storage & Evidence Layer"]
        RecSvc["ViolationRecordService (atomic evidence + dedup)"]
        SQLite[("SQLite DB: data/traffic_evidence.db")]
        FS["Filesystem: uploads/ & results/web_outputs/evidence/"]
        PDF["Pillow A4 PDF Generator (_render_violation_report_pdf)"]
    end

    UI <-->|HTTP / Fetch JSON / MJPEG| API
    API --> Auth
    API -->|Upload video/image| AutoGeom
    API -->|Live webcam/RTSP| CamCfg
    AutoGeom --> YoloD
    AutoGeom --> Spatial
    CamCfg --> Spatial
    Spatial --> FilterTrack
    YoloA --> FilterTrack
    YoloB --> SignalProc
    FilterTrack --> GateEngine
    SignalProc --> GateEngine
    Spatial --> GateEngine
    GateEngine -->|should_violate == True| YoloC
    YoloC --> OCR
    OCR -->|Live camera ONLY: persist_events=True| RecSvc
    OCR -->|Manual upload: persist_events=False| API
    RecSvc --> SQLite
    RecSvc --> FS
    API --> PDF
```

---

## 2. Phân tách 3 luồng thực thi thực tế trong `app.py`

### Luồng 1 — Tra cứu vi phạm (Public & Admin)
- `GET /api/violations/search?plate=...&vehicle_type=...` (`app.py:L6800`) → `get_violations_for_plate()` (`app.py:L632`) → truy vấn bảng `violations` (lọc qua `_public_visibility_sql()` cho phép hồ sơ `pending` và `verified`, loại trừ `rejected/deleted/cancelled`, khớp biển số chuẩn hóa & loại phương tiện) → `ViolationRecordService.row_to_dict(public=not is_admin)`.
- **Bảo mật RBAC:** Customer nhận dict đã ẩn `metadata={}`, `source_path=None`, `evidence_path=None`, `track_id=None`; Admin nhận đủ metadata và mở được modal chi tiết (`GET /api/admin/violations/<id>`).

### Luồng 2 — Upload ảnh / video phân tích AI (Manual Upload — KHÔNG ghi DB chính thức)
- `POST /api/upload` (`app.py:L6469`) → tạo `job_id` lưu vào `JOB_STATUS` (in-memory) → chạy nền `process_uploaded_file()` (`app.py:L6184`).
- Với video:
  1. Gọi `estimate_upload_context()` (`source/media_analysis.py:L2352`) để tự ước lượng độc lập hình học (`AUTO_CONFIRMED` hoặc `NEEDS_CONFIRMATION`).
  2. Gọi `process_video(..., persist_events=False, source_mode="upload")` (`app.py:L6313`).
  3. Sinh video đầu ra MP4 (`results/web_outputs/*.mp4`) và danh sách `violation_events` tạm trả về qua `GET /api/jobs/<job_id>`. **Tuyệt đối không chèn bản ghi vào `data/traffic_evidence.db`** (kể cả khi Admin upload, theo quy tắc Task 36).
  4. Nếu cần chỉnh vạch dừng/đèn, người dùng/Admin gọi `POST /api/jobs/<job_id>/confirm-geometry` (`app.py:L6634`) để chạy lại từ frame 0.
- Với ảnh tĩnh: gọi `process_image()` (`app.py:L4656`) — chỉ đánh giá `POSSIBLE_RED_LIGHT_VIOLATION` hoặc `NO_VIOLATION_EVIDENCE`, **không bao giờ** kết luận `VIOLATION_CONFIRMED` trên ảnh đơn lẻ (`app.py:L4764-L4805`).

### Luồng 3 — Giám sát Camera trực tiếp (Live Camera — NGUỒN DUY NHẤT ghi hồ sơ chính thức)
- Admin cấu hình vùng giám sát cho `camera_id` qua `POST/PUT /api/camera-zones/<camera_id>` (`app.py:L6856`) → lưu bảng `camera_zones`.
- Admin bật luồng qua `POST /api/live-camera/start` (`app.py:L6909`) → khởi tạo `LiveCameraStream` + `LiveCameraRuntimeManager` (`CameraRuntimeBundle` riêng biệt cho từng camera, không chia sẻ ByteTrack/ViolationEngine).
- Stream MJPEG trả về qua `GET /api/live-camera/stream` (`app.py:L6975`).
- Khi `ViolationEngine` + `CrossingGate` xác nhận vi phạm trên live stream (`app.py:L4440-L4462`), hệ thống stage đủ bộ ảnh bằng chứng nguyên tử (`annotated`, `original`, `vehicle_crop`, `plate_crop`) và gọi `record_violation()` ghi vào `data/traffic_evidence.db` kèm chống trùng theo `compute_event_dedup_key()`.
