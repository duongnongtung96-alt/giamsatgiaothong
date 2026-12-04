# 20 – BÁO CÁO NGHIỆM THU BẢO MẬT PUBLIC API TRƯỚC KHI PHÁT HÀNH CLOUDFLARE (TASK 44)

**Ngày nghiệm thu:** 2026-12-04  
**Phạm vi:** Tăng cường bảo mật API công khai, giới hạn upload `100 MB`, rate-limit theo IP cho khách và cấu hình session/ProxyFix trước khi công khai qua Cloudflare Tunnel.  
**Trạng thái tổng thể:** **PASS — ĐỦ ĐIỀU KIỆN BẢO MẬT ĐỂ CHUẨN BỊ MỞ CLOUDFLARE TUNNEL**

---

## 1. Bảng so sánh Trước và Sau khi tăng cường bảo mật

| Hạng mục / Endpoint | Trước Task 44 | Sau Task 44 | Trạng thái |
|---|---|---|---|
| **`GET /api/violations`** | Khách chưa đăng nhập nhận `200 OK` kèm toàn bộ `6` bản ghi mới nhất (gồm `4` bản ghi `UNKNOWN` và metadata). | Khách chưa đăng nhập bị từ chối **`403 Forbidden`**; chỉ Admin đã xác thực mới nhận `200 OK` với danh sách đầy đủ. | **PASS** |
| **`GET /api/violations/search` (`plate` rỗng / khoảng trắng)** | Trả `200 OK` kèm toàn bộ `6` bản ghi mới nhất (gồm `4` bản ghi `UNKNOWN`). | Không truy vấn DB; trả `200 OK` với `violations: []`, `real: []`, `simulated: []` và `message: "Vui lòng nhập biển kiểm soát để tra cứu."`. | **PASS** |
| **`GET /api/violations/search?plate=<hợp lệ>`** | Trả kèm các trường nội bộ `confidence`, `camera_id`, `crossing_timestamp_seconds`, `confirmation_timestamp_seconds`, `track_id`, `session_id`, `frame_index`. | Giữ nguyên tra cứu chuẩn hóa biển số Việt Nam + lọc loại xe; khách chỉ nhận các trường công khai tối thiểu qua `_public_lookup_projection()` (`id`, `plate`, `vehicle_type`, `location`, `violation_time`, `source_timestamp_seconds`, `reason`, `light_state`, `status`, `test_only`, `demo_event_code`, `demo_illustration_url`, `metadata: {}`, `evidence_path: None`, `source_path: None`) — **loại bỏ hoàn toàn metadata nội bộ**. | **PASS** |
| **`POST /api/upload` — Giới hạn dung lượng** | `MAX_CONTENT_LENGTH = 512 MB` (xung đột giới hạn `100 MB` của Cloudflare Free/Pro). | Hạ xuống **`100 MB`** (`TRAFFIC_AI_MAX_UPLOAD_MB=100`, đồng bộ cả Flask và Waitress `max_request_body_size`); file vượt quá trả **`413`** với thông báo `"Tệp vượt quá giới hạn tải lên 100 MB."`. | **PASS** |
| **`POST /api/upload` — Rate limit cho khách** | Không có rate limit theo IP. | Áp dụng sliding-window rate limit theo IP khách (`CF-Connecting-IP` → fallback `remote_addr`), mặc định **`5` yêu cầu / `60` giây** (cấu hình được qua env); vượt ngưỡng trả **`429 Too Many Requests`** + header `Retry-After` + thông báo tiếng Việt. Admin đã xác thực được miễn trừ để vận hành/demo. | **PASS** |
| **Cấu hình Production Secret / Cookie / ProxyFix** | Chưa kiểm chứng đồng bộ `ProxyFix` + cookie bảo mật. | `TRAFFIC_AI_SECRET_KEY` đọc từ env (không hardcode, không ghi log); `SESSION_COOKIE_HTTPONLY=True`, `SESSION_COOKIE_SAMESITE="Lax"`, `SESSION_COOKIE_SECURE` bật khi `TRAFFIC_AI_COOKIE_SECURE=1`; `wsgi_server.py` bọc `ProxyFix(x_for=1, x_proto=1, x_host=1, x_prefix=1)`. | **PASS** |

---

## 2. Danh sách file đã thay đổi

- `app.py`:
  - Đặt `MAX_UPLOAD_MB = int(os.environ.get("TRAFFIC_AI_MAX_UPLOAD_MB", "100"))` và `MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024`; cập nhật handler `413` (`RequestEntityTooLarge`).
  - Thêm bộ đếm rate-limit an toàn luồng `_check_public_upload_rate_limit()` và `_public_upload_client_key()` cho khách gọi `POST /api/upload` (sau kiểm tra quyền `mode="monitoring"`).
  - Thêm `_public_lookup_projection()` và khóa nhánh `plate` rỗng trên `GET /api/violations/search`.
  - Bắt buộc `admin_is_authenticated()` cho `GET /api/violations`.
- `tests/test_task44_public_api_security.py`: Bộ kiểm thử chuyên biệt `6` test case cho toàn bộ yêu cầu bảo mật Task 44.
- `tests/test_task11a_violation_evidence_backend.py`, `tests/test_task36_business_flow.py`, `tests/test_video_delivery.py`, `tests/test_admin_features.py`: Cập nhật các assertion cũ khớp với chính sách mới (`403` cho guest trên `GET /api/violations`, `100 MB` trên `413`, loại bỏ `track_id` khỏi payload công khai, và cô lập quota rate-limit cho test vòng lặp 12 upload).

**Phạm vi giữ nguyên không thay đổi:**
- Không sửa YOLO-A/B/C/D, CBAM, OCR, ByteTrack, CrossingGate, ViolationEngine.
- Không thay đổi schema SQLite và không xóa hồ sơ/ảnh minh chứng (`data/traffic_evidence.db` giữ nguyên SHA-256).
- Chưa commit/push GitHub và chưa mở Cloudflare Tunnel công khai.

---

## 3. Kết quả kiểm thử bắt buộc & Regression

### 3.1. Ma trận kiểm thử bảo mật (`tests/test_task44_public_api_security.py` + `tests/test_admin_features.py` + `tests/test_task39_webcam_live_camera.py`)

| Hạng mục kiểm thử | Kết quả |
|---|---|
| Guest gọi `GET /api/violations` → `403 Forbidden` | **PASS** |
| Admin gọi `GET /api/violations` → `200 OK` (đầy đủ hồ sơ) | **PASS** |
| `GET /api/violations/search` với `plate` rỗng / khoảng trắng → `200`, `[]` + thông báo | **PASS** |
| `GET /api/violations/search?plate=12H-019.21` → trả đúng bản ghi, ẩn toàn bộ `confidence`, `camera_id`, `track_id`, `session_id`, `frame_index`, `crossing_timestamp_seconds`, `raw_metadata` | **PASS** |
| `GET /api/violations/search?plate=UNKNOWN` → `200`, `[]` | **PASS** |
| Upload hợp lệ dưới `100 MB` → hoạt động bình thường | **PASS** |
| Upload vượt giới hạn → `413` kèm thông báo `100 MB` | **PASS** |
| Rate limit khách theo `CF-Connecting-IP` → `429` + `Retry-After`; IP khác không bị ảnh hưởng; Admin miễn trừ | **PASS** |
| Đăng nhập Admin, logout, PDF export, Live Camera, ProxyFix & Secure Cookie | **PASS** |

### 3.2. Toàn bộ Regression Suite (`scripts/run_regression.py`)

| Chỉ số | Kết quả thực tế |
|---|---|
| Tổng số test thu thập | `390` |
| Tests run | `390` |
| **PASS** | **`387`** |
| **FAIL** | **`0`** |
| **ERROR** | **`0`** |
| **SKIP** | **`3`** (3 test ảnh chẩn đoán tùy chọn từ Task 36B) |
| Thời gian chạy | `40.686s` |
| Exit code | `0` |
| Toàn vẹn `data/traffic_evidence.db` | **UNCHANGED = True** (`FE0663754A36E5C8D1F35E14BF4669459F015F8EB4C62354425045D41CCF1E42`) |

---

## 4. Kết luận

**PASS** — Toàn bộ 4 rủi ro bảo mật API công khai từ Task 43 đã được khắc phục triệt để và xác minh qua `387/390 PASS (0 FAIL, 0 ERROR)`. Hệ thống đã sẵn sàng cho bước cuối cùng khi chủ dự án quyết định đăng nhập Cloudflare và kích hoạt Named Tunnel `giamsatgiaothong` (nhớ đặt `TRAFFIC_AI_SECRET_KEY` cố định và `TRAFFIC_AI_COOKIE_SECURE=1` khi chạy `wsgi_server.py`).
