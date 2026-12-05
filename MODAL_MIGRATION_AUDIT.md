# MODAL MIGRATION AUDIT (GIAI ĐOẠN 1 — AUDIT CHỈ ĐỌC)

- **Dự án:** Hệ thống Giám sát Phương tiện Vượt Đèn Đỏ AI
- **Repository:** `https://github.com/duongnongtung96-alt/giamsatgiaothong`
- **Branch làm việc:** `deploy/modal-backend` (`main` không bị chỉnh sửa)
- **Ngày kiểm tra:** `2026-12-05`
- **Trạng thái Modal CLI:** Đã cài `modal==1.7.0`, đã xác thực profile `duongnongtung96-alt` (hiện có `0` Volume, `0` Secret).

---

## 1. Thành phần đã kiểm tra

| Thành phần | Kết quả audit | Ghi chú tương thích Modal |
|---|---|---|
| `app.py` (7,668 dòng) | Đã đọc toàn bộ khởi tạo path, env vars, `load_models()`, `LoadedModels`, SQLite, routes, locks | **Sẵn sàng cấu hình qua env vars** (`TRAFFIC_AI_DB_PATH`, `TRAFFIC_AI_UPLOAD_DIR`, `TRAFFIC_AI_OUTPUT_DIR`, `TRAFFIC_AI_TMP_DIR`, `TRAFFIC_AI_SECRET_KEY`, `TRAFFIC_AI_COOKIE_SECURE`, `TRAFFIC_AI_COOKIE_SAMESITE`, `TRAFFIC_AI_CORS_ORIGINS`, `TRAFFIC_AI_MAX_UPLOAD_MB`) — **không cần sửa logic nghiệp vụ trong `app.py`**. |
| `source/` (16 module) | Đã kiểm tra `model_config.py`, `violation_engine.py`, `crossing_gate.py`, `plate_validator.py`, `media_analysis.py`, `camera_config_service.py`, `violation_record_service.py`, `live_camera.py` | Toàn bộ thuần Python/NumPy/OpenCV/SQLite, chạy trực tiếp trên Linux. |
| `templates/` & `static/` | `templates/index.html` (`104,143 B`), `static/demo-illustration.svg` (`1,312 B`) | Nhẹ, đóng gói thẳng vào Modal image. |
| `functions/` | `functions/_proxy.js`, `api/[[path]].js`, `uploads/[[path]].js`, `results/[[path]].js` | Đã hỗ trợ `env.BACKEND_ORIGIN`, giữ `Set-Cookie`, `X-Forwarded-Proto/Host`, rewrite `Location` — chỉ cần đổi `BACKEND_ORIGIN` sau khi được phê duyệt. |
| `data/traffic_evidence.db` | SQLite (`90,112 B`): `violations` (6), `camera_zones` (132), `admin_accounts` (1) | Journal mode mặc định `DELETE` (an toàn hơn `WAL` trên network volume khi chỉ có 1 writer). |
| `models/yoloA..D/best.pt` | Tất cả 4 file là trọng số PyTorch thật (`is_lfs=False`) | Đã xác minh SHA-256 đầy đủ ở mục 2. |

---

## 2. Xác minh Checkpoint & Tương thích CBAM trên Linux

### 2.1. Kiểm tra trọng số & SHA-256
| Model | Vai trò | File | Kích thước | Git LFS? | SHA-256 thực tế | Đối chiếu nghiệm thu |
|---|---|---|---|---|---|---|
| **YOLO-A** | Vehicle (`bus, car, motorbike, truck`) | `models/yoloA/best.pt` | `5,485,515 B` | Không | `af0d61101f345b0034e2444514a20e2dc1c6c0608b5d5c58d7f54ce4c8197dc7` | Khớp 100% `training_results/yoloA/YOLO_A_Hybrid_CBAM_50K_20261130_171153/training_run/weights/best.pt` (bản 50K mới nhất thay bản 34C cũ) |
| **YOLO-B** | Signal (`green, red, yellow`) | `models/yoloB/best.pt` | `5,482,699 B` | Không | `e1a3490112b73544aaad8d0960c1c7d46185338b0a1fcaeed24d6caa3a44c2f0` | Khớp 100% `FINAL_HYBRID_YOLO11_CBAM_RELEASE.md` (`E1A3490112B73544`) |
| **YOLO-C** | Plate (`license_plate`) | `models/yoloC/best.pt` | `5,481,035 B` | Không | `41652fc8a0c83e675df6f29f60e3f63746fb841c0bba65f72bfcfd6045e9077d` | Khớp 100% `FINAL_HYBRID_YOLO11_CBAM_RELEASE.md` (`41652FC8A0C83E67`) |
| **YOLO-D** *(tùy chọn)* | Stop-line (`stop_line`, `segment`) | `models/yoloD/best.pt` | `6,016,277 B` | Không | `68575df006a5d0a60693bd22418727d80735664545ecafcfba955f24e95aa066` | Khớp 100% `FINAL_HYBRID_YOLO11_CBAM_RELEASE.md` (`68575DF006A5D0A6`) |

### 2.2. Kiểm tra CBAM
- **Vị trí mã nguồn CBAM:** Nằm trực tiếp trong package **`ultralytics==8.4.208`** tại `ultralytics/nn/modules/conv.py` (`class CBAM(nn.Module)` gồm `ChannelAttention` và `SpatialAttention`). Không dùng file monkey-patch ngoài.
- **Cách đăng ký/xác thực:** `app.py` gọi `YOLO(str(spec.checkpoint))` rồi kiểm tra `validate_class_mapping(model, spec.classes)` và `validate_cbam_compatibility(model, expected_layer=17)` trong `source/model_config.py`.
- **Tái tạo trên Modal Linux:** Khóa cứng `ultralytics==8.4.208` + cài `torch==2.15.0` (CUDA wheel tương thích GPU T4 trên Modal) + `torchvision==0.29.2`, đồng thời chạy bước kiểm tra CBAM layer 17 ngay trong quá trình build image / startup validation.
- **File cấu hình kiến trúc CBAM cần kèm trong image:** `models/yoloD/yolo11n-seg-cbam.yaml` (được `source/model_config.py` kiểm tra đường dẫn cho YOLO-D) và các YAML `yolo11n_cbam_*.yaml` nếu cần tham chiếu.

---

## 3. Phân tích đường dẫn ổ đĩa, trạng thái RAM, Cookie & Tác vụ dài

### 3.1. Đường dẫn file local trong `app.py`
| Biến trong `app.py` | Mặc định local | Biến môi trường ghi đè | Ánh xạ trên Modal |
|---|---|---|---|
| `DB_PATH` | `data/traffic_evidence.db` | `TRAFFIC_AI_DB_PATH` | `/mnt/traffic-ai-data/database/traffic_evidence.db` |
| `UPLOAD_DIR` | `uploads/` | `TRAFFIC_AI_UPLOAD_DIR` | `/mnt/traffic-ai-data/uploads` |
| `OUTPUT_DIR` | `results/web_outputs/` | `TRAFFIC_AI_OUTPUT_DIR` | `/mnt/traffic-ai-data/web_outputs` |
| Evidence (`OUTPUT_DIR/evidence`) | `results/web_outputs/evidence/` | *(dưới `OUTPUT_DIR`)* | Symlink `/mnt/traffic-ai-data/web_outputs/evidence -> /mnt/traffic-ai-data/evidence` |
| `RUNTIME_TMP_DIR` | `D:\traffic_ai_tmp` / `runtime_tmp` | `TRAFFIC_AI_TMP_DIR` | `/tmp/traffic_ai_tmp` (ổ cục bộ nhanh, không ghi lên Volume) |
| `TRAFFIC_AI_FONT` | Tự dò font Windows | `TRAFFIC_AI_FONT` | `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf` |

### 3.2. Biến trạng thái chỉ tồn tại trong RAM
- `JOB_STATUS`, `JOB_STATUS_LOCK` (trạng thái xử lý upload video/ảnh)
- `UPLOAD_JOB_CONTEXTS`, `UPLOAD_JOB_RUNTIME` (bối cảnh geometry & runtime của job đang chờ xác nhận)
- `INFERENCE_LOCK` (`threading.RLock`, tuần tự hóa inference để không tràn VRAM)
- `PUBLIC_UPLOAD_RATE_BUCKETS`, `PUBLIC_UPLOAD_RATE_LOCK` (giới hạn 5 upload / 60s cho khách)
- `LIVE_CAMERA_STREAM`, `LIVE_CAMERA_STREAMS`, `LIVE_CAMERA_CONTEXT`, `LIVE_CAMERA_RUNTIME_MANAGER`
- `@lru_cache(maxsize=1)` trên `load_models()`

**Hệ quả kiến trúc bắt buộc:** Vì cả SQLite trên Modal Volume lẫn `JOB_STATUS` / `UPLOAD_JOB_CONTEXTS` đều không chia sẻ RAM giữa nhiều container, Modal **bắt buộc khóa `max_containers=1`** kết hợp `@modal.concurrent(max_inputs=16)` trong giai đoạn 1.

### 3.3. Endpoint cần Session / Cookie
- `POST /api/login`, `GET /api/auth/status`, `GET /api/logout`
- Toàn bộ `/api/admin/*`, `GET/POST /api/violations`, `/api/camera-zones*`, `/api/live-camera/*`
- `POST /api/upload` (lưu whitelist job công khai vào Flask session)
- **Yêu cầu cấu hình trên Modal:** `TRAFFIC_AI_SECRET_KEY` (từ Modal Secret, ổn định qua restart), `TRAFFIC_AI_COOKIE_SECURE=1`, `TRAFFIC_AI_COOKIE_SAMESITE=Lax` (khi đi qua same-origin proxy `giamsatgiaothong.pages.dev`), `TRAFFIC_AI_CORS_ORIGINS=https://giamsatgiaothong.pages.dev`, bọc `ProxyFix(x_for=1, x_proto=1, x_host=1, x_prefix=1)`.

### 3.4. Endpoint xử lý lâu / phụ thuộc filesystem
- `POST /api/upload` + `POST /api/jobs/<id>/confirm-geometry` (chạy thread nền, thời gian xử lý video tối đa ~180s video → cấu hình `timeout=600` trên Modal).
- `GET /uploads/<path>`, `GET /results/<path>`, `GET /api/admin/violations/<id>/evidence`, `GET /api/admin/violations/<id>/report.pdf` (đọc trực tiếp từ Volume).

---

## 4. Rủi ro tương thích & Chức năng không tương thích môi trường Cloud

| Hạng mục | Mức độ | Phân tích & Phương án xử lý |
|---|---|---|
| **Local USB/Laptop Webcam (`/api/live-camera/devices`, `/api/live-camera/start` với index `0/1`)** | **Không tương thích Cloud** | Container Modal trên cloud không có phần cứng webcam vật lý. Endpoint vẫn tồn tại an toàn (trả danh sách rỗng hoặc lỗi thiết bị rõ ràng), không làm crash backend. Chỉ RTSP/HTTP stream công khai mới mở được từ cloud. |
| **SQLite trên Modal Volume** | **Trung bình – Cần kỷ luật** | Modal Volume là hệ thống tệp mạng phân tán: nhiều container ghi cùng lúc sẽ gây hỏng DB. **Giải pháp:** khóa cứng `max_containers=1`, giữ journal mode `DELETE` (tránh WAL `-shm`), gọi `volume.commit()` đồng bộ **chỉ sau khi** request ghi DB / ghi evidence kết thúc (dưới lock, không bao giờ commit khi đang ghi dở). Nếu về sau cần mở rộng nhiều container, đề xuất chuyển sang **PostgreSQL managed (Neon/Supabase)** sau khi được phê duyệt. |
| **Modal Container Scale-to-Zero & In-RAM `JOB_STATUS`** | **Trung bình** | Nếu container tắt do idle trong lúc job nền đang chạy, trạng thái RAM mất. **Giải pháp:** `scaledown_window=300` (5 phút) + chờ hoàn tất job nền trước khi tắt; giữ `min_containers=0` ở staging để tiết kiệm chi phí (có thể đặt `min_containers=1` khi trình diễn bảo vệ để tránh cold start). |
| **PyTorch CUDA vs CPU trên Modal GPU T4** | **Thấp – Cần khóa version** | Local đang chạy `torch==2.15.0+cpu`, trên Modal GPU T4 cần cài wheel CUDA tương thích `torch==2.15.0` + `torchvision==0.29.2` + `ultralytics==8.4.208` và kiểm thử tải CBAM layer 17 trực tiếp trên GPU T4. |
| **OpenCV Headless trên Linux** | **Thấp** | `opencv-python` yêu cầu `libgl1`, `libglib2.0-0`, `libsm6`, `libxext6`, `libxrender1` (hoặc cài `opencv-python-headless==5.0.0.93` + `libglib2.0-0`). Cài đủ system libs (`ffmpeg`, `tesseract-ocr`, `tesseract-ocr-eng`, `fonts-dejavu-core`, `libgl1`, `libglib2.0-0`). |

---

## 5. Dependency cần khóa phiên bản (`modal_requirements.txt`)
- `Flask==3.1.3`
- `Werkzeug==3.1.9`
- `Jinja2==3.1.6`
- `torch==2.15.0`
- `torchvision==0.29.2`
- `ultralytics==8.4.208`
- `ultralytics-thop==2.2.5`
- `opencv-python-headless==5.0.0.93` *(hoặc `opencv-python==5.0.0.93` kèm `libgl1`)*
- `numpy==2.4.6`
- `pillow==13.0.0`
- `pytesseract==0.3.13`
- `lap==0.5.14`
- `psutil==7.2.2`
- `requests==2.34.2`

---

## 6. Danh sách file đóng gói vào Modal Image (tối thiểu, không đưa cả repo)
1. `app.py`
2. `source/` (toàn bộ 16 module `.py`)
3. `templates/index.html`
4. `static/demo-illustration.svg`
5. `models/yoloA/best.pt`
6. `models/yoloB/best.pt`
7. `models/yoloC/best.pt`
8. `models/yoloD/best.pt` *(tùy chọn — nếu thiếu không làm lỗi startup)* + `models/yoloD/yolo11n-seg-cbam.yaml`
9. `scripts/verify_modal_env.py` *(script kiểm tra môi trường, SHA-256 và CBAM)*

**Tuyệt đối không đóng gói vào image:** `.git/`, `.venv/`, `datasets/`, `training_results/`, `backups/`, `uploads/`, `results/`, `data/`, `runtime_tmp/`, `.codex_backups/`.

---

## 7. Kế hoạch kiểm thử & Rollback
- **Kiểm thử local (Giai đoạn 4):**
  1. Model integrity (SHA-256, load YOLO-A/B/C, CBAM layer 17, class mapping, YOLO-D optional).
  2. API & Auth (health `/api/auth/status`, login/logout, session cookie, `/api/violations` 403 guest, `/api/violations/search` 200 guest, upload/job/evidence).
  3. Full AI & unit regression (`python -m unittest discover -s tests -p "test_*.py"`).
  4. Storage backup/restore + Unicode path safety + persistence check.
  5. Performance benchmark (model load time, device, OCR latency).
- **Staging trên Modal (Giai đoạn 5):** Volume staging riêng (`traffic-ai-staging-data`), Secret do chủ dự án tạo thủ công (không tự tạo secret), không dùng DB production, không dừng backend local, không đổi `BACKEND_ORIGIN` production.
- **Rollback tức thì:**
  - Vì `main`, Cloudflare Pages production (`BACKEND_ORIGIN`), backend local (`127.0.0.1:5000`) và database local đều giữ nguyên 100%, rollback chỉ đơn giản là không đổi (hoặc trả lại) `BACKEND_ORIGIN` về URL local tunnel và giữ `start_traffic_ai.bat`. Database trên Modal Volume luôn có bản sao lưu trước mỗi đợt đồng bộ.
