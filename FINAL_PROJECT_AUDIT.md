# BÁO CÁO NGHIỆM THU CUỐI CÙNG (FINAL PROJECT AUDIT)

- **Dự án:** Hệ thống Giám sát và Xử lý Vi phạm Giao thông bằng AI (Đồ án tốt nghiệp)
- **Thư mục gốc:** `D:\ADMIN\Documents\Giamsatgiaothong`
- **Ngày kiểm tra:** `2026-12-05`
- **Địa chỉ công khai (Cloudflare Pages):** `https://giamsatgiaothong.pages.dev`
- **Backend cục bộ (Waitress + Flask):** `http://127.0.0.1:5000`

---

## 1. Bảng tổng hợp hạng mục kiểm tra

| # | Hạng mục kiểm tra | Trạng thái | Bằng chứng kiểm thử thực tế |
|---|---|---|---|
| 1 | **Tra cứu vi phạm trên Mobile (Guest, 390×844)** | **PASS** | `GET https://giamsatgiaothong.pages.dev/api/violations/search?plate=12H-019.21&vehicle_type=all` → `HTTP 200`; `#record` hiển thị đầy đủ (`12H-019.21`, mã 82, Ngã ba Lê Lợi - Võ Thị Sáu, Ô tô). Thử `12h01921` (chữ thường, không dấu) → `HTTP 200` tìm đúng. Thử `99A-999.99` → `HTTP 200`, hiển thị thông báo không có hồ sơ phù hợp. `0` console error, `scrollWidth=390` (không tràn ngang). |
| 2 | **Tra cứu vi phạm trên Desktop (Guest, 1280×800)** | **PASS** | `12H-019.21` và `30-H89234` đều trả `HTTP 200` và hiển thị `#record` chính xác; `0` console error. |
| 3 | **Phân quyền Guest / Admin & Bảo mật dữ liệu** | **PASS** | Guest gọi `GET /api/violations`, `GET /api/admin/overview`, `GET /api/camera-zones` đều nhận **`HTTP 403`**. API tìm kiếm công khai `/api/violations/search` áp dụng `_public_lookup_projection()` chỉ trả các trường công khai, ẩn hoàn toàn `evidence_path: null`, `source_path: null`, `metadata: {}`, không lộ đường dẫn nội bộ hay toàn bộ DB. |
| 4 | **Frontend tĩnh & Responsive UI** | **PASS** | `https://giamsatgiaothong.pages.dev/` (`HTTP 200`), `/config.js` (`HTTP 200`), `/admin` (`HTTP 308` → `/admin/`). Trên viewport mobile `390×844`: ô nhập biển số, dropdown loại xe, nút tra cứu và thẻ kết quả đều hiển thị rõ ràng, không bị cắt hay tràn ngang. |
| 5 | **Pages Functions – Same-Origin Reverse Proxy** | **PASS** | `functions/_proxy.js` chuyển tiếp `/api/*`, `/uploads/*`, `/results/*` về `env.BACKEND_ORIGIN`, bảo toàn header `Set-Cookie` (hỗ trợ phiên đăng nhập Flask) và `X-Forwarded-Proto/Host`. |
| 6 | **Backend Flask + Waitress (`wsgi_server.py`)** | **PASS** | Waitress single-instance (8 threads) + `ProxyFix` chạy ổn định trên `127.0.0.1:5000`; `GET /api/auth/status` trả `HTTP 200` (`{"authenticated":false,"role":"guest","username":""}`). |
| 7 | **4 Checkpoint AI (YOLO-A/B/C/D + CBAM)** | **PASS** | Đủ 4 file nguyên vẹn: `models/yoloA/best.pt` (`5.23 MB`), `models/yoloB/best.pt` (`5.23 MB`), `models/yoloC/best.pt` (`5.23 MB`), `models/yoloD/best.pt` (`5.74 MB`). Kiểm tra tương thích CBAM (`validate_cbam_compatibility`) qua bài test tự động. |
| 8 | **Pipeline AI (ByteTrack, SignalStateSmoother, Geometry, CrossingGate, ViolationEngine, YOLO-C + OCR)** | **PASS** | Xác minh trong `app.py` và `source/`: YOLO-C + Tesseract OCR + `plate_validator.py` chỉ được gọi khi `ViolationEngine` xác nhận vi phạm vượt đèn đỏ hợp lệ. Toàn bộ test logic vượt đèn đỏ (Case A–I) đạt `100%`. |
| 9 | **SQLite Database & Evidence Storage** | **PASS** | `data/traffic_evidence.db` (`90,112 bytes`, nguyên vẹn: `6` bản ghi `violations`, `132` cấu hình `camera_zones`, `1` `admin_accounts`). `uploads/` (`14` file) và `results/web_outputs/` được bảo toàn đầy đủ. |
| 10 | **Regression Test toàn bộ hệ thống** | **PASS** | `python -m unittest discover -s tests -p "test_*.py" -v`: **390 PASS / 0 FAIL / 0 ERROR / 3 SKIP** (`393 tests` trong `31.21s`). |
| 11 | **Cloudflare Quick Tunnel + Tự động hóa khởi động** | **PASS** | `runtime_tmp/autostart/start_traffic_ai.bat` khởi động duy nhất 1 Waitress + 1 Quick Tunnel, xác thực HTTPS TLS 1.2 trước khi ghi `current_public_url.txt`, tự đồng bộ `BACKEND_ORIGIN` qua `sync_pages_backend.ps1` và có `watchdog_tunnel.ps1` tự khôi phục khi đứt tunnel. |
| 12 | **Sơ đồ kiến trúc hệ thống (`architecture_final`)** | **PASS** | Đã xuất bản Mermaid (`architecture_final.mmd`) cùng bản `architecture_final.svg` và `architecture_final.png` độ phân giải cao sẵn sàng chèn vào báo cáo Word. |

---

## 2. Phân tích vấn đề Tra cứu trên Mobile (Phần 1)

### 2.1. Kết quả kiểm tra thực tế
- Frontend (`templates/index.html` và bản build `cloudflare_pages_dist/index.html`) gọi đúng API chuyên biệt cho khách:
  - `GET /api/violations/search?plate=<biển_số>&vehicle_type=<loại_xe>`
- Backend (`app.py`, hàm `violation_search()` và `_public_lookup_projection()`):
  - Cho phép **Guest** tra cứu theo biển số mà không bắt buộc đăng nhập.
  - Chuẩn hóa biển số linh hoạt (`12H-019.21`, `12h01921`, `30-H89234`, `30H89234` đều khớp).
  - Chỉ trả các trường công khai (`id`, `plate`, `vehicle_type`, `location`, `violation_time`, `source_timestamp_seconds`, `reason`, `light_state`, `status`, `test_only`), loại bỏ hoàn toàn `evidence_path`, `source_path` và metadata nội bộ.
  - Giữ nguyên bảo vệ `HTTP 403` cho `GET /api/violations` đối với khách chưa đăng nhập.
- **Vì sao trước đó điện thoại báo không có hồ sơ trong khi máy tính xem được:**
  1. Trong khoảng thời gian trước khi `BACKEND_ORIGIN` trên Cloudflare Pages được đồng bộ với URL Quick Tunnel mới (khi xảy ra lỗi `PagesSync 404` do sai định dạng `CLOUDFLARE_ACCOUNT_ID` 31 ký tự / `CLOUDFLARE_API_TOKEN`), điện thoại truy cập qua `giamsatgiaothong.pages.dev` không kết nối tới backend mới trong khi máy tính truy cập trực tiếp `127.0.0.1:5000` (hoặc đang đăng nhập Admin xem danh sách đầy đủ gồm cả 4 bản ghi `UNKNOWN`).
  2. Ngoài ra, trong cơ sở dữ liệu hiện có 2 hồ sơ có biển số hợp lệ là `12H-019.21` (`car`) và `30-H89234` (`car`); nếu chọn bộ lọc `Xe máy` hoặc tra cứu mã mẫu cũ đã xóa (`DEMO-29D1-56789`) sẽ trả về rỗng theo đúng thiết kế.
- **Xác nhận sau khi đồng bộ live:** Kiểm thử trực tiếp bằng Chrome DevTools ở chế độ Mobile (`390×844`, Guest, không cookie đăng nhập) và Desktop (`1280×800`, Guest) trên `https://giamsatgiaothong.pages.dev` đều trả `HTTP 200` và hiển thị đầy đủ hồ sơ vi phạm, không cần chỉnh sửa `app.py`.

---

## 3. Các lỗi đã phát hiện & xử lý trong chuỗi hoàn thiện
1. **Lỗi khóa file log & thiếu TLS 1.2 trên PowerShell 5.1 (`start_traffic_ai.ps1`)**: Đã sửa đọc chia sẻ (`FileShare.ReadWrite`) cho `quick_tunnel.log`, tách log launcher sang `launcher.log`, bật `[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12` và xác nhận `HTTP 200` trước khi ghi `current_public_url.txt`.
2. **Lỗi `PagesSync HTTP 404` (`sync_pages_backend.ps1`)**: Đã xác định nguyên nhân do biến môi trường `CLOUDFLARE_ACCOUNT_ID` thiếu 1 ký tự (31/32 hex) và `CLOUDFLARE_API_TOKEN` sai định dạng; đã bổ sung kiểm tra định dạng Account ID (32 hex) và log chi tiết mã HTTP + body lỗi (tuyệt đối không in token). Sau khi người dùng cập nhật đúng biến môi trường, `https://giamsatgiaothong.pages.dev/api/auth/status` đã hoạt động `HTTP 200`.
3. **Bảo toàn toàn vẹn hệ thống**: Không sửa pipeline YOLO/OCR/ByteTrack/ViolationEngine, không đổi checkpoint, không xóa dữ liệu DB/uploads/results.

---

## 4. Giới hạn triển khai & Lưu ý khi bảo vệ đồ án
1. **Phụ thuộc laptop chạy backend cục bộ**: AI Backend (Waitress + 4 mô hình YOLO) chạy trực tiếp trên laptop; khi tắt máy hoặc đóng `cloudflared`, Cloudflare Pages sẽ không gọi được backend cho tới khi bật lại.
2. **URL Cloudflare Quick Tunnel thay đổi sau mỗi lần khởi động lại**: Đã được khắc phục bằng cơ chế tự động cập nhật `BACKEND_ORIGIN` + redeploy Pages trong `start_traffic_ai.bat` và `watchdog_tunnel.ps1`. Quá trình redeploy Pages mất khoảng 15–40 giây sau khi đổi URL tunnel.
3. **Bằng chứng ảnh/video ở chế độ Guest**: Theo chính sách bảo mật dữ liệu công khai (`_public_lookup_projection`), Guest chỉ xem thông tin hồ sơ vi phạm dạng chữ; ảnh/video bằng chứng đầy đủ và chi tiết quản trị chỉ hiển thị khi đăng nhập tài khoản **Admin** (`/admin`).
4. **3 bài test `SKIP` trong bộ regression**: Là 3 test tùy chọn phụ thuộc ảnh mẫu cục bộ không đi kèm trong repository (không phải lỗi).

---

## 5. Trạng thái Cloudflare & Backend tại thời điểm nghiệm thu
- **Waitress Local (`http://127.0.0.1:5000/api/auth/status`):** `HTTP 200` — Đang hoạt động.
- **Cloudflare Pages (`https://giamsatgiaothong.pages.dev/`):** `HTTP 200` — Đang hoạt động.
- **Cloudflare Pages API Proxy (`https://giamsatgiaothong.pages.dev/api/auth/status`):** `HTTP 200` (`{"authenticated":false,"role":"guest","username":""}`) — Đang hoạt động.
- **Guest Plate Search (`https://giamsatgiaothong.pages.dev/api/violations/search?plate=12H-019.21&vehicle_type=all`):** `HTTP 200` — Đang hoạt động.
- **Admin ACL Protection (`https://giamsatgiaothong.pages.dev/api/violations`):** `HTTP 403` với Guest — Đang hoạt động.

---

## 6. Hướng dẫn khởi động Demo khi bảo vệ đồ án
1. **Khởi động toàn bộ hệ thống (1 chạm):**
   - Nhấp đúp file `D:\ADMIN\Documents\Giamsatgiaothong\runtime_tmp\autostart\start_traffic_ai.bat` (hoặc đăng nhập Windows, hệ thống tự chạy qua Startup shortcut `TrafficAI_AutoStart.lnk`).
   - Script sẽ tự động: bật Waitress (`127.0.0.1:5000`) → mở Quick Tunnel → xác thực HTTPS → cập nhật `BACKEND_ORIGIN` trên Cloudflare Pages & redeploy → bật Watchdog giám sát tunnel.
2. **Kiểm tra nhanh trước khi trình diễn:**
   - Mở `https://giamsatgiaothong.pages.dev` trên laptop và điện thoại.
   - Tra cứu thử biển số `12H-019.21` (hoặc `12h01921`, `30-H89234`) ở chế độ khách (không cần đăng nhập).
   - Đăng nhập **Admin** tại nút *Cán bộ nghiệp vụ* ở chân trang để trình diễn Hồ sơ vi phạm, Nhận diện AI, Cấu hình vùng Camera và Live Webcam.
3. **Dừng hệ thống an toàn sau khi kết thúc:**
   - Chạy `D:\ADMIN\Documents\Giamsatgiaothong\runtime_tmp\autostart\stop_traffic_ai.bat`.

---

## 7. Kết luận nghiệm thu

**KẾT LUẬN: READY FOR DEFENSE (SẴN SÀNG BẢO VỆ ĐỒ ÁN)**

Toàn bộ các hạng mục cốt lõi (Tra cứu công khai trên Mobile & Desktop, phân quyền Guest/Admin, 4 mô hình YOLO + CBAM, ByteTrack, ViolationEngine, YOLO-C + OCR có điều kiện, SQLite + Evidence, Cloudflare Pages + Pages Functions + Quick Tunnel và bộ 390/390 regression test thực thi) đều đạt **PASS** qua kiểm thử thực tế, không còn hạng mục bắt buộc nào bị chặn.
