# Hướng dẫn Triển khai Backend Traffic AI lên Modal (Staging → Production)

Tài liệu này mô tả quy trình triển khai an toàn trên nhánh `deploy/modal-backend` mà **không thay đổi** mã nguồn nhận diện AI, trọng số checkpoint, giao diện Cloudflare Pages hoặc hệ thống local đang chạy.

---

## 1. Điều kiện tiên quyết
1. Đã cài `modal==1.7.0` trong `.venv` và đăng nhập tài khoản Modal (`modal profile current`).
2. Đã sao lưu `data/traffic_evidence.db` trước khi đẩy lên Modal Volume.
3. Đã kiểm thử local vượt qua `scripts/verify_modal_env.py` và bộ regression test (`unittest`).

---

## 2. Tạo Volume và Secret cho môi trường Staging (Chủ dự án tự thực hiện)

> **Lưu ý bảo mật:** Không đưa `TRAFFIC_AI_SECRET_KEY` vào Git và không để script tự động tạo/ghi đè Secret.

### Bước 1: Tạo Modal Volume riêng cho Staging
```powershell
.\.venv\Scripts\modal.exe volume create traffic-ai-staging-data
```

### Bước 2: Tạo Modal Secret (chứa `TRAFFIC_AI_SECRET_KEY` ổn định qua restart)
Sinh khóa bí mật ngẫu nhiên 64 ký tự hex (nếu chưa có) và tạo Secret trên Modal:
```powershell
.\.venv\Scripts\modal.exe secret create traffic-ai-secrets TRAFFIC_AI_SECRET_KEY="<CHUOI_64_KY_TU_HEX_CUA_BAN>"
```

### Bước 3: Sao lưu local & đẩy bản sao DB lên Volume Staging (không dùng DB production trực tiếp)
```powershell
# 1. Sao lưu DB local trước khi upload
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
Copy-Item "data\traffic_evidence.db" "backups\traffic_evidence_pre_modal_$ts.db"

# 2. Đẩy bản sao lên Modal Volume staging
.\.venv\Scripts\modal.exe volume put traffic-ai-staging-data "backups\traffic_evidence_pre_modal_$ts.db" "/database/traffic_evidence.db"
```

---

## 3. Triển khai Staging lên Modal
```powershell
$env:TRAFFIC_AI_MODAL_ENV = "staging"
.\.venv\Scripts\modal.exe deploy modal_app.py
```

Sau khi deploy thành công, Modal sẽ cấp URL HTTPS cố định dạng:
`https://<workspace>--giamsatgiaothong-backend-staging-flask-backend.modal.run`

---

## 4. Kiểm thử Staging bắt buộc trước khi duyệt Production
1. **Health & Model check (CPU-only):**
   - `GET <MODAL_URL>/api/health` → `HTTP 200`, `core_ready: true`, `device: "cpu"` (chạy trên Modal Starter Free CPU-only `2 vCPU / 8 GB RAM`, không yêu cầu GPU hay thẻ thanh toán).
   - `GET <MODAL_URL>/api/auth/status` → `HTTP 200`, `{"authenticated":false,"role":"guest","username":""}`.
2. **Phân quyền & Tra cứu Guest:**
   - `GET <MODAL_URL>/api/violations` (Guest) → `HTTP 403`.
   - `GET <MODAL_URL>/api/violations/search?plate=12H-019.21&vehicle_type=all` → `HTTP 200`.
3. **Upload, AI Inference (CPU-only Benchmark), OCR & Persistence:**
   - Đăng nhập Admin → tải video nghiệm thu thật → đo thời gian xử lý & FPS trên CPU (`device="cpu"` sẽ chậm hơn GPU, cần benchmark thực tế trong `timeout=600s`) → xác nhận tạo hồ sơ & bằng chứng → khởi động lại container (`scaledown_window=60s` hoặc `modal app stop`) → xác minh DB và ảnh bằng chứng vẫn tồn tại.
4. **Backup & Restore trên Volume:**
   ```powershell
   .\.venv\Scripts\modal.exe volume get traffic-ai-staging-data /database/traffic_evidence.db backups\modal_staging_verify.db
   ```

---

## 5. Chuyển Production (Chỉ thực hiện sau khi Chủ dự án phê duyệt rõ ràng)
1. Tạo Volume production riêng (`traffic-ai-production-data`) và đẩy bản sao DB đã sao lưu.
2. Deploy bản production:
   ```powershell
   $env:TRAFFIC_AI_MODAL_ENV = "production"
   .\.venv\Scripts\modal.exe deploy modal_app.py
   ```
3. Trên Cloudflare Pages → Project `giamsatgiaothong` → **Settings → Environment Variables (Production)**:
   - Đổi `BACKEND_ORIGIN` sang URL Modal production.
   - Redeploy Cloudflare Pages.
4. Kiểm tra lại `https://giamsatgiaothong.pages.dev/api/auth/status` và tra cứu trên Desktop + Mobile.

---

## 6. Quy trình Rollback (Kiến trúc Cloudflare Pages → Modal, không dùng Tunnel)
- **Rollback Backend trên Modal:** Triển khai lại commit/phiên bản `modal_app.py` ổn định trước đó (`modal deploy modal_app.py`) hoặc trỏ `BACKEND_ORIGIN` trên Cloudflare Pages về URL Modal ổn định trước đó và redeploy Pages.
- **Rollback Database trên Modal Volume:** Khôi phục từ bản sao lưu `backups/traffic_evidence_pre_modal_<timestamp>.db` bằng lệnh `modal volume put <volume_name> <backup.db> /database/traffic_evidence.db`.
- **Rollback Git:** Nhánh `main` không hề bị sửa đổi; mọi cấu hình Modal nằm độc lập trên nhánh `deploy/modal-backend`.
