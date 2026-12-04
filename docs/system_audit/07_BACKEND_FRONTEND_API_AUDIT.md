# 07 – BACKEND, FRONTEND & API FORENSIC AUDIT

## 1. Toàn bộ 30 Flask Routes & 4 CLI Commands thực tế trong `app.py`

### 1.1. Web Pages & Static/Media Serving

| Route | Method | Quyền | Input | Output | Chức năng thực tế | Trạng thái | Line |
|---|---|---|---|---|---|---|---|
| `/` | `GET`, `POST` | Public (`GET`), Admin (`POST`) | Query/form upload (`POST`) | HTML `templates/index.html` | Trang công khai (Tra cứu, Nhận diện AI, Camera công cộng, Hướng dẫn) | **VERIFIED** | `app.py:L7247` |
| `/admin` | `GET` | Admin session | Session cookie | HTML chế độ Admin (hoặc redirect `/?admin_login=required`) | Dashboard quản trị Hồ sơ vi phạm & Camera giao thông | **VERIFIED** | `app.py:L7232` |
| `/uploads/<path:filename>` | `GET` | Admin hoặc session sở hữu job | `filename` | File media (hỗ trợ HTTP Range) | Phục vụ file upload (chặn path traversal & RBAC khách) | **VERIFIED** | `app.py:L6357` |
| `/results/<path:filename>` | `GET` | Public/Admin (theo phạm vi) | `filename`, `?download=1` | File MP4/JPG (hỗ trợ Range & tải xuống) | Phục vụ video/ảnh kết quả và ảnh bằng chứng | **VERIFIED** | `app.py:L6370` |
| `/favicon.ico` | `GET` | Public | — | `204 No Content` | Tránh log lỗi 404 favicon | **VERIFIED** | `app.py:L7242` |

### 1.2. Authentication & Session

| Route | Method | Quyền | Input | Output | Chức năng thực tế | Trạng thái | Line |
|---|---|---|---|---|---|---|---|
| `/api/login` | `POST` | Public | Form `employeeCode`, `password` | `302` redirect `/admin` hoặc `/?auth_error=1` | Xác thực tài khoản bảng `admin_accounts` bằng `check_password_hash`, lưu Flask session | **VERIFIED** | `app.py:L6435` |
| `/api/logout` | `GET` | Any | Session cookie | `302` redirect `/` | Xóa session Admin | **VERIFIED** | `app.py:L6457` |

### 1.3. AI Upload, Job Polling, Geometry Review & OCR Test

| Route | Method | Quyền | Input | Output | Chức năng thực tế | Trạng thái | Line |
|---|---|---|---|---|---|---|---|
| `/api/upload` | `POST` | Public & Admin | Multipart `source_file`, `conf_a`, `conf_b`, `imgsz_a`, `imgsz_b`, `mode`, `camera_id` | JSON `{job_id, status}` | Tiếp nhận ảnh/video, kiểm tra dung lượng (≤512MB) & thời lượng, chạy nền phân tích AI (`persist_events=False`) | **VERIFIED** | `app.py:L6469` |
| `/api/jobs/<job_id>` | `GET` | Admin hoặc session sở hữu job | `job_id` | JSON tiến độ, URL kết quả, `stats`, `geometry_review` | Theo dõi tiến độ & nhận kết quả phân tích AI | **VERIFIED** | `app.py:L6611` |
| `/api/jobs/<job_id>/confirm-geometry` (alias `/geometry/confirm`) | `POST` | Admin hoặc session sở hữu job | JSON `stop_line`, `signal_roi`, `allowed_direction`, `lane_roi` | JSON `{ok, job_id, decision_state, geometry_confirmation}` | Xác nhận/hiệu chỉnh hình học upload và chạy lại video từ frame 0 | **VERIFIED** | `app.py:L6634-L6635` |
| `/api/jobs/<job_id>/cancel-geometry` | `POST` | Admin | `job_id` | JSON `{ok, status:"cancelled"}` | Hủy job chờ xác nhận hình học | **VERIFIED** | `app.py:L6780` |
| `/api/plate-ocr-test` | `POST` | Admin | Multipart ảnh biển số | JSON kết quả YOLO-C + OCR | Kiểm thử trực tiếp YOLO-C & Tesseract OCR | **VERIFIED** | `app.py:L6553` |

### 1.4. Violation Lookup & Public API

| Route | Method | Quyền | Input | Output | Chức năng thực tế | Trạng thái | Line |
|---|---|---|---|---|---|---|---|
| `/api/violations/search` | `GET` | Public & Admin (khác mức trường trả về) | `?plate=...&vehicle_type=...` | JSON `{violations, real, simulated}` | Tra cứu vi phạm chuẩn hóa biển số & loại xe (gồm `pending` & `verified`, ẩn `rejected`; redact trường nội bộ cho Customer) | **VERIFIED** | `app.py:L6800` |
| `/api/violations` | `GET`, `POST` | Public (`GET`), Admin (`POST`) | `GET`: none; `POST`: JSON record | JSON danh sách mới nhất (`GET`) / bản ghi đã lưu (`POST`) | Xem danh sách công khai hoặc tạo hồ sơ vi phạm qua API Admin | **VERIFIED** | `app.py:L6820` |

### 1.5. Camera Zone Configuration & Live Camera Control

| Route | Method | Quyền | Input | Output | Chức năng thực tế | Trạng thái | Line |
|---|---|---|---|---|---|---|---|
| `/api/camera-zones` | `GET`, `POST` | Admin | JSON cấu hình camera (`POST`) | JSON danh sách / cấu hình đã lưu | Liệt kê hoặc lưu cấu hình vùng camera | **VERIFIED** | `app.py:L6836` |
| `/api/camera-zones/<camera_id>` | `GET`, `POST`, `PUT`, `DELETE` | Admin | `camera_id`, JSON ROI/stop-line/signal/lane/direction | JSON cấu hình camera | CRUD cấu hình vùng giám sát riêng theo `camera_id` | **VERIFIED** | `app.py:L6856` |
| `/api/live-camera/reload` | `POST` | Admin | JSON `{camera_id}` | JSON trạng thái nạp nóng | Nạp lại cấu hình vùng cho live camera đang chạy mà không crash | **VERIFIED** | `app.py:L6893` |
| `/api/live-camera/start` | `POST` | Admin | JSON `{camera_id, source_type, rtsp_url}` | JSON trạng thái stream | Khởi động giám sát webcam/RTSP | **CONFIG_DEPENDENT** | `app.py:L6909` |
| `/api/live-camera/stop` | `POST` | Admin | — | JSON `{ok: true}` | Dừng luồng camera trực tiếp | **VERIFIED** | `app.py:L6949` |
| `/api/live-camera/status` | `GET` | Admin | — | JSON FPS, trạng thái chạy, camera đang bật | Theo dõi tình trạng live camera | **VERIFIED** | `app.py:L6967` |
| `/api/live-camera/stream` | `GET` | Admin | — | `multipart/x-mixed-replace` MJPEG stream | Luồng hình ảnh realtime đã chú thích AI | **CONFIG_DEPENDENT** | `app.py:L6975` |

### 1.6. Admin Violation Management & Reporting

| Route | Method | Quyền | Input | Output | Chức năng thực tế | Trạng thái | Line |
|---|---|---|---|---|---|---|---|
| `/api/admin/overview` | `GET` | Admin | — | JSON `{overview: {total, pending, verified, demo, ...}}` | Thống kê số lượng hồ sơ dashboard Admin | **VERIFIED** | `app.py:L6995` |
| `/api/admin/violations` | `GET` | Admin | Query `camera_id`, `plate`, `status`, `start_time`, `end_time`, `include_demo` | JSON danh sách hồ sơ đầy đủ | Lọc và liệt kê toàn bộ hồ sơ vi phạm | **VERIFIED** | `app.py:L7002` |
| `/api/admin/violations/<id>` | `GET` | Admin | `violation_id` | JSON chi tiết hồ sơ + kiểm tra tệp bằng chứng | Xem chi tiết hồ sơ & mở modal chi tiết | **VERIFIED** | `app.py:L7030` |
| `/api/admin/violations/<id>/evidence` | `GET` | Admin | `violation_id` | JSON danh sách 4 đường dẫn bằng chứng + trạng thái tồn tại | Kiểm tra bằng chứng của 1 hồ sơ | **VERIFIED** | `app.py:L7040` |
| `/api/admin/violations/<id>/report.pdf` | `GET` | Admin | `violation_id` | `application/pdf` (biên bản A4 tiếng Việt nhúng 4 ảnh) | Xuất biên bản dự thảo PDF bằng Pillow | **VERIFIED** | `app.py:L7179` |
| `/api/admin/violations/reconcile` | `POST` | Admin | JSON `{cleanup_tmp_files}` | JSON kết quả đối soát | Đối soát bản ghi DB với tệp ảnh bằng chứng | **VERIFIED** | `app.py:L7194` |
| `/api/admin/violations/<id>/review` | `POST` | Admin | JSON `{status: "verified"|"rejected"|"processed"}` | JSON `{ok, status, updated_at}` | Xác minh / từ chối / xử lý hồ sơ thật (chặn xác minh hồ sơ demo) | **VERIFIED** | `app.py:L7204` |
| `/api/admin/violations/<id>` | `DELETE` | Admin | `violation_id` | JSON `{ok, deleted_files}` | Xóa hồ sơ và file bằng chứng liên quan | **VERIFIED** | `app.py:L7221` |

### 1.7. Flask CLI Commands
- `flask --app app admin-create --username <name>` (`app.py:L507`) — Tạo tài khoản Admin cục bộ (hash mật khẩu Werkzeug, không plaintext).
- `flask --app app admin-reset --username <name>` (`app.py:L521`) — Sao lưu DB và đổi mật khẩu Admin.
- `flask --app app demo-seed` (`app.py:L551`) & `demo-clear` (`app.py:L560`) — Tạo/xóa 2 bản ghi mô phỏng (`test_only=1`).

---

## 2. Kiểm toán Frontend (`templates/index.html` — 917 dòng)

| Thành phần giao diện | Vai trò & hành vi thực tế | Trạng thái |
|---|---|---|
| Tab `#lookup` (`Tra cứu vi phạm`) | Chọn loại xe (`all/car/motorcycle`), nhập biển số, gọi `GET /api/violations/search`, hiển thị thẻ hồ sơ, trạng thái tiếng Việt (`Chờ xác minh / Đã xác minh`), ảnh bằng chứng. Admin có thêm nút `Xem chi tiết hồ sơ`. | **VERIFIED** |
| Nút `#payButton` & `#feedbackButton` | `#payButton` luôn bị khóa (`disabled=true`, chỉ là nút giữ chỗ chuyển hướng `dichvucong.gov.vn`); `#feedbackButton` chỉ mở hộp thoại thông báo chưa hỗ trợ kháng nghị trực tuyến. | **NOT_IMPLEMENTED** (placeholder UI) |
| Tab `#analysis` (`Nhận diện AI`) | Upload ảnh/video qua `POST /api/upload`, poll `GET /api/jobs/<id>`, thanh tiến độ, phát song song video đầu vào/đầu ra + fullscreen, nút tải kết quả, khung Geometry Review Canvas (chỉnh stop-line & signal ROI), bảng kết quả sự kiện + modal xem 4 ảnh bằng chứng. Admin có checkbox `Hiển thị kết quả phân tích AI` (debug overlay). | **VERIFIED** |
| Tab `#cameras` (`Camera giao thông` / `Camera công cộng`) | Bản Public hiển thị thông báo rỗng chỉ đọc (`#publicCameraEmpty`). Bản Admin có nút chọn Webcam/RTSP, Start/Stop, luồng MJPEG `#livePreview`, và công cụ Canvas vẽ 5 vùng (`stop_line`, `signal_roi`, `vehicle_detection_roi`, `lane_roi`, `direction_vector`) + Lưu/Tải cấu hình theo `camera_id`. | **VERIFIED** (UI/API), **CONFIG_DEPENDENT** (RTSP thực địa) |
| Tab `#admin` (`Hồ sơ vi phạm` — chỉ Admin) | 4 thẻ thống kê (`Vi phạm thực tế`, `Chờ xác minh`, `Đã xác minh`, `Hồ sơ mô phỏng`), bảng danh sách hồ sơ kèm ảnh thu nhỏ, nút `Xem chi tiết` (modal 4 ảnh + nút `Xuất biên bản PDF`, **đã xóa `Corridor / Track`**), nút `Xác minh`, `Từ chối`, `Xóa`. | **VERIFIED** |
| Tab `#guide` (`Hướng dẫn`) | 3 thẻ hướng dẫn tĩnh. | **VERIFIED** |
| Modal đăng nhập Admin (`#authBody`) | Mở từ nút chân trang `Cổng xác thực cán bộ nghiệp vụ` hoặc khi truy cập `/admin` chưa đăng nhập; gửi `POST /api/login`. | **VERIFIED** |
