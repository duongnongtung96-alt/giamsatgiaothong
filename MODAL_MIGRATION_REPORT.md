# MODAL MIGRATION REPORT (GIAI ĐOẠN 6 — BÁO CÁO & CHỜ PHÊ DUYỆT)

- **Dự án:** Hệ thống Giám sát Phương tiện Vượt Đèn Đỏ AI
- **Repository:** `https://github.com/duongnongtung96-alt/giamsatgiaothong`
- **Branch làm việc:** `deploy/modal-backend` (`main` giữ nguyên, chưa merge, chưa đổi Cloudflare production)
- **Ngày lập báo cáo:** `2026-12-05`

---

## 1. Kiến trúc thực tế

```text
Trình duyệt (Desktop / Mobile)
   │  HTTPS (Same-Origin)
   ▼
Cloudflare Pages (https://giamsatgiaothong.pages.dev — giao diện giữ nguyên)
   │  /api/*, /uploads/*, /results/*
   ▼
Cloudflare Pages Functions (functions/_proxy.js — chuyển tiếp Cookie & X-Forwarded-*)
   │  HTTPS (BACKEND_ORIGIN -> URL Modal sau khi được phê duyệt)
   ▼
Modal CPU Container (CPU-only, 2 vCPU, RAM 8 GB, max_containers=1, max_inputs=1, scaledown=60s, timeout=600s)
   ├── ProxyFix + Flask Backend (app.py nguyên bản — không sửa logic nghiệp vụ)
   ├── 4 mô hình YOLO + CBAM Layer 17 (YOLO-A/B/C bắt buộc, YOLO-D tùy chọn)
   ├── ByteTrack + SignalStateSmoother + Geometry + CrossingGate + ViolationEngine
   ├── YOLO-C + Tesseract 5 OCR + PlateValidator (chỉ chạy khi xác nhận vi phạm)
   └── Modal Volume (/mnt/traffic-ai-data/)
         ├── database/traffic_evidence.db  (SQLite DELETE mode, 1 writer duy nhất)
         ├── uploads/                      (video/ảnh tải lên)
         ├── web_outputs/                  (kết quả phân tích; web_outputs/evidence -> ../evidence)
         └── evidence/                     (ảnh/video chứng cứ)
```

---

## 2. Danh sách file đã tạo mới trên nhánh `deploy/modal-backend`

**Không có file nghiệp vụ nào bị chỉnh sửa** (`app.py`, `source/*`, `templates/*`, `static/*`, `functions/*`, `models/*/best.pt`, `data/traffic_evidence.db` giữ nguyên 100%).

| File | Mục đích |
|---|---|
| `MODAL_MIGRATION_AUDIT.md` | Báo cáo audit chỉ đọc Giai đoạn 1 (đường dẫn, RAM state, CBAM, SHA-256, rủi ro cloud). |
| `modal_requirements.txt` | Khóa chính xác phiên bản dependency Python khớp môi trường đã nghiệm thu (`ultralytics==8.4.208`, `torch==2.15.0`, `Flask==3.1.3`, ...). |
| `modal_app.py` | Modal WSGI adapter đóng gói tối thiểu runtime, khóa `max_containers=1`, gắn Modal Volume + Secret, startup validation (`core_ready`, `optional_stop_line_ready`, `device`), `/api/health`, commit Volume an toàn dưới `INFERENCE_LOCK`. |
| `scripts/verify_modal_env.py` | Script kiểm tra SHA-256 checkpoint, CBAM layer 17, class mapping, `load_models()`, FFmpeg, Tesseract và SQLite integrity. |
| `docs/MODAL_DEPLOYMENT.md` | Hướng dẫn tạo Volume/Secret staging, backup/upload DB, deploy staging, kiểm thử, chuyển production và rollback. |
| `backups/traffic_evidence_pre_modal_backup.db` | Bản sao lưu nguyên vẹn của `data/traffic_evidence.db` (`90,112 B`, khớp SHA-256 100%) trước migration. |
| `MODAL_MIGRATION_REPORT.md` | Báo cáo tổng hợp Giai đoạn 6 (file này). |

---

## 3. Dependency đã khóa phiên bản (`modal_requirements.txt`)
- **System (apt trong Modal Image):** `ffmpeg`, `tesseract-ocr`, `tesseract-ocr-eng`, `fonts-dejavu-core`, `libgl1`, `libglib2.0-0`, `libsm6`, `libxext6`, `libxrender1`.
- **Python (khóa cứng khớp `.venv`):** `Flask==3.1.3`, `Werkzeug==3.1.9`, `Jinja2==3.1.6`, `torch==2.15.0`, `torchvision==0.29.2`, `ultralytics==8.4.208`, `ultralytics-thop==2.2.5`, `opencv-python-headless==5.0.0.93`, `numpy==2.4.6`, `pillow==13.0.0`, `pytesseract==0.3.13`, `lap==0.5.14`, `psutil==7.2.2`, `requests==2.34.2`.
- **CBAM:** Có sẵn gốc trong `ultralytics==8.4.208` (`ultralytics.nn.modules.conv.CBAM`), không cần monkey-patch ngoài.

---

## 4. Cấu hình Modal & Thiết kế Lưu trữ
- **Compute (CPU-only, Modal Starter Free — không GPU, không cần thẻ thanh toán):** `cpu=2.0`, `memory=8192` (8 GB RAM), `timeout=600`, `scaledown_window=60` (tự tắt sau 60s idle để tiết kiệm $30/tháng compute credits), `device="cpu"`.
- **Concurrency & Single-Writer Guard:** `max_containers=1` + `@modal.concurrent(max_inputs=1)` (mặc định tuần tự cho staging) bảo đảm chỉ 1 container và 1 HTTP input tại một thời điểm ghi SQLite, tránh `database is locked` và giữ nhất quán `JOB_STATUS` / `UPLOAD_JOB_CONTEXTS` trong RAM.
- **Storage Volume:** Mount `/mnt/traffic-ai-data` với 4 thư mục `/database`, `/uploads`, `/web_outputs`, `/evidence` (symlink `web_outputs/evidence -> ../evidence`). Temp nhanh đặt tại `/tmp/traffic_ai_tmp` (không ghi lên Volume).
- **Kỷ luật commit Volume:** `after_request` chỉ gọi `data_volume.commit()` sau request ghi thành công (`POST/PUT/PATCH/DELETE` HTTP 2xx/3xx) và nằm trong `INFERENCE_LOCK` + `commit_lock`, tuyệt đối không commit khi đang ghi dở DB hay bằng chứng.
- **Secret & Cookie:** `TRAFFIC_AI_SECRET_KEY` đọc từ Modal Secret `traffic-ai-secrets` (do chủ dự án tự tạo). `TRAFFIC_AI_COOKIE_SECURE=1`, `TRAFFIC_AI_COOKIE_SAMESITE=Lax`, `TRAFFIC_AI_CORS_ORIGINS=https://giamsatgiaothong.pages.dev`.

---

## 5. Kết quả kiểm thử (Giai đoạn 4 & Giai đoạn 5)

| Nhóm kiểm thử | Trạng thái | Kết quả thực tế & Lý do |
|---|---|---|
| **A. Model Integrity & CBAM (Local)** | **PASS** | `scripts/verify_modal_env.py` trả `ok: true`. Cả 4 checkpoint (`yoloA`, `yoloB`, `yoloC`, `yoloD`) là trọng số thật (`is_lfs_pointer: false`), khớp SHA-256 100%, `ultralytics==8.4.208` có `CBAM`, `validate_cbam_compatibility(layer=17)` PASS, `core_ready=true`, `optional_stop_line_ready=true`, nạp trong `0.524s`, class mapping đúng 100%. |
| **B. API & Auth Contract (Local)** | **PASS** | `GET /api/auth/status` → `200`, `GET /api/violations` (Guest) → `403`, `GET /api/violations/search?plate=12H-019.21` → `200` (`count=1`). Syntax `modal_app.py` và `verify_modal_env.py` đạt `PY_COMPILE_EXIT=0`. |
| **C. AI & Full Regression Suite (Local)** | **PASS** | `python -m unittest discover -s tests -p "test_*.py"`: **390 PASS / 0 FAIL / 0 ERROR / 3 SKIP** (`393 tests` trong `33.845s`). Không có thay đổi nghiệp vụ. |
| **D. Storage Backup, Restore & Unicode (Local)** | **PASS** | Backup `backups/traffic_evidence_pre_modal_backup.db` khớp SHA-256 100% (`90,112 B`). Restore thử sang thư mục Unicode (`bằng_chứng_việt`) trả `PRAGMA integrity_check = ok`, `journal_mode = delete`, đủ `6` bản ghi `violations`. |
| **E. Staging Deploy trên Modal (CPU-only, Restart Persistence)** | **BLOCKED** | Theo nguyên tắc bảo mật bắt buộc (*không tự tạo Modal Secrets*), tài khoản Modal hiện có `0` Secret và `0` Volume. Cần chủ dự án chạy lệnh tạo `traffic-ai-staging-data` và `traffic-ai-secrets` rồi deploy staging (`modal deploy modal_app.py`) để benchmark FPS CPU-only trên video thật, kiểm thử restart persistence và OCR trên Linux. |
| **F. Cloudflare → Modal Integration & Production Cutover** | **BLOCKED (Chờ Staging & Phê duyệt)** | Chưa chuyển `BACKEND_ORIGIN` production; giữ nguyên backend local (`127.0.0.1:5000`) và Cloudflare Pages hiện tại cho tới khi staging PASS và chủ dự án duyệt. |

---

## 6. Giới hạn còn tồn tại & Chi phí dự kiến
1. **Local USB/Laptop Webcam:** Không hoạt động trên container cloud Modal (không có thiết bị webcam vật lý). Chỉ luồng RTSP/HTTP công khai mới khả dụng từ cloud.
2. **Giới hạn 1 container (`max_containers=1`):** Cần thiết cho SQLite + RAM `JOB_STATUS`. Nếu sau này cần scale nhiều container đồng thời, nên chuyển sang **PostgreSQL managed** + Redis job store (chỉ thực hiện khi được phê duyệt).
3. **Hiệu năng CPU-only & Cold start:** Container chạy hoàn toàn trên CPU (`device="cpu"`, `2 vCPU`, `8 GB RAM`), không sử dụng GPU nên tốc độ xử lý video (FPS) sẽ thấp hơn GPU và **bắt buộc phải benchmark trên video nghiệm thu thật** ở môi trường staging để xác định thời gian xử lý thực tế trong giới hạn `timeout=600s`. Container tắt sau 60 giây idle (`scaledown_window=60`), lần gọi kế tiếp mất vài giây để khởi động lại và nạp model.
4. **Chi phí dự kiến trên Modal Starter Free (không cần thêm thẻ thanh toán):**
   - Gói miễn phí Modal Starter cấp **$30/tháng compute credits**.
   - **CPU-only (`2 vCPU` + `8 GB RAM`):** chi phí rất thấp theo từng giây thực chạy; **$0 khi idle/scale-to-zero** sau `60s`.
   - **Nguồn có thể phát sinh tiêu hao credits:** Xử lý video dài liên tục với tần suất cao hoặc lưu trữ Volume dung lượng lớn không dọn dẹp. **Khuyến nghị:** Giữ `scaledown_window=60` và không bật `min_containers=1` khi không demo.

---

## 7. Hướng dẫn triển khai Staging & Rollback
Xem hướng dẫn đầy đủ từng lệnh tại `docs/MODAL_DEPLOYMENT.md`. Tóm tắt 4 lệnh chủ dự án chạy để mở khóa Giai đoạn 5 Staging:
```powershell
# 1. Tạo Volume staging riêng
.\.venv\Scripts\modal.exe volume create traffic-ai-staging-data

# 2. Tạo Modal Secret (chủ dự án tự nhập TRAFFIC_AI_SECRET_KEY)
.\.venv\Scripts\modal.exe secret create traffic-ai-secrets TRAFFIC_AI_SECRET_KEY="<SECRET_KEY_CUA_BAN>"

# 3. Đẩy bản sao lưu DB lên Volume staging (không đụng DB production)
.\.venv\Scripts\modal.exe volume put traffic-ai-staging-data "backups\traffic_evidence_pre_modal_backup.db" "/database/traffic_evidence.db"

# 4. Deploy staging
$env:TRAFFIC_AI_MODAL_ENV = "staging"
.\.venv\Scripts\modal.exe deploy modal_app.py
```

**Rollback tức thì:** Nhánh `main` và `BACKEND_ORIGIN` trên Cloudflare Pages production hiện chưa bị thay đổi. Trong kiến trúc Cloudflare Pages → Modal (không phụ thuộc Tunnel), rollback thực hiện bằng cách triển khai lại phiên bản Modal ổn định trước đó (hoặc giữ nguyên `BACKEND_ORIGIN` trước cutover) và khôi phục DB trên Modal Volume từ `backups/traffic_evidence_pre_modal_backup.db`.

---

## 8. Trạng thái hiện tại: **DỪNG CHỜ PHÊ DUYỆT & TẠO SECRET STAGING**
- Đã hoàn tất Giai đoạn 1–4 và Giai đoạn 6 trên nhánh `deploy/modal-backend` với **0 thay đổi logic nghiệp vụ**, **390/390 regression test PASS**.
- Đang dừng đúng điểm kiểm soát trước Giai đoạn 5 (chờ chủ dự án tự tạo Volume/Secret staging) và tuyệt đối chưa chạm vào Cloudflare production `BACKEND_ORIGIN`.
