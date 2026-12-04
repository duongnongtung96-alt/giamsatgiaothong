# TASK 36 — BÁO CÁO SỬA LỖI NGHIỆP VỤ TRA CỨU, TÁCH PHÂN TÍCH AI KHỎI HỒ SƠ CHÍNH THỨC & ĐƠN GIẢN HÓA CHI TIẾT HỒ SƠ

**Ngày hoàn thành:** 2026-11-29  
**Phiên bản cơ sở:** `v1.0.0-final-freeze` (Hybrid YOLO11n + CBAM)  
**Trạng thái tổng thể:** **PASS** (378/378 unit/integration tests PASS; live HTTP API + live Chrome browser verification PASS; 4/4 checkpoint AI không thay đổi).

---

## 1. Tóm tắt 3 vấn đề đã khắc phục

| Hạng mục | Mức độ | Nguyên nhân gốc | Giải pháp đã áp dụng | Kết quả |
| --- | --- | --- | --- | --- |
| 1. Tra cứu vi phạm không tìm thấy `12H-019.21` | **P0** | `_public_visibility_sql()` trong `app.py` và `publicRecordAllowed()` trong `templates/index.html` lọc bỏ toàn bộ hồ sơ thật đang ở trạng thái `pending` (chỉ trả về `verified`). | Mở phạm vi truy vấn cho toàn bộ hồ sơ hợp lệ không bị từ chối (`pending`, `verified`, ...), chuẩn hóa biển số nhất quán (`12H-019.21`, `12h01921`, `12H 019.21`), ánh xạ loại xe VN/EN (`car/ô tô`, `motorcycle/xe máy`, `bus/xe buýt`, `truck/xe tải`), giữ nguyên RBAC (Customer chỉ nhận trường công khai; Admin nhận đủ chi tiết và mở được modal chi tiết). | **PASS** (Live API & Live Chrome tìm thấy `id=82`, `12H-019.21`) |
| 2. Trang Nhận diện AI tự động ghi vào bảng Hồ sơ vi phạm | **P0** | Dòng `persist_events=(owner_scope == "admin" and context.is_violation_ready)` trong `process_uploaded_file()` (`app.py`) khiến mỗi lần Admin upload video ở tab Nhận diện AI tự động chèn thêm bản ghi chính thức vào `data/traffic_evidence.db`, gây trùng lặp (`id=91..95`). | Đặt cứng `persist_events=False` trong `process_uploaded_file()` cho toàn bộ manual upload (`source_mode="upload"`, cả Admin lẫn Customer). Giữ nguyên hoàn toàn luồng ghi hồ sơ chính thức từ `LiveCameraRuntimeManager` (`camera://...`, ByteTrack + dedup). | **PASS** (Upload lặp lại nhiều lần không tăng số dòng SQLite) |
| 3. Loại bỏ thông tin kỹ thuật `Corridor / Track` khỏi UI | **P2** | Modal chi tiết (`openViolationDetailFromEvent` và `openViolationDetailModal`) trong `templates/index.html` hiển thị dòng `Corridor / Track: ... / Track ...`. | Xóa hoàn toàn dòng `Corridor / Track` và fallback `'Track ...'` khỏi giao diện hồ sơ người dùng. Kiểm tra `_render_violation_report_pdf()` xác nhận biên bản PDF không in `Corridor`/`Track`. Giữ nguyên 100% logic backend `corridor_id`, `track_id`, ByteTrack và Enforcement Corridor. | **PASS** (HTML & PDF sạch `Corridor / Track`; backend giữ nguyên) |

---

## 2. Chi tiết thay đổi mã nguồn

1. **`app.py`**:
   - `_public_visibility_sql()`: Cho phép truy vấn hồ sơ thật hợp lệ không thuộc nhóm bị từ chối/xóa (`NOT IN ('rejected', 'deleted', 'cancelled', 'từ chối', 'tu choi')`), bao gồm cả `pending` và `verified`, cùng bản ghi mô phỏng `test_only = 1`.
   - `_normalize_lookup_vehicle_filter()` & `_compact_plate_key()` & `get_violations_for_plate()`: Hỗ trợ chuẩn hóa biển số chính xác không fuzzy (chữ hoa, bỏ khoảng trắng/dấu gạch/dấu chấm, tối thiểu 6 ký tự, không khớp `UNKNOWN`), ánh xạ đầy đủ loại phương tiện (`car/ô tô`, `truck/xe tải`, `bus/xe buýt`, `motorcycle/motorbike/xe máy`), tách quyền trả trường `public=not include_admin_fields`.
   - `violation_search()` (`/api/violations/search`): Truyền `include_admin_fields=admin_is_authenticated()` để đảm bảo Customer chỉ nhận trường công khai đã ẩn `metadata`/`source_path`/`track_id`, còn Admin nhận đầy đủ thông tin.
   - `process_uploaded_file()`: Thay `persist_events=(owner_scope == "admin" and context.is_violation_ready)` bằng `persist_events=False` — ngăn tuyệt đối mọi upload thủ công ở trang Nhận diện AI tự động tạo hồ sơ chính thức.

2. **`templates/index.html`**:
   - Cập nhật `publicRecordAllowed()` cho phép hiển thị hồ sơ hợp lệ ở trạng thái `pending` và `verified` (chặn `rejected`/`deleted`/`cancelled`).
   - Thêm `labelViolationStatus()` hiển thị nhãn tiếng Việt rõ ràng (`Chờ xác minh`, `Đã xác minh`, `Đã từ chối`).
   - Trong `renderRecord()`: Với phiên Admin (`adminView`), bổ sung nút `Xem chi tiết hồ sơ` để mở modal chi tiết; Customer không có bất kỳ nút quản trị nào.
   - Cập nhật mô tả tab `Nhận diện AI` của Admin nêu rõ chế độ phân tích không tự động tạo hồ sơ vi phạm chính thức.
   - Xóa dòng `Corridor / Track` trong `openViolationDetailFromEvent()` và `openViolationDetailModal()`, đồng thời bỏ fallback `'Track ' + ev.track_id`.

---

## 3. Kiểm toán & làm sạch dữ liệu `data/traffic_evidence.db`

### 3.1. Phân loại toàn bộ 12 bản ghi trước khi dọn dẹp

| ID | Biển số | Loại xe | Trạng thái | Nguồn | Phân loại & Hành động |
| --- | --- | --- | --- | --- | --- |
| `1` | `30-H89234` | `car` | `pending` | `None` (2026-11-12) | `REVIEW_REQUIRED` — Không rõ nguồn gốc -> **GIỮ NGUYÊN** |
| `2` | `30H-892.34` | `car` | `test_pending` | Demo seed (`test_only=1`) | Bản ghi mô phỏng -> **GIỮ NGUYÊN** |
| `82` | `12H-019.21` | `car` | `pending` | `uploads/da469677..._Clip-12H-019.21-Vuot.mp4` | Hồ sơ đối chứng tra cứu `12H-019.21` -> **GIỮ NGUYÊN** |
| `83` | `UNKNOWN` | `car` | `pending` | `uploads/8349d053..._388.mp4` | **BẮT BUỘC GIỮ NGUYÊN** (SHA-256: `562e6a4253a8b7a9...`) |
| `84` | `UNKNOWN` | `car` | `pending` | `uploads/57568823..._398.mp4` | **BẮT BUỘC GIỮ NGUYÊN** (SHA-256: `056955db85fb477c...`) |
| `85` | `UNKNOWN` | `car` | `pending` | `uploads/198818e3..._410.mp4` | **BẮT BUỘC GIỮ NGUYÊN** (SHA-256: `c18aacc509a2118b...`) |
| `86` | `UNKNOWN` | `car` | `pending` | `uploads/1d4faf8e..._428.mp4` | **BẮT BUỘC GIỮ NGUYÊN** (SHA-256: `b658220346fb2122...`) |
| `91` | `UNKNOWN` | `car` | `pending` | `uploads/bf723128..._388.mp4` | Bản trùng manual upload của `83` -> **ĐÃ XÓA (transaction)** |
| `92` | `UNKNOWN` | `car` | `pending` | `uploads/f62a6df0..._410.mp4` | Bản trùng manual upload của `85` -> **ĐÃ XÓA (transaction)** |
| `93` | `UNKNOWN` | `car` | `pending` | `uploads/b7379661..._398.mp4` | Bản trùng manual upload của `84` -> **ĐÃ XÓA (transaction)** |
| `94` | `UNKNOWN` | `car` | `pending` | `uploads/c496416a..._428.mp4` | Bản trùng manual upload của `86` -> **ĐÃ XÓA (transaction)** |
| `95` | `12H-019.21` | `car` | `pending` | `uploads/07bc814d..._Clip-12H-019.21-Vuot.mp4` | Bản trùng manual upload của `82` -> **ĐÃ XÓA (transaction)** |

### 3.2. Xác nhận bảo toàn sau transaction

- Thực thi xóa 5 dòng trùng lặp (`id IN (91, 92, 93, 94, 95)`) trong giao dịch nguyên tử SQLite `BEGIN ... COMMIT` (kiểm tra trước không có khóa ngoại ràng buộc từ bảng khác).
- Đối chiếu SHA-256 toàn bộ cột của 4 bản ghi `id=83, 84, 85, 86` trước và sau xóa: **`PROTECTED_PRESERVED_EXACT: True`** (giữ nguyên 100% byte-for-byte).
- Khi khởi động lại Flask server, `initialize_evidence_db()` tự động đồng bộ thêm bản ghi mô phỏng mặc định `id=97` (`29D1-567.89`, `test_only=1`, `DEMO-29D1-56789`). Tổng hiện tại: 8 dòng (`1, 2, 82, 83, 84, 85, 86, 97`).

---

## 4. Xác minh tự động (Unit & Integration Regression)

- Cập nhật 3 bài test cho phù hợp quy tắc nghiệp vụ Task 36:
  - `tests/test_admin_features.py` (`test_public_lookup_exposes_pending_and_verified_hides_rejected_and_exposes_demo_illustration`)
  - `tests/test_task33f_visual_reconciliation.py` (`test_admin_auto_confirmed_upload_persists_while_public_never_persists` -> cả `admin` và `public` manual upload đều `persist_events=False`)
  - `tests/test_task11a_violation_evidence_backend.py` (`test_12_13_authorization_filtering_and_status_lifecycle`)
- Bổ sung bộ test chuyên biệt `tests/test_task36_business_flow.py` (3 nhóm test: tra cứu chuẩn hóa + RBAC cho Customer/Admin, upload AI lặp lại không ghi DB, UI & PDF không chứa `Corridor / Track`).
- Kết quả chạy toàn bộ bộ kiểm thử `python -m unittest discover -s tests -p "test_*.py"`:
  - **378/378 PASS** (0 failures, 0 errors, 0 skipped, thời gian `29.914s`).

---

## 5. Xác minh thực tế trên Server sống & Trình duyệt Chrome

### 5.1. Live HTTP API (`http://127.0.0.1:5000`)

| Endpoint & Tham số | HTTP Status | Kết quả thực tế | Đánh giá |
| --- | --- | --- | --- |
| `GET /api/violations/search?plate=12H-019.21&vehicle_type=car` | 200 | `real_ids=[82]`, `metadata={}` (ẩn nội bộ) | **PASS** |
| `GET /api/violations/search?plate=12h01921&vehicle_type=car` | 200 | `real_ids=[82]` | **PASS** |
| `GET /api/violations/search?plate=12H%20019.21&vehicle_type=all` | 200 | `real_ids=[82]` | **PASS** |
| `GET /api/violations/search?plate=12H-019.21&vehicle_type=motorcycle` | 200 | `real_ids=[]` (không khớp sai loại xe) | **PASS** |
| `GET /api/violations/search?plate=99Z-999.99&vehicle_type=car` | 200 | `real_ids=[]` (không fuzzy match) | **PASS** |
| `GET /` (HTML công khai) | 200 | Không chứa chuỗi `Corridor / Track` | **PASS** |

### 5.2. Live Chrome Browser (`http://127.0.0.1:5000/`)

- **Tra cứu `Ô tô` + `12H-019.21`:** Hiển thị đầy đủ thẻ hồ sơ `12H-019.21`, `Mã bản ghi: 82`, `Ô tô`, `Trạng thái: Chờ xác minh`, `Video 00:00:06.090`, `Ngã ba Lê Lợi - Võ Thị Sáu`. Không có nút thao tác Admin, không có chữ `Corridor` hay `Track`.
- **Tra cứu chuẩn hóa `Ô tô` + `12h01921`:** Trả đúng hồ sơ `12H-019.21` (`Mã bản ghi: 82`).
- **Tra cứu sai loại xe `Xe máy` + `12H-019.21`:** Hiển thị trạng thái không tìm thấy (`Chưa phát hiện vi phạm`).
- **Tab `Nhận diện AI`:** Tải sạch, 0 lỗi console, 0 lỗi network.
- **Đường dẫn `/admin`:** Chuyển hướng sang `/?admin_login=required` và mở modal `"Xác thực cán bộ nghiệp vụ"` đúng cơ chế RBAC sau khi khởi động lại server.
- **Lỗi Console / Network:** 0 lỗi.

---

## 6. Xác nhận không thay đổi mô hình AI & kiến trúc đóng băng

| Checkpoint | SHA-256 (16 ký tự đầu) | So với `v1.0.0-final-freeze` |
| --- | --- | --- |
| `models/yoloA/best.pt` | `576CABAF4DCC3DB5` | Khớp 100% (không đổi) |
| `models/yoloB/best.pt` | `E1A3490112B73544` | Khớp 100% (không đổi) |
| `models/yoloC/best.pt` | `41652FC8A0C83E67` | Khớp 100% (không đổi) |
| `models/yoloD/best.pt` | `68575DF006A5D0A6` | Khớp 100% (không đổi) |
