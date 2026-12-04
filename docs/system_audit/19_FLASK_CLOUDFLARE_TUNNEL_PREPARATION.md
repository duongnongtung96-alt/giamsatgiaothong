# 19 – FLASK PRODUCTION (WAITRESS) & CLOUDFLARE TUNNEL PREPARATION (TASK 43)

**Ngày thực hiện:** 2026-12-04  
**Kiến trúc đích:** `Cloudflare → Cloudflare Tunnel (cloudflared) → Waitress (127.0.0.1:5000) → Flask → YOLO-A/B/C/D → SQLite`  
**Thư mục dự án:** `D:\ADMIN\Documents\Giamsatgiaothong`  
**Trạng thái tổng thể:** **READY FOR LOCAL PRODUCTION (WAITRESS + CLOUDFLARED INSTALLED) — CHƯA CÔNG KHAI TUNNEL (CHỜ XÁC NHẬN BẢO MẬT & ĐĂNG NHẬP CLOUDFLARE)**

---

## 1. Kiểm tra môi trường Python & Runtime

| Hạng mục | Giá trị xác minh thực tế |
|---|---|
| Virtual Environment | `D:\ADMIN\Documents\Giamsatgiaothong\.venv` (`Python 3.11.9`) |
| Flask / Werkzeug | `Flask 3.1.3` / `Werkzeug 3.1.9` |
| Waitress WSGI | **`waitress 3.0.2`** (đã cài mới trong `.venv`) |
| PyTorch / Ultralytics | `torch 2.15.0+cpu` (`cuda=False`), `ultralytics 8.4.208` |
| 4 Mô hình YOLO-A/B/C/D | Preload thành công 1 bản sao duy nhất trong tiến trình (`core_ready=True`, `stop_line_ready=True`, `device=cpu`) |
| Database active | `D:\ADMIN\Documents\Giamsatgiaothong\data\traffic_evidence.db` (`SHA-256` không đổi) |
| Thư mục `uploads/` & `results/` | `D:\ADMIN\Documents\Giamsatgiaothong\uploads`, `D:\ADMIN\Documents\Giamsatgiaothong\results\web_outputs` |
| Tesseract OCR / FFmpeg | `C:\Program Files\Tesseract-OCR\tesseract.exe` (tồn tại); `imageio_ffmpeg` (`ffmpeg-win-x86_64-v7.1.exe`) |
| Port `5000` | Trống (`FREE`), sẵn sàng bind `127.0.0.1:5000` |
| Biến môi trường `TRAFFIC_AI_*` | Chưa đặt (`TRAFFIC_AI_SECRET_KEY` và `TRAFFIC_AI_COOKIE_SECURE` hiện chưa cấu hình ở OS env) |

---

## 2. Cấu hình Waitress Production Entrypoint

- **File entrypoint mới:** `wsgi_server.py` (không sửa logic nghiệp vụ trong `app.py`, không thay đổi model/DB/test).
- **Cấu hình mặc định:**
  - `host = 127.0.0.1` (chỉ lắng nghe nội bộ loopback, không mở trực tiếp ra LAN/Internet `0.0.0.0`).
  - `port = 5000`.
  - **Đơn tiến trình (single process), đa luồng (`threads = 8`)**: đảm bảo 4 mô hình YOLO, `INFERENCE_LOCK`, `JOB_STATUS`, và `LIVE_CAMERA_STREAM` chỉ tồn tại đúng **1 bản sao duy nhất** trong RAM.
  - `channel_timeout = 120s`, `max_request_body_size = 512 MB`, `ident = "traffic-ai-wsgi"`.
  - Bọc `app.wsgi_app` bằng `werkzeug.middleware.proxy_fix.ProxyFix(x_for=1, x_proto=1, x_host=1, x_prefix=1)` để Flask nhận đúng giao thức `HTTPS` và host thật từ Cloudflare Tunnel.
  - Preload 4 mô hình một lần lúc khởi động (`TRAFFIC_AI_PRELOAD_MODELS=1`).
- **Cách khởi chạy sản xuất cục bộ (PowerShell):**
  ```powershell
  $env:TRAFFIC_AI_SECRET_KEY = "<chuỗi-bí-mật-ngẫu-nhiên-dài-32+-ký-tự>"
  $env:TRAFFIC_AI_COOKIE_SECURE = "1"   # bật 1 khi chạy qua HTTPS Cloudflare Tunnel; để 0 khi test HTTP localhost
  .\.venv\Scripts\python.exe wsgi_server.py
  ```

---

## 3. Trạng thái cài đặt `cloudflared` & Named Tunnel

| Hạng mục | Trạng thái | Chi tiết |
|---|---|---|
| Cài đặt `cloudflared` | **ĐÃ CÀI ĐẶT** | Cài bản Windows chính thức qua `winget` (`Cloudflare.cloudflared`) |
| Đường dẫn thực thi | `C:\Program Files (x86)\cloudflared\cloudflared.exe` | — |
| Phiên bản | **`cloudflared version 2026.12.0`** (`built 2026-12-03T06:32 UTC`) | — |
| Đăng nhập Cloudflare (`~/.cloudflared/cert.pem`) | **CHƯA ĐĂNG NHẬP** | Cần chủ dự án tự xác thực trên trình duyệt |
| Named Tunnel `giamsatgiaothong` | **CHƯA TẠO** | Chờ chủ dự án đăng nhập Cloudflare và cung cấp domain/hostname |
| Hostname & Ingress đích | **CHỜ XÁC NHẬN** | Ingress dự kiến: `https://<subdomain.yourdomain.com>` → `http://127.0.0.1:5000` |

### Quy trình tạo Named Tunnel an toàn (chủ dự án thực hiện sau khi chốt bảo mật)

1. Đăng nhập tài khoản Cloudflare trên trình duyệt (tạo `cert.pem` cục bộ trong `%USERPROFILE%\.cloudflared\`, tuyệt đối không đưa vào dự án/GitHub):
   ```powershell
   & "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel login
   ```
2. Tạo Named Tunnel `giamsatgiaothong`:
   ```powershell
   & "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel create giamsatgiaothong
   ```
3. Gắn DNS cho hostname (thay `<subdomain.yourdomain.com>` bằng tên miền bạn đã thêm vào Cloudflare):
   ```powershell
   & "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel route dns giamsatgiaothong <subdomain.yourdomain.com>
   ```
4. Tạo file `%USERPROFILE%\.cloudflared\config.yml` (nằm NGOÀI thư mục dự án để không bao giờ lộ lên GitHub):
   ```yaml
   tunnel: <TUNNEL_UUID>
   credentials-file: C:\Users\ADMIN\.cloudflared\<TUNNEL_UUID>.json

   ingress:
     - hostname: <subdomain.yourdomain.com>
       service: http://127.0.0.1:5000
     - service: http_status:404
   ```
5. Chạy Tunnel (sau khi đã bật `wsgi_server.py` trên `127.0.0.1:5000`):
   ```powershell
   & "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel run giamsatgiaothong
   ```

---

## 4. Kết quả kiểm thử nội bộ qua Waitress (`http://127.0.0.1:5000`)

Kiểm thử thực tế qua TCP HTTP trên bản sao CSDL cô lập (không thay đổi `data/traffic_evidence.db`):

| # | Hạng mục kiểm thử | Kết quả | Bằng chứng |
|---|---|---|---|
| 1 | Trang chủ `GET /` | **PASS** | `HTTP 200`, header `Server: traffic-ai-wsgi`, `92,481 B` |
| 2 | Tra cứu công khai `GET /api/violations/search?plate=12H-019.21` | **PASS** | `HTTP 200`, trả đúng `1` bản ghi thực tế |
| 3 | Đăng nhập Admin & duy trì session cookie | **PASS** | `POST /api/login` → `200 ok=True`; `GET /api/admin/overview` → `200`, `total=6` |
| 4 | Xuất biên bản PDF `GET /api/admin/violations/82/report.pdf` | **PASS** | `HTTP 200`, `application/pdf`, `177,764 B`, header `%PDF-1.4` |
| 5 | Upload video `POST /api/upload` + polling `/api/jobs/<id>` | **PASS** | `HTTP 200`, job chạy nền trên Waitress hoàn tất `status=done, progress=100` |
| 6 | Live Camera (`Webcam #1 — Integrated Webcam`) + MJPEG stream | **PASS** | `start` → `200 active`; `/api/live-camera/stream` → `200 multipart/x-mixed-replace`, `X-Accel-Buffering: no`, frame `(480, 1280, 3)` (`std=70.4`); `stop` → `200 disconnected` |
| 7 | Không tạo bản sao model/camera & không đổi DB thật | **PASS** | Preload đúng 1 lần trong 1 process; SHA-256 của `data/traffic_evidence.db` giữ nguyên |

---

## 5. Kết quả kiểm tra bảo mật READ-ONLY trước khi công khai

### Các hạng mục ĐẠT bảo mật (`PASS`)
- Tất cả **14 tuyến quản trị & dữ liệu nội bộ** đều trả **`403 Forbidden`** với khách chưa đăng nhập:
  - `/api/admin/overview`, `/api/admin/violations`, `/api/admin/violations/<id>`, `/api/admin/violations/<id>/evidence`, `/api/admin/violations/<id>/report.pdf`
  - `/api/camera-zones`, `/api/camera-zones/<id>`
  - `/api/live-camera/devices`, `/api/live-camera/status`, `/api/live-camera/stream`, `/api/live-camera/start`, `/api/live-camera/stop`
  - `POST /api/violations`, `POST /api/plate-ocr-test`
  - `/uploads/<file>` và `/results/evidence/...` (khách không thể tải trực tiếp video gốc hay ảnh bằng chứng của Admin).

### Các vấn đề bảo mật CÒN TỒN TẠI (CHẶN công khai Internet cho đến khi chủ dự án quyết định)

| Mức độ | Hạng mục | Thực trạng xác minh | Rủi ro khi mở công khai qua Cloudflare Tunnel |
|---|---|---|---|
| **P1 (Cao)** | `GET /api/violations` | Trả **`HTTP 200`** cho khách chưa đăng nhập toàn bộ `6` bản ghi mới nhất, gồm **`4` bản ghi `UNKNOWN`** và các trường `camera_id`, `confidence`, `crossing_timestamp_seconds`, `frame_index`, `evidence_path`. | Lộ danh sách toàn bộ hồ sơ vi phạm (kể cả xe `UNKNOWN` chưa xác minh) mà không cần nhập biển số hay đăng nhập. |
| **P1 (Cao)** | `GET /api/violations/search` (khi `plate` rỗng) | Khi không truyền `?plate=...`, trả **`HTTP 200`** toàn bộ `6` bản ghi mới nhất (gồm `4` bản ghi `UNKNOWN`). (Khi truyền `?plate=UNKNOWN` thì đã chặn và trả `[]`). | Bất kỳ ai gọi `/api/violations/search` rỗng đều liệt kê được toàn bộ hồ sơ gần nhất. |
| **P1 (Cao)** | `POST /api/upload` không giới hạn tần suất (rate limit) | Mở cho khách công khai phân tích video/ảnh trên CPU (`MAX_ACTIVE_JOBS`), tối đa `512 MB`. | Dễ bị lạm dụng gửi liên tiếp nhiều video làm nghẽn CPU và chặn Live Camera (`409 Conflict`). Ngoài ra Cloudflare Free/Pro giới hạn request body **`100 MB`** (video >100 MB sẽ bị lỗi `413`). |
| **P1 (Cao)** | `TRAFFIC_AI_SECRET_KEY` & `TRAFFIC_AI_COOKIE_SECURE` | Chưa được đặt cố định qua biến môi trường OS (`SESSION_COOKIE_SECURE=False`, secret key ngẫu nhiên mỗi lần khởi động). | Bắt buộc đặt cố định `TRAFFIC_AI_SECRET_KEY` và bật `TRAFFIC_AI_COOKIE_SECURE=1` trước khi chạy HTTPS công khai. |

---

## 6. Những bước cần chủ dự án xác nhận trước khi công khai Tunnel

1. **Quyết định xử lý 2 API công khai (`GET /api/violations` và `GET /api/violations/search` không có `plate`):**
   - Khuyến nghị: khóa `GET /api/violations` chỉ dành cho Admin (hoặc ẩn `UNKNOWN`), và yêu cầu `plate` không rỗng trên `GET /api/violations/search` (trả `[]` nếu rỗng).
2. **Xác nhận tài khoản Cloudflare & tên miền (hostname):**
   - Bạn tự chạy `cloudflared tunnel login`, cung cấp domain/subdomain sẽ gắn với Tunnel `giamsatgiaothong`.
3. **Đặt biến môi trường cố định trước khi bật public:**
   - `TRAFFIC_AI_SECRET_KEY` (cố định) và `TRAFFIC_AI_COOKIE_SECURE=1`.
4. **Chính sách commit `wsgi_server.py`:**
   - Hiện `wsgi_server.py` chỉ mới tạo ở local và **chưa commit/push lên GitHub** theo đúng nguyên tắc Task 43.
