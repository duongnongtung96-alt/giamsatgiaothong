# FINAL FREEZE REPORT — v1.0.0-final

- **Dự án:** Hệ thống Giám sát Phương tiện Vượt Đèn Đỏ bằng AI (Đồ án tốt nghiệp)
- **Repository:** `https://github.com/duongnongtung96-alt/giamsatgiaothong`
- **Branch phát hành Modal:** `deploy/modal-backend` (`main` không bị thay đổi)
- **Commit SHA nền tảng trước freeze:** `304d06e69b760e5ef2e85ea3905d285d5412159b` (Modal CPU-only) / `main` tại `4fa60a0ef7bb17401ab3e34e36e3b38c3c08813e`
- **Ngày đóng băng:** `2026-12-05`

---

## 1. Kiến trúc cuối cùng đã chốt

```text
Trình duyệt (Desktop / Mobile)
   │  HTTPS Same-Origin
   ▼
Cloudflare Pages Production (https://giamsatgiaothong.pages.dev)
   │  /api/*, /uploads/*, /results/*
   ▼
Cloudflare Pages Functions (functions/_proxy.js — giữ Set-Cookie & X-Forwarded-*)
   │  HTTPS BACKEND_ORIGIN
   ▼
Modal CPU-only Backend (giamsatgiaothong-backend-staging)
   URL: https://duongnongtung96-alt--giamsatgiaothong-backend-staging-fl-0a367a.us-east.modal.run
   Compute: CPU-only (2 vCPU, 8 GB RAM, max_containers=1, max_inputs=1, scaledown=60s, timeout=600s)
   ├── ProxyFix + Flask Backend (app.py nguyên bản)
   ├── 4 mô hình Hybrid YOLO11 + CBAM Layer 17 (YOLO-A/B/C bắt buộc, YOLO-D tùy chọn)
   ├── ByteTrack + SignalStateSmoother + Geometry + CrossingGate + ViolationEngine
   ├── YOLO-C + Tesseract 5 OCR + PlateValidator (chỉ chạy khi xác nhận vi phạm)
   └── Modal Volume (traffic-ai-staging-data -> /mnt/traffic-ai-data/)
         ├── database/traffic_evidence.db  (SQLite DELETE mode, 1 writer duy nhất)
         ├── uploads/                      (video/ảnh tải lên)
         ├── web_outputs/                  (kết quả xử lý; web_outputs/evidence -> ../evidence)
         └── evidence/                     (ảnh/video chứng cứ)
```

- **Không GPU, không T4, không Cloudflare Tunnel** trong kiến trúc vận hành cuối cùng.
- **Tận dụng gói Modal Starter Free (`$30/tháng` compute credits)**, không yêu cầu thêm thẻ thanh toán.

---

## 2. Xác minh 4 Checkpoint Hybrid YOLO11 + CBAM (Layer 17)

| Model | Vai trò | File | Kích thước | SHA-256 | Trạng thái |
|---|---|---|---|---|---|
| **YOLO-A** | Vehicle (`bus, car, motorbike, truck`) | `models/yoloA/best.pt` | `5,485,515 B` | `af0d61101f345b0034e2444514a20e2dc1c6c0608b5d5c58d7f54ce4c8197dc7` | **PASS** |
| **YOLO-B** | Signal (`green, red, yellow`) | `models/yoloB/best.pt` | `5,482,699 B` | `e1a3490112b73544aaad8d0960c1c7d46185338b0a1fcaeed24d6caa3a44c2f0` | **PASS** |
| **YOLO-C** | Plate (`license_plate`) | `models/yoloC/best.pt` | `5,481,035 B` | `41652fc8a0c83e675df6f29f60e3f63746fb841c0bba65f72bfcfd6045e9077d` | **PASS** |
| **YOLO-D** *(tùy chọn)* | Stop-line (`stop_line`, `segment`) | `models/yoloD/best.pt` | `6,016,277 B` | `68575df006a5d0a60693bd22418727d80735664545ecafcfba955f24e95aa066` | **PASS** |

- `ultralytics==8.4.208` (`CBAM` có sẵn gốc), `validate_cbam_compatibility(layer=17)` PASS trên cả 4 model.

---

## 3. Bảng tổng hợp kết quả kiểm thử & nghiệm thu

| Hạng mục | Trạng thái | Bằng chứng thực tế |
|---|---|---|
| **Cloudflare Pages Frontend (`https://giamsatgiaothong.pages.dev/`)** | **PASS** | `HTTP 200` (`597ms`), giao diện giữ nguyên, responsive mobile `390×844` & desktop `1280×800` PASS. |
| **Modal Scale-down → Cold-start Reload & Health (`/api/health`)** | **PASS** | Từ trạng thái `Tasks=0` (đã scale-down), `GET https://giamsatgiaothong.pages.dev/api/health` cold-start thành công trong **`9.69s`**, trả `HTTP 200` với `core_ready=true, optional_stop_line_ready=true, stop_line_status="loaded", device="cpu", max_inputs=1, storage_ready=true`. |
| **Guest Auth Status & Tra cứu biển số qua Pages → Modal** | **PASS** | `GET /api/auth/status` → `HTTP 200` (`405ms`); `GET /api/violations/search?plate=12H-019.21&vehicle_type=all` → `HTTP 200` (`418ms`, trả đúng hồ sơ `#82`, ẩn đường dẫn nhạy cảm). |
| **Guest Authorization Protection (ACL 403)** | **PASS** | Guest gọi `/api/violations`, `/api/admin/overview`, `/api/admin/violations/85/evidence` qua Pages → Modal đều bị chặn **`HTTP 403`**. |
| **Legacy Evidence Migration (`#82`–`#86`) lên Modal Volume** | **PASS (với các file nguồn tồn tại) / MISSING (file không có từ gốc)** | Đã migrate **`19/19` ảnh JPG** (`5` thư mục `/evidence/<id>/`) và **`5/5` video nguồn MP4** (`/uploads/`) lên `traffic-ai-staging-data`. OpenCV giải mã **`19/19` ảnh & `5/5` video PASS**. Các file không tồn tại ở cả local lẫn Modal (`5` file `*_result.mp4` cũ và `plate_crop` của `#85`) ghi nhận trung thực là `MISSING` (chi tiết tại `MODAL_LEGACY_EVIDENCE_MIGRATION.md`). |
| **Admin-Authenticated Live UI Check (`/api/admin/violations/82..86/evidence`, PDF, Overview qua Pages)** | **PARTIAL / CẦN XÁC NHẬN TRÊN TRÌNH DUYỆT ADMIN** | Mật khẩu Admin được băm an toàn trong DB (không lưu plaintext trong workspace nên script tự động không tự đăng nhập). Xác nhận phía hạ tầng: toàn bộ 19 JPG + 5 MP4 đã nằm đúng đường dẫn trên Modal Volume và container đã cold-start reload Volume mới; logic Admin overview, detail, evidence, PDF, login/logout đạt 100% trong regression test (`test_admin_features.py`). Chủ dự án mở trình duyệt đã đăng nhập Admin kiểm tra trực tiếp hiển thị `#85` trên `/admin`. |
| **Upload Video `ClipVuot.mp4`, AI Inference, OCR & Persistence trên Modal** | **PASS (Đã xác nhận ở lượt staging trước)** | Đã xác nhận `ClipVuot.mp4` chạy trên Modal tạo `web_outputs/*_ClipVuot_result.mp4` và thư mục `/evidence/` mới trên `traffic-ai-staging-data`; container scale-down & reload vẫn giữ nguyên 6 hồ sơ và bằng chứng. |
| **Modal Adapter Concurrency, Fail-Fast & Graceful Shutdown** | **PASS** | `py_compile modal_app.py` exit `0`; kiểm thử cô lập 8/8 PASS (`MODAL_STAGING_READINESS.md`) + kiểm thử `reload()` fail-fast, thiếu DB fail-fast (không tạo DB rỗng), và `SIGTERM` chuyển tiếp `SIG_DFL` PASS. |
| **Full Regression Suite (`unittest`) & `verify_modal_env.py`** | **PASS** | `verify_modal_env.py` exit `0` (`ok: true`, `0.778s`); `unittest discover -s tests -p "test_*.py"`: **390 PASS / 0 FAIL / 0 ERROR / 3 SKIP** (`393 tests` trong `37.066s`). |
| **Final SQLite Backup (`sqlite3.Connection.backup()`)** | **PASS** | `backups/traffic_evidence_final_freeze_20261205_220140.db` (`90,112 B`, SHA-256 `cf01cf01d8dd8e3bc00baa1d6b11c0f6e383535d7c905baa90ad6d54ba336dcf`, `PRAGMA integrity_check = ok`, `journal_mode = delete`, `COUNTS_MATCH = True`: `violations=6, camera_zones=132, admin_accounts=1, sqlite_sequence=2`). Không commit lên Git. |
| **Dọn dẹp Cloudflare Quick Tunnel trên máy local** | **PASS** | Đã dừng watchdog, vô hiệu hóa tự khởi động Quick Tunnel, lưu trữ script cũ trong `runtime_tmp/autostart/disabled_tunnel/`, giữ nguyên Waitress local dự phòng (`LOCAL_TUNNEL_CLEANUP.md`). |

---

## 4. Hiệu năng Modal CPU-only & Các giới hạn cần nhớ trước ngày bảo vệ

### 4.1. Hiệu năng đo thực tế
- **Cold-start (từ `Tasks=0` sau 60s idle):** `~9.7 giây` qua Cloudflare Pages (bao gồm khởi động container, `data_volume.reload()`, kiểm tra SQLite và nạp 4 model YOLO + CBAM lên CPU).
- **Warm API latency (Pages → Modal):** `~400–420 ms` cho `/api/auth/status` và `/api/violations/search`.
- **Nạp 4 model trên CPU:** `~0.78 giây`.

### 4.2. Giới hạn & Lưu ý vận hành
1. **Hiệu năng CPU-only (`2 vCPU / 8 GB RAM`):** Xử lý video dài chậm hơn GPU; ưu tiên dùng clip ngắn 5–15 giây (như `ClipVuot.mp4`) khi demo trực tiếp trước hội đồng để phản hồi nhanh trong giới hạn `timeout=600s`.
2. **Ngân sách Modal Starter Free (`$30/tháng` compute credits):** Nhờ `scaledown_window=60`, container tự tắt sau 60s không dùng (`$0` khi idle). Tránh tải video dài liên tục nhiều lần không cần thiết trước ngày bảo vệ.
3. **Local USB/Laptop Webcam:** Không hoạt động trên container cloud Modal (không có phần cứng webcam). Khi cần demo Live Webcam thật trên laptop, sử dụng backend local dự phòng (`http://127.0.0.1:5000`).
4. **Trạng thái `JOB_STATUS` trong RAM:** Nếu container bị scale-down hoặc khởi động lại giữa lúc job upload đang chạy dở, job đó trả `HTTP 404` (không báo sai `done`); chỉ cần tải lại video.
5. **Legacy `*_result.mp4` & `#85 plate_crop`:** 5 file `*_result.mp4` của các hồ sơ `#82`–`#86` và `plate_crop` của `#85` không tồn tại từ dữ liệu nguồn ban đầu (`MISSING`); toàn bộ ảnh chú thích, ảnh gốc, vehicle crop và video nguồn gốc (`uploads/`) đã có đầy đủ trên Modal Volume.

---

## 5. Phương án Local Fallback & Hướng dẫn khởi động trước ngày bảo vệ

### 5.1. Kiểm tra & hâm nóng Modal 5 phút trước khi vào phòng bảo vệ
1. Mở trình duyệt truy cập `https://giamsatgiaothong.pages.dev/api/health` → chờ ~10 giây cho cold-start, xác nhận nhận `"ok": true, "core_ready": true, "storage_ready": true`.
2. Mở `https://giamsatgiaothong.pages.dev` trên laptop & điện thoại:
   - Tra cứu thử biển số `12H-019.21` ở chế độ khách.
   - Đăng nhập **Admin** (`/admin`) kiểm tra Hồ sơ vi phạm (`#82`–`#86`) và mở sẵn 1 video ngắn (`ClipVuot.mp4`) để trình diễn phân tích AI.
3. Nếu cần deploy lại Modal từ nhánh đóng băng `deploy/modal-backend`:
   ```powershell
   $env:TRAFFIC_AI_MODAL_ENV = "staging"
   .\.venv\Scripts\modal.exe deploy modal_app.py
   ```

### 5.2. Phương án Local Fallback (nếu mất mạng Internet hoặc hết credit Modal)
- Backend Waitress cục bộ vẫn được giữ nguyên (`D:\ADMIN\Documents\Giamsatgiaothong\runtime_tmp\autostart\start_traffic_ai.bat`), chạy độc lập tại `http://127.0.0.1:5000` (hỗ trợ đầy đủ cả Live Webcam laptop).
- Bản sao lưu SQLite mới nhất sẵn sàng tại `backups/traffic_evidence_final_freeze_20261205_220140.db`.
