# 12 – GRADUATION REPORT SPECIFICATION & DIAGRAMS (100% CODE-GROUNDED)

Toàn bộ tác nhân, ca sử dụng, lớp, bảng CSDL và luồng dưới đây đều tồn tại thực tế trong mã nguồn hiện tại (không thêm thực thể giả định).

---

## A. Phân tích yêu cầu (Requirement Analysis)

### 1. Actors thực tế (2 tác nhân)
1. **Người dân / Khách (Customer / Public User):** Không cần đăng nhập. Được phép tra cứu vi phạm theo biển số & loại xe (`/`), tải lên ảnh/video phân tích AI công khai (không ghi DB chính thức), xem trạng thái Camera công cộng (chỉ đọc) và Hướng dẫn.
2. **Cán bộ quản trị (Admin):** Đăng nhập qua tài khoản nội bộ trong bảng `admin_accounts` (`/api/login`). Có toàn quyền của khách cộng thêm: cấu hình vùng giám sát theo `camera_id` (`camera_zones`), bật/tắt/xem live camera MJPEG, xem/xác minh/từ chối/xóa hồ sơ vi phạm, đối soát bằng chứng và xuất biên bản PDF.

### 2. Yêu cầu chức năng (Functional Requirements)
- **FR-01:** Tra cứu hồ sơ vi phạm theo biển số chuẩn hóa & loại xe (phân tách trường công khai/nội bộ theo RBAC).
- **FR-02:** Phân tích ảnh/video tải lên bằng pipeline 4 mô hình AI (chế độ phân tích độc lập, không ghi đè DB chính thức) và hỗ trợ xem/hiệu chỉnh hình học (Geometry Review).
- **FR-03:** Xác thực phiên Admin bằng mật khẩu băm (Werkzeug) và quản lý tài khoản qua Flask CLI (`admin-create`, `admin-reset`).
- **FR-04:** Cấu hình và lưu phiên bản vùng giám sát riêng cho từng `camera_id` (Road ROI, Lane ROI, Signal ROI, Stop-line, Direction Vector).
- **FR-05:** Giám sát camera trực tiếp (Webcam/RTSP), stream MJPEG chú thích realtime và tự động ghi hồ sơ vi phạm kèm bộ 4 ảnh bằng chứng nguyên tử vào SQLite.
- **FR-06:** Quản lý hồ sơ vi phạm (thống kê tổng quan, xem chi tiết 4 ảnh bằng chứng, xác minh/từ chối/xóa, đối soát file, xuất biên bản dự thảo PDF A4 tiếng Việt).

### 3. Yêu cầu phi chức năng (Non-Functional Requirements)
- **NFR-01 (Độ an toàn quyết định — Fail-Closed):** Không xác nhận vi phạm khi đèn `UNKNOWN`, chưa đủ hình học hoặc xe xuất hiện sau vạch dừng; không bịa biển số khi OCR không đạt chuẩn cú pháp Việt Nam.
- **NFR-02 (Bảo mật & RBAC):** Chặn truy cập trái phép toàn bộ `/api/admin/*`, `/api/camera-zones*`, `/api/live-camera/*` với mã HTTP `403`; chặn path traversal trên `/uploads/` và `/results/`; mật khẩu lưu dạng băm, không plaintext.
- **NFR-03 (Toàn vẹn dữ liệu bằng chứng):** Ghi ảnh bằng chứng nguyên tử có kiểm chứng đọc được trước khi commit bản ghi SQLite; chống ghi trùng bằng `recorded_journeys` và `compute_event_dedup_key()`.
- **NFR-04 (Khả năng kiểm thử & bảo trì):** Kiến trúc phân tách 16 module chuyên biệt trong `source/`, có bộ 378 bài kiểm thử hồi quy tự động.

### 4. Sơ đồ Use Case tổng quát

```mermaid
flowchart LR
    Guest(["Người dân / Khách"])
    Admin(["Cán bộ quản trị (Admin)"])

    UC1["UC-01: Tra cứu vi phạm theo biển số"]
    UC2["UC-02: Tải ảnh/video phân tích AI"]
    UC3["UC-03: Xem & chỉnh hình học upload (Geometry Review)"]
    UC4["UC-04: Đăng nhập / Đăng xuất Admin"]
    UC5["UC-05: Cấu hình vùng giám sát Camera (camera_zones)"]
    UC6["UC-06: Giám sát Live Camera & Ghi nhận vi phạm chính thức"]
    UC7["UC-07: Quản lý, Xác minh, Xóa hồ sơ vi phạm"]
    UC8["UC-08: Xuất biên bản dự thảo PDF"]

    Guest --> UC1
    Guest --> UC2
    Guest --> UC3
    Admin --> UC1
    Admin --> UC2
    Admin --> UC3
    Admin --> UC4
    Admin --> UC5
    Admin --> UC6
    Admin --> UC7
    Admin --> UC8
```

---

## B. Thiết kế hệ thống (UML Diagrams dựa trên code thực tế)

### 1. Activity Diagram — Luồng xử lý 1 khung hình video/camera

```mermaid
flowchart TD
    Start([Nhận khung hình BGR]) --> YoloA["YOLO-A phát hiện phương tiện"]
    YoloA --> DetFilter["DetectionFilter lọc theo Road ROI"]
    DetFilter --> ByteTrack["PreTrackByteTracker + VehicleTrackLedger"]
    ByteTrack --> YoloB["YOLO-B phát hiện đèn (Full frame / Signal ROI / C3 xoay 90° CW)"]
    YoloB --> Smoother["signal_aspects + SignalStateSmoother -> signal_state"]
    Smoother --> Spatial["assess_vehicle_spatial_context (UnifiedSpatialModel)"]
    Spatial --> Gate["CrossingGate.observe() + ViolationEngine.evaluate()"]
    Gate --> CheckViol{"should_violate == True?"}
    CheckViol -- "Không" --> DrawNormal["Vẽ khung xe thường + trạng thái đèn + vạch dừng"]
    CheckViol -- "Có" --> YoloC["YOLO-C cắt biển số trên track_crop_buffer"]
    YoloC --> OCR["Tesseract OCR + plate_validator"]
    OCR --> VehVerify["verify_vehicle_class_on_crops (lọc phi cơ giới)"]
    VehVerify --> ValidMotor{"Xe cơ giới hợp lệ?"}
    ValidMotor -- "Không" --> DrawNormal
    ValidMotor -- "Có" --> DrawViol["Vẽ khung ĐỎ vi phạm + nhãn Vượt đèn đỏ + inset OCR"]
    DrawViol --> CheckMode{"source_mode == camera?"}
    CheckMode -- "Có (Live Camera)" --> SaveDB["Stage 4 ảnh nguyên tử + record_violation() -> SQLite"]
    CheckMode -- "Không (Manual Upload)" --> ReturnMem["Trả danh sách sự kiện tạm (KHÔNG ghi DB)"]
    DrawNormal --> End([Xuất frame / MJPEG / MP4])
    SaveDB --> End
    ReturnMem --> End
```

### 2. Sequence Diagram — Luồng Live Camera phát hiện & lưu hồ sơ vi phạm

```mermaid
sequenceDiagram
    actor Admin
    participant UI as templates/index.html
    participant API as app.py (Flask)
    participant Live as LiveCameraStream & RuntimeManager
    participant AI as YOLO-A/B + ByteTrack + ViolationEngine/CrossingGate
    participant Plate as YOLO-C + Tesseract OCR
    participant DB as ViolationRecordService + SQLite

    Admin->>UI: Chọn CAM-01, nhấn "Bắt đầu giám sát"
    UI->>API: POST /api/live-camera/start
    API->>Live: Tải cấu hình camera_zones & khởi chạy luồng đọc frame
    loop Mỗi khung hình
        Live->>AI: Frame BGR + UnifiedSpatialModel
        AI-->>Live: should_violate = True (đèn RED lúc cắt vạch)
        Live->>Plate: resolve_violation_plate_from_crops()
        Plate-->>Live: plate_text, plate_crop, best_vehicle_crop, ocr_details
        Live->>DB: stage_evidence_bundle() (4 ảnh nguyên tử) + record_violation()
        DB-->>Live: violation_id (SQLite)
        Live-->>UI: Khung hình MJPEG chú thích đỏ (/api/live-camera/stream)
    end
```

### 3. Class Diagram — Các lớp lõi thực tế trong `source/`

```mermaid
classDiagram
    class FunctionalModelConfig {
        +str mode
        +DetectorSpec vehicle_detector
        +DetectorSpec traffic_light_detector
        +DetectorSpec plate_detector
        +DetectorSpec stop_line_detector
        +three_models_ready() bool
        +four_models_ready() bool
    }
    class Detection {
        +int class_id
        +str class_name
        +float confidence
        +tuple bbox
        +int track_id
        +int frame_index
    }
    class PreTrackByteTracker {
        +update(detections) list~Detection~
    }
    class VehicleTrackLedger {
        +update(detections, frame_index) dict
    }
    class MediaAnalysisContext {
        +str decision_state
        +bool is_violation_ready
        +tuple stop_line
        +tuple signal_roi
        +tuple lane_roi
        +str allowed_direction
    }
    class UnifiedSpatialModel {
        +bool geometry_confirmed
        +list corridors
    }
    class CrossingGate {
        +tuple p1
        +tuple p2
        +str direction
        +observe(track_id, contact, frame_index) CrossingCandidate
    }
    class ViolationEngine {
        +StopLineConfig stop_line
        +dict history
        +set recorded_journeys
        +observe_signal(frame_index, signal_state)
        +evaluate(detection, signal_state, frame_shape) bool
    }
    class SignalStateSmoother {
        +int minimum_votes
        +int max_hold_frames
        +update(state, confidence) str
    }
    class ViolationRecordService {
        +stage_evidence_bundle() StagedEvidenceBundle
        +record_violation(record, staged_bundle) dict
        +query_admin_violations() list
    }

    PreTrackByteTracker --> Detection
    VehicleTrackLedger --> Detection
    MediaAnalysisContext --> UnifiedSpatialModel
    ViolationEngine --> Detection
    ViolationEngine --> SignalStateSmoother
    CrossingGate ..> ViolationEngine : dual confirmation
```

### 4. Deployment Diagram — Kiến trúc triển khai thực tế & khuyến nghị Production

```mermaid
flowchart LR
    subgraph Client["Trình duyệt người dùng / Admin"]
        Browser["Chrome / Edge (HTML5 + Video + Canvas)"]
    end

    subgraph Edge["Lớp biên mạng (Khuyến nghị triển khai)"]
        CF["Cloudflare Tunnel / Reverse Proxy (HTTPS + WAF)"]
    end

    subgraph Server["Máy chủ ứng dụng Python / GPU (Hiện tại: Windows Local CPU)"]
        WSGI["Flask (dev) / Waitress-Gunicorn (prod)"]
        Models["4 Checkpoints Hybrid YOLO11n + CBAM (.pt)"]
        Tess["Tesseract OCR Binary"]
        SQLite[("SQLite: data/traffic_evidence.db")]
        Disk["Local Storage: uploads/ & results/web_outputs/evidence/"]
    end

    Browser <-->|HTTPS| CF
    CF <-->|HTTP 127.0.0.1:5000| WSGI
    WSGI --> Models
    WSGI --> Tess
    WSGI --> SQLite
    WSGI --> Disk
```
