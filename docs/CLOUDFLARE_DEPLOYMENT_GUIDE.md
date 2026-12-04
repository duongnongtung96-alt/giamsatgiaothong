# HƯỚNG DẪN TRIỂN KHAI CLOUDFLARE PAGES & AI INFERENCE BACKEND (`giamsatgiaothong.pages.dev`)

## 1. Báo cáo Audit phân loại khả năng tương thích Cloudflare (A / B / C)

| Nhóm | Thành phần | Đánh giá kỹ thuật | Phương án triển khai |
|---|---|---|---|
| **A. Chạy trực tiếp trên Cloudflare Pages / Edge** | Giao diện tĩnh (`cloudflare_pages_dist/index.html`, `admin/index.html`, `config.js`, `static/demo-illustration.svg`, `_headers`), reverse proxy Pages Functions (`functions/api/[[path]].js`, `functions/uploads/[[path]].js`, `functions/results/[[path]].js`) | Không phụ thuộc binary hệ điều hành, phản hồi ở Cloudflare Edge toàn cầu, cùng origin `https://giamsatgiaothong.pages.dev`. | Deploy trực tiếp lên **Cloudflare Pages** (project `giamsatgiaothong`). |
| **B. Đã điều chỉnh để tương thích hai chế độ (Local + Cloudflare)** | `templates/index.html` (thêm `apiUrl()` tập trung + `fetch` wrapper, không hardcode localhost/tunnel), `app.py` (thêm `GET /api/auth/status`, CORS cấu hình qua `TRAFFIC_AI_CORS_ORIGINS`, `TRAFFIC_AI_COOKIE_SAMESITE`), `wsgi_server.py` (`Waitress` + `ProxyFix`), `scripts/build_cloudflare_pages.py` (render HTML tĩnh không còn thẻ Jinja2) | Giữ nguyên 100% SSR cục bộ khi chạy `python wsgi_server.py` đồng thời xuất bản tĩnh sạch cho Cloudflare Pages. | Build bằng `python scripts/build_cloudflare_pages.py`, giữ nguyên `wsgi_server.py` chạy local/backend. |
| **C. KHÔNG thể chạy trực tiếp trên Cloudflare Python Workers (bắt buộc chạy trên Python AI Backend riêng)** | `torch 2.15.0`, `ultralytics 8.4.208` + 4 checkpoint YOLO-A/B/C/D + CBAM, `opencv-python 5.0.0`, `pytesseract` + binary `tesseract.exe`, `ffmpeg`, `lap`, `cv2.VideoCapture` (webcam vật lý / RTSP), SQLite file `data/traffic_evidence.db` & thư mục `uploads/` / `results/` | Cloudflare Python Workers chạy trong sandbox Pyodide/WebAssembly (giới hạn kích thước bundle, không hỗ trợ binary native x86_64 `.dll`/`.so`, không có wheel PyTorch/Ultralytics/OpenCV/Tesseract, không truy cập phần cứng webcam và không có filesystem cục bộ bền vững). | Giữ nguyên trên máy chủ Python AI Backend (`wsgi_server.py` tại `127.0.0.1:5000`), kết nối qua **Cloudflare Tunnel** và gắn biến `BACKEND_ORIGIN` trong Cloudflare Pages. |

---

## 2. Kiến trúc triển khai mục tiêu

```text
Trình duyệt người dùng / Admin
        │  HTTPS (https://giamsatgiaothong.pages.dev)
        ▼
Cloudflare Pages (Static UI: index.html, admin/index.html, static/*)
        │  Same-origin: /api/*, /uploads/*, /results/*
        ▼
Cloudflare Pages Functions (functions/_proxy.js → env.BACKEND_ORIGIN)
        │  HTTPS (Cookie, Set-Cookie, MJPEG stream, PDF, Upload ≤ 100 MB)
        ▼
Cloudflare Tunnel (Named Tunnel `giamsatgiaothong` hoặc HTTPS Backend)
        │  http://127.0.0.1:5000
        ▼
Waitress WSGI (wsgi_server.py, 1 process / 8 threads / ProxyFix)
        ▼
Flask (app.py) → YOLO-A/B/C/D + ByteTrack + ViolationEngine + OCR → SQLite + Evidence
```

---

## 3. Lệnh chạy cục bộ (Localhost — giữ nguyên 100%)

```powershell
# Chạy Waitress production cục bộ tại http://127.0.0.1:5000
.\.venv\Scripts\python.exe wsgi_server.py
```

Hoặc dùng tác vụ Windows Task Scheduler đã cài ở Task 49 (`TrafficAI-Waitress`).

---

## 4. Lệnh Build & Deploy lên Cloudflare Pages (`giamsatgiaothong`)

### Bước 1: Build gói giao diện tĩnh cho Cloudflare Pages
```powershell
.\.venv\Scripts\python.exe scripts\build_cloudflare_pages.py
```
Kết quả xuất ra thư mục `cloudflare_pages_dist/` (đã loại trừ trong `.gitignore`).

### Bước 2: Kiểm thử cục bộ bằng Wrangler Pages Dev (tùy chọn)
```powershell
npx wrangler pages dev cloudflare_pages_dist --binding BACKEND_ORIGIN=http://127.0.0.1:5000
```

### Bước 3: Cấu hình biến môi trường trên Cloudflare Pages Dashboard
1. Mở **Cloudflare Dashboard → Workers & Pages → `giamsatgiaothong` → Settings → Environment variables**.
2. Thêm biến (Production & Preview):
   - `BACKEND_ORIGIN` = địa chỉ HTTPS của máy chủ AI backend (ví dụ URL Named Tunnel hoặc server Python của bạn).
3. Nếu triển khai tự động qua kết nối GitHub:
   - **Build command:** `python scripts/build_cloudflare_pages.py` (hoặc build local rồi deploy trực tiếp bằng Wrangler).
   - **Build output directory:** `cloudflare_pages_dist`

### Bước 4: Deploy trực tiếp bằng Wrangler CLI
```powershell
# 1. Đăng nhập tài khoản Cloudflare trên trình duyệt (chỉ cần làm 1 lần)
npx wrangler login

# 2. Deploy lên đúng project hiện có `giamsatgiaothong` (không tạo project trùng)
npx wrangler pages deploy cloudflare_pages_dist --project-name giamsatgiaothong
```

---

## 5. Giới hạn & lưu ý vận hành
- Nếu chưa cấu hình `BACKEND_ORIGIN` trên Cloudflare Pages, mọi API sẽ trả thông báo tiếng Việt `HTTP 503` rõ ràng (`backend_origin_not_configured`), không giả lập dữ liệu.
- Cloudflare Free/Pages giới hạn request body tối đa **`100 MB`** (đã đồng bộ sẵn với `TRAFFIC_AI_MAX_UPLOAD_MB=100` của Flask/Waitress).
- Các tính năng AI (phân tích video/ảnh, Live Camera webcam/RTSP, tra cứu SQLite, xuất PDF) chạy hoàn toàn trên Python AI Backend; khi tắt máy chạy `wsgi_server.py`, giao diện tĩnh vẫn mở được tại `https://giamsatgiaothong.pages.dev` và báo rõ trạng thái không kết nối được AI backend (`HTTP 502`).
