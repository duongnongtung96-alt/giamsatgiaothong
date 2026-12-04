# 15 – FINAL FORENSIC CHECK & RELEASE READINESS (TASK 38)

**Dự án:** Hệ thống AI Giám sát Giao thông – Phát hiện Phương tiện Vượt Đèn Đỏ (Hybrid YOLO11n + CBAM)  
**Ngày kiểm toán:** 2026-12-04  
**Phạm vi & chế độ:** READ-ONLY FORENSIC CHECK (không sửa source code, không sửa model, không sửa database, không sửa test/cấu hình runtime, không xóa dữ liệu/backup/evidence, không commit/push Git, không tạo cấu hình Cloudflare).  
**Nguyên tắc kết luận:** Chỉ đánh dấu **PASS** khi có bằng chứng kiểm chứng trực tiếp tại thời điểm kiểm toán; tuyệt đối không gán metrics/metadata của checkpoint backup cho checkpoint active.

---

## 1. Executive Summary

Cuộc kiểm toán đối soát toàn diện trước khi đưa mã nguồn lên Git và chuẩn bị triển khai Cloudflare cho thấy **lõi nghiệp vụ AI, pipeline phát hiện vi phạm, bộ kiểm thử tự động và khởi động Flask cục bộ đều hoạt động ổn định và nhất quán với thiết kế fail-closed**, nhưng **chưa đạt điều kiện để commit/push Git ngay lập tức và chưa đạt điều kiện triển khai Cloudflare trực tiếp** do tồn tại các blocker nghiêm trọng về cấu trúc Git, `.gitignore`, bảo mật API/session và kiến trúc SSR/CORS/giới hạn proxy.

| Giai đoạn / Hạng mục | Trạng thái | Kết luận | Lý do cốt lõi |
|---|---|---|---|
| **1. Bốn mô hình active YOLO-A/B/C/D + CBAM L17** | **PASS** | **GO (Local)** | 4/4 checkpoint load thành công qua `app.load_models()`, đúng class mapping, đúng CBAM Layer 17, đúng `task` (`detect`×3, `segment`×1). |
| **2. Pipeline AI, fail-closed, dedup, UNKNOWN** | **PASS** | **GO (Local)** | Luồng `YOLO-A → ByteTrack/Ledger → YOLO-B/Smoother → YOLO-D/Geometry → CrossingGate → ViolationEngine → YOLO-C/OCR` đã xác minh trực tiếp trong mã nguồn. |
| **3. Bộ kiểm thử tự động (Regression Suite)** | **PASS** | **GO (Local)** | `378` test thu thập: **375 PASS, 0 FAIL, 0 ERROR, 3 SKIP** (`27.605s`, exit code `0`); CSDL active giữ nguyên SHA-256. |
| **4. Database, Evidence & Flask API** | **PASS WITH FINDINGS** | **CONDITIONAL GO (Local)** | Flask khởi động & PDF export hoạt động; 19/19 file ảnh evidence khớp DB (0 orphan). Tồn tại 3 bản ghi cũ/demo không có ảnh, 0 camera Live đang hiệu chỉnh (`stop_line_configured=0`), và `GET /api/violations` công khai trả toàn bộ bản ghi gồm `UNKNOWN`/demo. |
| **5. Git Commit / Push Release Readiness** | **FAIL (BLOCKED)** | **NO-GO** | **Blocker P0:** Thư mục `.git` nằm sai ở thư mục cha `D:/ADMIN/Documents/.git` (lẫn tệp cá nhân), chưa có `.git` riêng trong dự án, chưa có remote/commit, và `.gitignore` hiện tại bỏ sót **1.34 GB (1,988 files)** gồm 14 file SQLite `.db`, 24 file `epoch*.pt`, `reports/`, `backups/`, `datasets/`. |
| **6. Cloudflare Tunnel (Full-Stack Flask)** | **FAIL (BLOCKED)** | **NO-GO** | Chưa cài `cloudflared`, chưa có WSGI server sản xuất (đang dùng Flask dev server), thiếu `ProxyFix`, `TRAFFIC_AI_SECRET_KEY` & `TRAFFIC_AI_COOKIE_SECURE=1`, xung đột giới hạn upload `512 MB` (Flask) vs `100 MB` (Cloudflare Free/Pro), và thiếu header chống buffer cho MJPEG stream. |
| **7. Cloudflare Pages (Frontend) + Tunnel (Backend)** | **FAIL (BLOCKED)** | **NO-GO** | `templates/index.html` phụ thuộc 22 biểu thức Jinja2 SSR, dùng hoàn toàn đường dẫn tương đối `/api/*`, backend không có CORS và `SESSION_COOKIE_SAMESITE="Lax"` sẽ chặn cookie phiên Admin giữa hai origin khác nhau. |

---

## 2. Kết quả kiểm tra bốn mô hình (YOLO-A / YOLO-B / YOLO-C / YOLO-D)

### 2.1. Xác minh 4 checkpoint đang cấu hình và thực sự sử dụng tại runtime

Kiểm chứng trực tiếp qua `source.model_config.build_functional_model_config(Path("."))`, `validate_four_model_config(cfg)`, `ultralytics.YOLO(...)` và `app.load_models()` trên môi trường `.venv` (`Python 3.11.9`, `torch 2.15.0+cpu`, `ultralytics 8.4.208`):

- `three_models_ready = True`, `stop_line_model_ready = True`, `four_models_ready = True`.
- `app.load_models()` trả về `core_ready=True`, `optional_stop_line_ready=True`, `stop_line_status='loaded'`, `device='cpu'`.
- Cả 4 checkpoint đều đi qua các validator bắt buộc khi load (`app.py:L816-L838`): `validate_class_mapping()`, `validate_cbam_compatibility(expected_layer=17)`, và riêng YOLO-D thêm `validate_segmentation_compatibility()`.
- `source/model_config.py:L111-L124` khóa cứng đường dẫn phê duyệt (mọi biến môi trường `TRAFFIC_AI_*_MODEL` trỏ sai file hoặc `TRAFFIC_AI_LEGACY_PLATE_MODEL` đều bị từ chối với `ValueError`).

| Thuộc tính kiểm chứng | YOLO-A (Vehicle) | YOLO-B (Traffic Light) | YOLO-C (License Plate) | YOLO-D (Stop Line) |
|---|---|---|---|---|
| **Role contract** | `vehicle_detector` (`required=True`) | `traffic_light_detector` (`required=True`) | `plate_detector` (`required=True`) | `stop_line_detector` (`required=False`) |
| **Active checkpoint** | `models/yoloA/best.pt` | `models/yoloB/best.pt` | `models/yoloC/best.pt` | `models/yoloD/best.pt` |
| **Kích thước (Bytes / MB)** | `5,485,515 B` (`5.23 MB`) | `5,482,699 B` (`5.23 MB`) | `5,481,035 B` (`5.23 MB`) | `6,016,277 B` (`5.74 MB`) |
| **LastWriteTime** | `2026-11-30 17:05:22` | `2026-11-16 01:42:02` | `2026-11-11 17:08:14` | `2026-11-21 14:36:12` |
| **Full SHA-256** | `AF0D61101F345B0034E2444514A20E2DC1C6C0608B5D5C58D7F54CE4C8197DC7` | `E1A3490112B73544AAAD8D0960C1C7D46185338B0A1FCAEED24D6CAA3A44C2F0` | `41652FC8A0C83E675DF6F29F60E3F63746FB841C0BBA65F72BFCFD6045E9077D` | `68575DF006A5D0A60693BD22418727D80735664545ECAFCFBA955F24E95AA066` |
| **Task** | `detect` | `detect` | `detect` | `segment` |
| **Class mapping (`model.names`)** | `{0: 'bus', 1: 'car', 2: 'motorbike', 3: 'truck'}` | `{0: 'green', 1: 'red', 2: 'yellow'}` | `{0: 'license_plate'}` | `{0: 'stop_line'}` |
| **Total layers** | `25` | `25` | `25` | `25` |
| **Layer 17** | `CBAM` (`ultralytics.nn.modules.conv.CBAM`) | `CBAM` (`ultralytics.nn.modules.conv.CBAM`) | `CBAM` (`ultralytics.nn.modules.conv.CBAM`) | `CBAM` (`ultralytics.nn.modules.conv.CBAM`) |
| **Head & `f`** | `Detect`, `f=[17, 20, 23]` | `Detect`, `f=[17, 20, 23]` | `Detect`, `f=[17, 20, 23]` | `Segment`, `f=[17, 20, 23]` |
| **Parameters** | `2,594,878` | `2,594,683` | `2,594,293` | `2,847,061` |
| **YAML kiến trúc** | `models/yoloA/yolo11n_cbam_vehicle_A.yaml` (`nc: 4`, L17 `CBAM [64]`) | `models/yoloB/yolo11n_cbam_traffic_light_B.yaml` (`nc: 3`, L17 `CBAM [64]`) | `models/yoloC/yolo11n_cbam_plate.yaml` (`nc: 1`, L17 `CBAM [64]`) | `models/yoloD/yolo11n-seg-cbam.yaml` (`nc: 1`, L17 `CBAM [64, 7]`) |
| **Trạng thái kiểm chứng** | **PASS** | **PASS** | **PASS** | **PASS** |

### 2.2. Đối soát phân tách Active Checkpoint vs Backup / Epoch Checkpoint (Cảnh báo quan trọng)

Kiểm tra SHA-256 giữa `models/*/best.pt` và các bản `last.pt` / `backups/hotfix_20261201_current_models/*` phát hiện sự khác biệt rõ ràng cần tách bạch tuyệt đối:

| Model | Active `models/*/best.pt` (16 ký tự đầu SHA-256) | `backups/hotfix_20261201_current_models/*` | `last.pt` / bản phụ trong `models/` | Đối soát |
|---|---|---|---|---|
| **YOLO-A** | `AF0D61101F345B00` | `AF0D61101F345B00` (**TRÙNG**) | `models/yoloA/last.pt`: `23B5C6A796C7715C` (khác) | Active trùng backup hotfix 2026-12-01. |
| **YOLO-B** | `E1A3490112B73544` (trùng `model_info.json` V2) | `1501A053F8E443C8` (**KHÁC**) | `yoloB_finetuned_v2.pt`: `E1A3490112B73544` (**TRÙNG**); `weights/last.pt`: `850DD2A2C955F757` (khác) | **KHÔNG lấy metrics của bản backup 12/01 gán cho active V2.** |
| **YOLO-C** | `41652FC8A0C83E67` (mtime `2026-11-11`) | `083A8FF911B3BC8B` (**KHÁC**) | `models/yoloC/last.pt`: `1387D5140A567233` (khác) | **Cảnh báo:** `models/yoloC/args.yaml` (mtime `2026-12-01`, run `yoloC_hybrid_cbam_50epochs`) thuộc đợt train 12/01 (`last.pt`/`weights/epoch*.pt`), **KHÔNG thuộc active `best.pt` ngày 11/11**. |
| **YOLO-D** | `68575DF006A5D0A6` | `68575DF006A5D0A6` (**TRÙNG**) | `models/yoloD/last.pt`: `974D5C58E73107FE` (khác) | Active trùng backup hotfix 2026-12-01. |

### 2.3. Kiểm tra luồng xử lý End-to-End, Fail-Closed, Chống trùng & Xử lý `UNKNOWN`

- **Luồng thực thi chính (`PASS`):**
  1. `YOLO-A` phát hiện phương tiện → `DetectionFilter` (`source/vehicle_zones.py`) → `PreTrackByteTracker` + `VehicleTrackLedger` (`source/track_ledger.py`) quản lý `track_id` và `vehicle_journey_id` (kèm kế thừa lịch sử khi đổi ID).
  2. `YOLO-B` nhận diện đèn giao thông (`conf_b=0.25`, hỗ trợ phóng to `signal_roi` + xoay 90° cho đèn ngang tại `app.py:L1193-L1310`) → `is_luminous_traffic_light()`, `suppress_overlapping_signal_detections()`, `analyze_signal_head_aspects()` tách mũi tên rẽ phải (`source/signal_aspects.py`) → `SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=4)` (`source/violation_engine.py:L500-L573`).
  3. Hình học vùng giám sát:
     - **Upload:** `estimate_upload_context()` (`source/media_analysis.py`) chạy `YOLO-D` phân đoạn vạch dừng (`source/stop_line_geometry.py`), fallback OpenCV Canny/Hough nền trung vị (`source/stop_line_background.py`) kèm kiểm tra loại trừ crosswalk.
     - **Live Camera:** Tải cấu hình hiệu chỉnh thủ công từ bảng `camera_zones` qua `CameraConfigService` / `LiveCameraRuntimeManager` (`source/camera_config_service.py`).
  4. `CrossingGateRegistry` / `CrossingGate` (`source/crossing_gate.py:L111-L388`) xác minh track đi từ `pre -> post` qua đoạn vạch dừng hữu hạn với tối thiểu `min_pre_observations=2` frame trước vạch, chuyển động đúng hướng, và đèn tại frame vượt là `red` (nếu cửa sổ đèn quanh frame vượt có `green` thì không nâng lên `red` — `L319-L320`).
  5. `ViolationEngine.evaluate()` (`source/violation_engine.py:L245-L473`) xác minh tọa độ đáy-giữa bbox cắt đoạn vạch dừng hữu hạn, đóng băng `crossing_signal` tại thời điểm cắt vạch (kiểm tra đồng nhất qua khoảng trống frame `_signal_consistent_across_gap()`), kiểm tra `post_line_violation_region` (Zone 3) và `track_stable` (`seen_frames >= 2`).
  6. **Kích hoạt `YOLO-C` + Tesseract OCR có điều kiện (`app.py:L3979-L4028`):** Chỉ chạy `resolve_violation_plate_from_crops()` và `verify_vehicle_class_on_crops()` / `decide_event_vehicle()` khi `should_violate == True` (sau khi cả `ViolationEngine` và `CrossingGate` đồng thuận). Phương tiện phi cơ giới bị loại trừ ở `L4013-L4024`.
- **Điều kiện Fail-Closed (`PASS`):**
  - Hình học chưa xác nhận / thiếu vạch dừng / trùng crosswalk → `is_violation_ready=False`, `decision_state="NEEDS_CONFIRMATION"`, không xét vi phạm.
  - Trạng thái đèn không đủ phiếu hoặc quá `max_hold_frames` hoặc chênh lệch qua gap → `"unknown"`, tuyệt đối không suy diễn thành `"red"`.
  - Track xuất hiện lần đầu ở phía sau vạch (`first_side == "post"`) hoặc có `gap > 1.0s` → không tạo vi phạm.
- **Chống ghi nhận trùng (`PASS`):**
  - Tầng bộ nhớ runtime: `CrossingGate` đặt `state.emitted = True` (mỗi track tối đa 1 candidate), `ViolationEngine` đặt `crossing_consumed = True` và theo dõi `recorded_journeys: set[int]`.
  - Tầng dịch vụ CSDL (`source/violation_record_service.py:L297-L345`): `_find_duplicate_locked()` dưới `RLock` kiểm tra 3 lớp tuần tự: (1) `session_id + vehicle_journey_id`, (2) `session_id + track_id`, (3) `camera_id + event_dedup_key` (hash SHA-256 32 ký tự từ `camera_id | source_token | entity_token | time_bucket` tại `L127-L181`, không phụ thuộc vào biển số nên chống trùng tốt ngay cả khi `plate == "UNKNOWN"`).
- **Xử lý `UNKNOWN` (`PASS`):**
  - Nếu YOLO-C không phát hiện biển hoặc Tesseract OCR không đạt chuẩn cú pháp biển số Việt Nam (`source/plate_validator.py`), hệ thống ghi nhận `plate = "UNKNOWN"` (lưu `raw_ocr` và `ocr_confidence` trong `raw_metadata`, không bịa ký tự).
  - Kiểm chứng API: `GET /api/violations/search?plate=UNKNOWN` trả về `200 OK` với `{"real": [], "simulated": [], "violations": []}` (không trả nhầm các hồ sơ `UNKNOWN` cho người dân).
- **Phân biệt luồng Upload và Live Camera (`PASS WITH NUANCE`):**
  - `/api/upload` (`app.py:L6315`) luôn chạy lần đầu với `persist_events=False` và dùng AutoGeometry (`source_mode="upload"`). Với khách công khai (guest), `mode` bị ép `"analysis"` và `camera_id` ép `PUBLIC_UPLOAD_CAMERA_ID` (`L6497-L6499`) — tuyệt đối không ghi DB.
  - **Lưu ý đối soát quan trọng:** Upload KHÔNG hoàn toàn vô hiệu hóa ghi DB ở mọi nhánh của Admin: (a) `/api/jobs/<job_id>/confirm-geometry` (`app.py:L6727`) cho phép `allow_db_persist = True` nếu Admin gửi `mode="monitoring"` và xác nhận hình học; (b) route form đồng bộ cũ `POST /` (`app.py:L7304`) có `persist_events=(mode == "monitoring")` cho Admin.
  - Luồng Live Camera (`app.py:L4430-L4518`, `L6909-L6993`) dùng cấu hình từ `camera_zones`, luôn gọi `record_violation(..., staged_bundle=staged)` để ghi CSDL chính thức.
  - Giữa Live Camera và Upload có khóa loại trừ đơn tiến trình (`app.py:L6477`: trả `409 Conflict` khi upload trong lúc Live Camera đang chạy để tránh trộn state ByteTrack).

### 2.4. Đối soát môi trường & phụ thuộc runtime

- `requirements.txt` ghim `opencv-python==4.10.0.84` và `numpy==2.2.0`, nhưng `.venv` thực tế đang chạy `opencv-python==5.0.0.93`, `numpy==2.4.6`, `pillow==13.0.0` (`pillow` chưa có trong `requirements.txt`, dù `app.py:L29` dùng để vẽ text Unicode tiếng Việt).
- `.venv-cuda` không cài `ultralytics` (`ModuleNotFoundError`); môi trường chạy thực tế `.venv` là CPU-only (`torch 2.15.0+cpu`, `cuda: False`).
- `ffmpeg` và `tesseract` không nằm trong `PATH` hệ thống: `app.py` tự dò `Tesseract` tại `C:\Program Files\Tesseract-OCR\tesseract.exe` (có tồn tại) và tự dò `ffmpeg-win-x86_64-v7.1.exe` bên trong `imageio_ffmpeg` của Python gốc (`C:\Users\ADMIN\AppData\Local\Programs\Python\Python311\...`) — điều này sẽ **không tự tái lập** khi chuyển sang máy chủ/container khác.
- OpenCV báo thiếu `openh264-2.5.0-win64.dll` khi mở `VideoWriter(avc1)`, buộc fallback transcode bằng FFmpeg hoặc WebM/mp4v.

---

## 3. Kết quả kiểm thử và Regression

### 3.1. Regression Test Suite (`scripts/run_regression.py`)

Chạy trực tiếp trên `.venv\Scripts\python.exe scripts\run_regression.py` (môi trường test tự cô lập DB/upload/output qua `tests/_test_support.py`):

| Chỉ số | Kết quả thực tế |
|---|---|
| **Tổng số test thu thập (Collected)** | `378` (trong 41 file `tests/test_*.py`) |
| **Tests run** | `378` |
| **PASS** | **`375`** |
| **FAIL** | **`0`** |
| **ERROR** | **`0`** |
| **SKIP** | **`3`** |
| **Thời gian chạy** | `27.605s` |
| **Process Exit Code** | `0` |
| **Toàn vẹn CSDL active trước/sau chạy test** | `SHA-256 = A6F276C4B7DAA13CC12E33F133EB248E569F3E61A62D2EAA8570A4468098CB41` (**UNCHANGED = True**) |

**Chi tiết 3 test bị `SKIP` và nguyên nhân xác minh:**

| # | Test case | File kiểm thử | Nguyên nhân SKIP |
|---|---|---|---|
| 1 | `test_ad_banner_outside_vehicle_or_upper_wall_never_drawn_as_plate` | `tests/test_critical_image_geometry.py` | `Test upload image not present` (ảnh mẫu chẩn đoán trong `uploads/` đã được dọn ở Task 36B). |
| 2 | `test_diagnostic_image_filters_far_upstream_motorbikes_from_monitoring_output` | `tests/test_task31_monitoring_region.py` | `Diagnostic image not present` (ảnh chẩn đoán tùy chọn không tồn tại trong workspace). |
| 3 | `test_intersection_static_image_gates_off_yolo_c_ocr_for_unconfirmed_vehicles` | `tests/test_task32c_recovery.py` | `Diagnostic image not present` (ảnh chẩn đoán tùy chọn không tồn tại trong workspace). |

### 3.2. Kiểm chứng khởi động Flask và các chức năng API chính

Thực thi trên bản sao tạm cô lập của `data/traffic_evidence.db` (không ghi vào CSDL thật), kiểm tra qua Flask `test_client()`:

| Endpoint | Quyền | HTTP Status | MIME / Kích thước | Kết quả kiểm chứng |
|---|---|---|---|---|
| `GET /` | Public | `200` | `text/html` | **PASS** — Render trang tra cứu & nhận diện AI. |
| `GET /admin` | Public | `302` | `text/html` | **PASS** — Chuyển hướng yêu cầu đăng nhập Admin. |
| `GET /api/violations/search?plate=12H-019.21` | Public | `200` | `application/json` | **PASS** — Trả đúng bản ghi ID 82 (`real`). |
| `GET /api/violations/search?plate=UNKNOWN` | Public | `200` | `application/json` | **PASS** — Trả rỗng (`[]`), không lộ hồ sơ `UNKNOWN`. |
| `GET /api/violations` | Public | `200` | `application/json` | **FINDING (Rủi ro)** — Không yêu cầu đăng nhập nhưng trả 8 bản ghi gồm 4 bản ghi `UNKNOWN` và 2 bản ghi `DEMO-CAM-01`. |
| `GET /api/camera-zones`, `/api/live-camera/status`, `/api/admin/*` (7 routes) | Public | `403` | `application/json` | **PASS** — Tất cả route quản trị đều chặn truy cập chưa xác thực. |
| `GET /admin` | Admin | `200` | `text/html` (`89,802 B`) | **PASS** — Hiển thị bảng điều khiển Admin. |
| `GET /api/camera-zones` | Admin | `200` | `application/json` | **PASS** — Trả `CAM-01` (`config_version: 131`). |
| `GET /api/live-camera/status` | Admin | `200` | `application/json` | **PASS** — Trả `status: "stopped"`. |
| `GET /api/admin/overview` | Admin | `200` | `application/json` | **PASS** — `real_total: 6, pending: 6, demo: 2`. |
| `GET /api/admin/violations` | Admin | `200` | `application/json` | **PASS** — `count: 8`. |
| `GET /api/admin/violations/82` | Admin | `200` | `application/json` | **PASS** — Đầy đủ metadata crossing/confirmation/corridor. |
| `GET /api/admin/violations/82/evidence` | Admin | `200` | `application/json` | **PASS** — `corrupt_required: []`, `corrupt_optional: []`. |
| `GET /api/admin/violations/85/evidence` | Admin | `200` | `application/json` | **PASS** — Xử lý hợp lệ trường hợp thiếu `plate_crop` tùy chọn. |
| `GET /api/admin/violations/82/report.pdf` | Admin | `200` | `application/pdf` (`177,754 B`, `%PDF-1.4`) | **PASS** — Xuất biên bản PDF hợp lệ. |

---

## 4. Kết quả kiểm tra Database, Evidence và API

### 4.1. Trạng thái SQLite (`data/traffic_evidence.db`)

- **File active:** `data/traffic_evidence.db` (`90,112 B`, `mtime: 2026-12-01 20:39:17`).
- **File dư rỗng:** `data/traffic_violations.db` (`0 B`, `mtime: 2026-11-27 18:30:39`) — file rỗng không dùng tới.
- **Schema thực tế (chế độ `mode=ro`):** 3 bảng nghiệp vụ + 1 bảng hệ thống `sqlite_sequence`; **0 Foreign Key vật lý** trên tất cả bảng:
  - `admin_accounts`: `1` dòng (`username='admin_local'`, `role='admin'`, `is_active=1`, `last_login_at='2026-11-29T06:52:55Z'`).
  - `camera_zones`: **`131` dòng**, toàn bộ đều là lịch sử phiên bản của `camera_id='CAM-01'` (`config_version=131`), và **`0/131` dòng có `stop_line_configured = 1`** (hiện chưa có camera Live nào được hiệu chỉnh sẵn để giám sát).
  - `violations`: **`8` dòng** (`27` cột; `6` dòng `test_only=0`, `2` dòng `test_only=1`).

### 4.2. Đối soát bộ 4 ảnh Evidence (OpenCV decode trực tiếp trên đĩa)

Kiểm tra giải mã vật lý (`cv2.imread`) toàn bộ 4 ảnh (`evidence_path` [annotated], `raw_metadata.original_frame_path` [original], `vehicle_crop_path`, `plate_crop_path`) cho tất cả 8 bản ghi trong `violations`:

| ID | Biển số | Camera | `test_only` | Ảnh Annotated | Ảnh Original (sạch) | Ảnh Crop Xe | Ảnh Crop Biển số | Đánh giá |
|---|---|---|---|---|---|---|---|---|
| `1` | `30-H89234` | `CAM-01` | `0` | `NONE` | `NONE` | `NONE` | `NONE` | **Dữ liệu cũ/lỗi định dạng biển**, thiếu 4/4 ảnh. |
| `2` | `30H-892.34` | `DEMO-CAM-01` | `1` | `NONE` | `NONE` | `NONE` | `NONE` | Dữ liệu demo (`test_pending`), không có ảnh. |
| `82` | `12H-019.21` | `CAM-01` | `0` | **OK** (`356 KB`, `1080×1572`) | **OK** (`335 KB`, `1080×1572`) | **OK** (`22 KB`, `254×239`) | **OK** (`2.7 KB`, `40×87`) | **PASS (4/4 ảnh đầy đủ & đọc được)** |
| `83` | `UNKNOWN` | `CAM-01` | `0` | **OK** (`191 KB`, `720×1280`) | **OK** (`174 KB`, `720×1280`) | **OK** (`14 KB`, `206×227`) | **OK** (`1.2 KB`, `22×63`) | **PASS (4/4 ảnh; biển nhỏ → `UNKNOWN` hợp lệ)** |
| `84` | `UNKNOWN` | `CAM-01` | `0` | **OK** (`209 KB`, `720×1280`) | **OK** (`193 KB`, `720×1280`) | **OK** (`17 KB`, `211×269`) | **OK** (`1.6 KB`, `35×68`) | **PASS (4/4 ảnh; `UNKNOWN` hợp lệ)** |
| `85` | `UNKNOWN` | `CAM-01` | `0` | **OK** (`193 KB`, `720×1280`) | **OK** (`178 KB`, `720×1280`) | **OK** (`14 KB`, `216×201`) | `NONE` | **PASS (3/4 ảnh bắt buộc; không có plate crop)** |
| `86` | `UNKNOWN` | `CAM-01` | `0` | **OK** (`167 KB`, `720×1280`) | **OK** (`150 KB`, `720×1280`) | **OK** (`12 KB`, `205×212`) | **OK** (`1.5 KB`, `37×50`) | **PASS (4/4 ảnh; `UNKNOWN` hợp lệ)** |
| `97` | `29D1-567.89` | `DEMO-CAM-01` | `1` | `NONE` | `NONE` | `NONE` | `NONE` | Dữ liệu demo (`test_pending`), không có ảnh. |

- **Đối soát file trên đĩa (`results/web_outputs/evidence/`):** `19` file tồn tại trên đĩa, `19` file được DB tham chiếu, **`0` file mồ côi (orphan)**, **`0` đường dẫn hỏng** trong nhóm ID 82–86.
- **Lưu ý kỹ thuật về ảnh thứ 4 (`original_frame_*.jpg`):** Tại `app.py:L4456` (Live) và `L5451` (Video), ảnh gốc không chú thích được ghi bằng `cv2.imwrite()` trực tiếp thay vì `write_evidence_image_atomic()` và không nằm trong `StagedEvidenceBundle.created_paths`; do đó nếu DB commit lỗi hoặc sự kiện bị lọc trùng, file `original_frame_*.jpg` sẽ không được tự động dọn bởi `cleanup_staged_bundle()`.

---

## 5. Git Release Readiness & Danh sách Phân loại File

### 5.1. Kiểm tra trạng thái Git hiện tại (**CRITICAL BLOCKERS**)

1. **Repository root nằm SAI vị trí (BLOCKER P0):**
   - `git rev-parse --show-toplevel` trả về **`D:/ADMIN/Documents`** (chứa `D:/ADMIN/Documents/.git`), trong khi `Test-Path d:\ADMIN\Documents\Giamsatgiaothong\.git` trả về **`False`**.
   - `git status --short` liệt kê hàng chục tài liệu cá nhân ở thư mục cha (`../10-Nông Tùng Dương.docx`, ảnh, video, `.rar`, `.zip`, đồ án khác…).
   - Nếu chạy `git add` / `git commit` trong trạng thái hiện tại, nguy cơ lộ dữ liệu cá nhân ngoài dự án là cực kỳ cao.
2. **Branch, Commit & Remote:**
   - Branch hiện tại của repo cha là `master`, **chưa có commit nào** (`fatal: your current branch 'master' does not have any commits yet`), và **chưa cấu hình remote** (`git remote -v` rỗng).
3. **Lỗ hổng `.gitignore` nghiêm trọng (BLOCKER P0):**
   - `.gitignore` hiện chỉ có `351 B` và mới chặn `.venv/`, `.venv-cuda/`, `__pycache__/`, `.env*`, `data/*.db`, `.codex_backups/`, `uploads/`, `results/`, `training_results/`.
   - `.gitignore` hiện **KHÔNG chặn 1,988 file với tổng dung lượng `1,336.99 MB` (`1.34 GB`)** gồm:
     - `reports/` (**`655.91 MB`**, 1,938 file, trong đó có **14 file SQLite `.db`** thử nghiệm!),
     - 24 checkpoint trung gian `models/**/epoch*.pt` + `models/**/last.pt` + `models/yoloB/yoloB_finetuned_v2.pt` + `models/yoloC/args.yaml` (**`642.93 MB`** dư thừa ngay bên trong `models/`!),
     - `backups/` (**`21.43 MB`**),
     - `datasets/` (**`16.56 MB`**, 5 video test),
     - `traffic_ai_patch_overlay_20261119.zip` (`0.15 MB`), `docs/test-results/`, `runtime_tmp/`, `.vscode/`.
4. **Kiểm tra Secrets & Dữ liệu nhạy cảm:**
   - Không phát hiện `.env`, khóa riêng tư (`.pem`, `PRIVATE KEY`), API key bên thứ ba hay mật khẩu production hardcode trong `app.py` / `source/` / `templates/`.
   - Mật khẩu trong `tests/` chỉ là mật khẩu giả lập unit test (`Strong-*-password!`) chạy trên DB tạm.
   - `data/traffic_evidence.db` chứa hash mật khẩu tài khoản `admin_local` và bản ghi vi phạm cục bộ — **BẮT BUỘC LOẠI TRỪ** khỏi Git (hiện đã được `.gitignore` chặn ở `data/*.db`, nhưng **14 file `.db` trong `reports/` chưa bị chặn** vì luật hiện chỉ viết `data/*.db` thay vì `*.db`!).

### 5.2. Phân loại file & ước lượng dung lượng commit

| Phân loại | Thành phần cụ thể | Số file | Dung lượng | Ghi chú triển khai Git |
|---|---|---:|---:|---|
| **MUST COMMIT (Mã nguồn & Cấu hình lõi)** | `app.py`, `source/*.py`, `templates/index.html`, `static/demo-illustration.svg`, `scripts/run_regression.py`, `tests/**` (trừ `__pycache__`), `requirements.txt`, `.gitignore` (sau khi cập nhật), `README.md`, 4 file `models/*/yolo11n*.yaml`, `models/yoloB/model_info.json` | `78` | **`1.63 MB`** | Bắt buộc có để dựng và kiểm thử hệ thống. |
| **MUST COMMIT hoặc Git LFS (4 Checkpoint Active)** | `models/yoloA/best.pt` (`5.23 MB`), `models/yoloB/best.pt` (`5.23 MB`), `models/yoloC/best.pt` (`5.23 MB`), `models/yoloD/best.pt` (`5.74 MB`) | `4` | **`21.42 MB`** | Mỗi file đều < 6 MB (dưới ngưỡng 50 MB cảnh báo / 100 MB giới hạn GitHub). Có thể commit trực tiếp hoặc dùng Git LFS / GitHub Release tùy chính sách chủ dự án. |
| **OPTIONAL (Tài liệu dự án & Kiểm toán)** | `docs/system_audit/*.md` (gồm báo cáo này), các file `docs/*.md` & `docs/task04_integration_report.json`, `BAT_DAU_TAI_DAY_VI.md`, `PATCH_NOTES_VI.md`, `TASK36*.md`, `.github/`, `design_reference/traffic_ai_ui.html` | `35` | **`0.35 MB`** | Dung lượng rất nhỏ, nên commit để lưu vết báo cáo & kiến trúc. |
| **MUST EXCLUDE (Tuyệt đối không commit)** | `results/` (`1,416.16 MB`), `.venv/` (`1,071.04 MB`), `reports/` (`655.91 MB` – có 14 file `.db`), `models/**/weights/` & `models/**/epoch*.pt` & `models/**/last.pt` & `yoloB_finetuned_v2.pt` & `yoloC/args.yaml` (`642.93 MB`), `training_results/` (`313.66 MB`), `.venv-cuda/` (`27.20 MB`), `backups/` (`21.43 MB`), `uploads/` (`16.56 MB`), `datasets/` (`16.56 MB`), `.codex_backups/` (`15.86 MB`), `__pycache__/` (`0.43 MB`), `traffic_ai_patch_overlay_20261119.zip` (`0.15 MB`), `data/*.db` (`0.09 MB`), `HUONG_DAN_AP_PATCH.txt`, `docs/test-results/`, `runtime_tmp/`, `.vscode/` | `33,600+` | **`~4,198 MB` (`~4.10 GB`)** | Chứa venv, model epoch dư, DB cá nhân/test, video/ảnh evidence, bản backup và file nén patch cũ. |

**Tổng dung lượng dự kiến của commit sạch:**
- **Phương án 1 (Khuyến nghị — gồm 4 file `best.pt` active + docs):** `117` files ≈ **`23.41 MB`** (không kể báo cáo này thêm ~18 KB).
- **Phương án 2 (Code-only, tách 4 model sang GitHub Release / LFS):** `113` files ≈ **`1.98 MB`**.

> **Lưu ý tuân thủ:** Không thực hiện `git init`, `git add`, `git commit`, hay `git push` trong Task 38 khi chưa có xác nhận chính thức của chủ dự án.

---

## 6. Cloudflare Deployment Readiness

### 6.1. Hiện trạng cấu hình triển khai

- Chưa có tệp cấu hình triển khai nào trong repo: không có `wrangler.toml`, `cloudflared` `config.yml`, `Dockerfile`, `gunicorn`/`waitress`, hay biến môi trường mẫu `.env.example`.
- Trên máy hiện tại chưa cài đặt `cloudflared` và `wrangler`.
- `app.py:L7341-L7343` chỉ chạy Werkzeug development server (`app.run(host="0.0.0.0", port=5000, debug=False)`), không phù hợp trực tiếp cho production.

### 6.2. Khả năng đưa Frontend lên Cloudflare Pages

- Tài nguyên frontend gồm `templates/index.html` (`92,407 B`, tự chứa toàn bộ CSS và JS nội tuyến, **0 CDN bên ngoài**) và `static/demo-illustration.svg` (`1,312 B`).
- **Trở ngại kỹ thuật trực tiếp (KHÔNG thể deploy trực tiếp nguyên bản lên Cloudflare Pages):**
  1. `templates/index.html` có **22 biểu thức Jinja2 SSR** (`data-initial-page="{{ 'admin' if admin_view else 'lookup' }}"`, `{% if staff_authenticated %}`, `{{ url_for('index') }}`, `{{ url_for('admin_dashboard') }}`, `{{ url_for('staff_logout') }}`, `{{ employee_code }}`, `{% if show_admin_login %}`…). Nếu đẩy nguyên file này lên Cloudflare Pages, trình duyệt sẽ hiển thị mã Jinja thô và hỏng toàn bộ trạng thái phân quyền UI.
  2. Toàn bộ lời gọi API và đường dẫn media trong JS đều viết tương đối gốc domain: `/api/violations/search`, `/api/upload`, `/api/jobs/...`, `/api/live-camera/*`, `/api/admin/*`, `/uploads/...`, `/results/...`.
  3. **Điều kiện nếu muốn tách Frontend lên Cloudflare Pages:** Phải tách Jinja2 sang SPA tĩnh (lấy trạng thái phiên qua 1 endpoint `/api/auth/me` mới) **và** dùng Cloudflare Pages Functions / Workers làm reverse proxy cùng domain cho `/api/*`, `/uploads/*`, `/results/*` — **hoặc** cấu hình `API_BASE_URL` kèm CORS + `SameSite=None`.

### 6.3. Phương án kết nối Flask Backend qua Cloudflare Tunnel

- **Phương án khả thi nhất (ít thay đổi kiến trúc nhất):** Dùng **Cloudflare Tunnel (`cloudflared`)** công khai trực tiếp toàn bộ ứng dụng Flask (UI + API cùng 1 custom domain HTTPS, ví dụ `https://traffic.yourdomain.com` → `http://127.0.0.1:5000`). Phương án này giữ nguyên Jinja2 SSR, cùng origin nên không dính lỗi CORS và `SameSite=Lax`.
- **Lưu ý vận hành tiến trình cho Flask Backend:** Do `JOB_STATUS`, `UPLOAD_JOB_CONTEXTS`, `INFERENCE_LOCK`, `LIVE_CAMERA_STREAM` đều lưu trong bộ nhớ tiến trình (`app.py:L155-L163`), khi bọc bằng WSGI server (ví dụ `waitress` trên Windows hoặc `gunicorn` trên Linux) **bắt buộc chạy 1 worker process duy nhất với multi-threading** (`workers=1, threads>=4`) — nếu chạy nhiều worker process sẽ mất trạng thái job và hỏng phiên live camera.

### 6.4. Ma trận kiểm tra kỹ thuật Cloudflare (HTTPS, CORS, Session, Upload lớn, MJPEG, API)

| Hạng mục | Hiện trạng xác minh trong mã nguồn | Tác động khi qua Cloudflare | Mức độ |
|---|---|---|---|
| **HTTPS & Proxy Headers** | Không có `werkzeug.middleware.proxy_fix.ProxyFix`; `SESSION_COOKIE_SECURE` mặc định `False` (`TRAFFIC_AI_COOKIE_SECURE=0` tại `app.py:L153`). | Flask không nhận diện `X-Forwarded-Proto: https` từ Tunnel; cookie thiếu cờ `Secure` khi chạy qua HTTPS. | **Cao (P1)** |
| **Session & Cookie** | `app.secret_key` dùng `secrets.token_hex(32)` ngẫu nhiên nếu không đặt `TRAFFIC_AI_SECRET_KEY` (`app.py:L150`); `SESSION_COOKIE_SAMESITE="Lax"` (`L152`). | Mọi lần restart backend sẽ đăng xuất toàn bộ Admin và mất sở hữu `public_job_ids`. Nếu tách Pages (`*.pages.dev`) ↔ Tunnel (`*.trycloudflare.com`), `SameSite=Lax` **chặn gửi cookie** → login Admin và upload public đều hỏng. | **Nghiêm trọng (P0 cho mô hình tách)** |
| **CORS** | `0` cấu hình CORS (`flask-cors` không cài, không có `Access-Control-Allow-Origin` trong `app.py`). | Mô hình tách origin (Pages ↔ Tunnel) bị trình duyệt chặn mọi `fetch()` API. Mô hình cùng origin qua Tunnel không bị ảnh hưởng. | **Nghiêm trọng (P0 cho mô hình tách)** |
| **Upload Video lớn** | `MAX_CONTENT_LENGTH = 512 MB` (`app.py:L149`); frontend `fetch('/api/upload')` đặt `AbortSignal.timeout(120000)` (`120s`, `index.html:L727`). | **Cloudflare Free & Pro giới hạn HTTP request body tối đa `100 MB`** (trả HTTP `413` trước khi tới Flask) và **timeout phản hồi origin `100s`**. Video > 100 MB sẽ thất bại; cần hạ giới hạn hoặc dùng chunked/direct upload (R2 presigned). | **Cao (P1)** |
| **MJPEG Streaming (`/api/live-camera/stream`)** | Trả `Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")` (`app.py:L6992`), chỉ có `Cache-Control: no-cache` trong từng part, **thiếu header tầng HTTP response** (`Cache-Control: no-store`, `X-Accel-Buffering: no`). | Proxy Cloudflare có thể đệm (buffer) hoặc ngắt kết nối stream kéo dài; trên CPU-only tốc độ khung hình thấp càng dễ chạm idle timeout. Ngoài ra khi Live Camera chạy, `/api/upload` trả `409 Conflict`. | **Cao (P1)** |
| **Đường dẫn API & Media** | 100% đường dẫn tương đối (`/api/*`, `/uploads/*`, `/results/*`) trong `templates/index.html`. | Hoạt động trơn tru nếu cùng origin qua Cloudflare Tunnel; sẽ vỡ hoàn toàn nếu host tĩnh trên Cloudflare Pages mà không có rewrite/proxy hoặc `API_BASE_URL`. | **Cao (P1 cho Pages)** |
| **Hiệu năng CPU-only & Phụ thuộc OS** | Chạy `torch 2.15.0+cpu`; Tesseract & FFmpeg trỏ đường dẫn cục bộ trên máy Windows hiện tại. | Xử lý video dài trên CPU làm hàng đợi job đầy (`MAX_ACTIVE_JOBS`) và dễ timeout người dùng khi công khai internet. | **Trung bình–Cao (P1)** |

---

## 7. Các lỗi và rủi ro còn tồn tại

| Mức độ | Mã | Mô tả vấn đề | Bằng chứng trực tiếp |
|---|---|---|---|
| **P0 (Critical)** | `GIT-01` | `.git` nằm ở thư mục cha `D:/ADMIN/Documents/.git` chứa nhiều tệp cá nhân; chưa có repo Git độc lập trong thư mục dự án, chưa có remote/commit. | `git rev-parse --show-toplevel` → `D:/ADMIN/Documents`; `Test-Path .git` → `False`. |
| **P0 (Critical)** | `GIT-02` | `.gitignore` bỏ sót **`1,336.99 MB` (1,988 files)** gồm 14 file SQLite `.db` trong `reports/`, 24 checkpoint `epoch*.pt` + `last.pt` trong `models/`, `backups/`, `datasets/`, `.zip`. | Đo dung lượng & kiểm tra `.gitignore` (`351 B`). |
| **P0 (Critical)** | `CF-01` | Chưa sẵn sàng triển khai Cloudflare Pages + Tunnel tách biệt: thiếu CORS, `SameSite=Lax` chặn cookie cross-site, và `index.html` có 22 biểu thức Jinja2 SSR. | `app.py:L150-L153`, `templates/index.html:L67-L191`. |
| **P1 (High)** | `SEC-01` | `GET /api/violations` không yêu cầu đăng nhập nhưng trả toàn bộ 8 bản ghi mới nhất gồm 4 bản ghi `UNKNOWN`, 2 bản ghi demo và 1 bản ghi lỗi cũ `30-H89234`. | `app.py:L6820-L6833`; `test_client().get('/api/violations')` → `200`, 8 records. |
| **P1 (High)** | `CF-02` | Thiếu production WSGI server, thiếu `ProxyFix`, chưa đặt `TRAFFIC_AI_SECRET_KEY` và `TRAFFIC_AI_COOKIE_SECURE=1`; `MAX_CONTENT_LENGTH=512MB` xung đột giới hạn `100MB` của Cloudflare Free/Pro. | `app.py:L149-L153`, `L7341-L7343`. |
| **P1 (High)** | `DEP-01` | Lệch phiên bản giữa `requirements.txt` (`opencv-python==4.10.0.84`, `numpy==2.2.0`, thiếu `pillow`) và `.venv` thực tế (`opencv-python 5.0.0.93`, `numpy 2.4.6`, `pillow 13.0.0`); phụ thuộc ngầm vào `imageio_ffmpeg` của Python gốc và `C:\Program Files\Tesseract-OCR\tesseract.exe`. | `pip list` vs `requirements.txt`; `app.py:L184-L199`, `L1783`. |
| **P1 (High)** | `DB-01` | Bảng `camera_zones` có 131 dòng lịch sử của `CAM-01` nhưng **`0` camera có `stop_line_configured=1`** (Live Camera đang fail-closed); bảng `violations` còn tồn dư 1 bản ghi cũ không ảnh (ID 1) và 2 bản ghi demo (ID 2, 97); tồn tại file rỗng `data/traffic_violations.db` (`0 B`). | Truy vấn `mode=ro` trên `data/traffic_evidence.db`. |
| **P2 (Medium)** | `FLOW-01` | Hai nhánh phụ của Admin (`/api/jobs/<id>/confirm-geometry` tại `app.py:L6727` và `POST /` tại `L7304`) vẫn cho phép `persist_events=True` khi `mode="monitoring"` trên video upload — cần làm rõ với chủ dự án liệu có muốn khóa tuyệt đối upload không ghi DB ở cả 2 nhánh này hay giữ lại làm quyền Admin. | `app.py:L6315`, `L6727`, `L7304`. |
| **P2 (Medium)** | `EVD-01` | Ảnh gốc thứ 4 (`original_frame_*.jpg`) ghi bằng `cv2.imwrite()` không atomic và không nằm trong `StagedEvidenceBundle.created_paths`, có thể để lại file mồ côi nếu DB commit thất bại hoặc trùng lặp. | `app.py:L4451-L4459`, `L5448-L5454`; `source/violation_record_service.py:L194-L201`. |
| **P2 (Medium)** | `MOD-01` | File `models/yoloC/args.yaml` nằm cạnh `models/yoloC/best.pt` nhưng thực chất là metadata của đợt train 12/01 (`last.pt`), dễ gây nhầm lẫn khi đối soát checkpoint active ngày 11/11. | So sánh `mtime` & SHA-256 trong `models/yoloC/`. |
| **P2 (Medium)** | `ENV-01` | Thiếu `openh264-2.5.0-win64.dll` (gây log lỗi OpenCV VideoWriter trước khi fallback) và `.venv-cuda` chưa cài `ultralytics` (máy hiện chỉ chạy CPU). | Output hồi quy & kiểm tra `.venv-cuda`. |
| **P3 (Low)** | `TST-01` | 3/378 test bị `SKIP` do thiếu ảnh chẩn đoán tùy chọn trong `uploads/` sau khi dọn ở Task 36B. | Output `scripts/run_regression.py`. |

---

## 8. Kết luận GO / NO-GO cho từng giai đoạn

| Giai đoạn | Quyết định | Điều kiện bắt buộc trước khi chuyển sang GO |
|---|---|---|
| **Giai đoạn 1: Vận hành & Demo Cục bộ (Localhost)** | **GO (CÓ ĐIỀU KIỆN)** | Hệ thống AI 4 model, regression `375/378 PASS (0 FAIL)`, Flask và xuất PDF đã sẵn sàng demo cục bộ. Lưu ý: cần hiệu chỉnh vùng `CAM-01` trên giao diện Admin nếu demo Live Camera. |
| **Giai đoạn 2: Git Commit & Push lên Remote** | **NO-GO** | Phải được chủ dự án xác nhận và hoàn tất trước: (1) Khởi tạo repo Git riêng bên trong `d:\ADMIN\Documents\Giamsatgiaothong` (tách khỏi `D:\ADMIN\Documents\.git`); (2) Bổ sung `.gitignore` chặn `*.db`, `*.sqlite*`, `reports/`, `backups/`, `datasets/`, `models/**/weights/`, `models/**/epoch*.pt`, `models/**/last.pt`, `models/yoloB/yoloB_finetuned_v2.pt`, `models/yoloC/args.yaml`, `*.zip`, `runtime_tmp/`, `.vscode/`, `docs/test-results/`; (3) Đồng bộ `requirements.txt`; (4) Chốt phương án đưa 4 file `best.pt` (`21.42 MB`) trực tiếp hay qua Git LFS; (5) Cấu hình remote & branch `main`. |
| **Giai đoạn 3: Triển khai Cloudflare Tunnel (Full-Stack cùng Origin)** | **NO-GO** | Phải hoàn tất trước: (1) Chạy Flask sau WSGI server 1-worker đa luồng (`waitress`/`gunicorn`); (2) Bật `ProxyFix`, đặt `TRAFFIC_AI_SECRET_KEY` cố định và `TRAFFIC_AI_COOKIE_SECURE=1`; (3) Xử lý giới hạn upload `100 MB` của Cloudflare Free/Pro; (4) Thêm header chống buffer (`Cache-Control: no-store`, `X-Accel-Buffering: no`) cho `/api/live-camera/stream`; (5) Rà soát khóa/giới hạn `GET /api/violations` công khai; (6) Cài đặt & cấu hình `cloudflared`. |
| **Giai đoạn 4: Triển khai Tách Frontend lên Cloudflare Pages + Backend qua Tunnel** | **NO-GO** | Ngoài toàn bộ điều kiện ở Giai đoạn 3, bắt buộc tái cấu trúc kiến trúc frontend: (1) Gỡ 22 biểu thức Jinja2 SSR trong `templates/index.html` sang SPA tĩnh dùng API bootstrap phiên; (2) Chọn 1 trong 2 phương án kết nối: dùng Cloudflare Pages Functions/Workers proxy cùng domain (khuyến nghị), **hoặc** bổ sung CORS chuẩn + `SESSION_COOKIE_SAMESITE="None"` + `Secure=True`. |
