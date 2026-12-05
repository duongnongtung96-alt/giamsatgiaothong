# MODAL STAGING READINESS REPORT

- **Dự án:** Hệ thống Giám sát Phương tiện Vượt Đèn Đỏ AI
- **Nhánh:** `deploy/modal-backend` (`main` không thay đổi)
- **Ngày kiểm thử:** `2026-12-05`
- **Môi trường kiểm thử:** Cô lập hoàn toàn bằng Volume giả lập (`FakeVolume`) và SQLite tạm (`tempfile.TemporaryDirectory`) — **không đụng dữ liệu production** (`data/traffic_evidence.db`), **không sửa logic AI / DB schema / Cloudflare**.

---

## 1. Bảng kết quả kiểm thử cuối trước Staging (8/8 PASS)

| # | Hạng mục kiểm thử | Trạng thái | Kết quả thực tế & Bằng chứng |
|---|---|---|---|
| **1** | **Durable-Done Gate** (chỉ báo `done` sau khi Volume commit thành công) | **PASS** | `GET /api/jobs/job_ok_1` trả `HTTP 200`, `status: "done"` sau khi `data_volume.commit()` chạy thành công (`commits_delta = 1`). |
| **2** | **Giả lập Volume commit thất bại** (không báo `done` giả) | **PASS** | Khi `data_volume.commit()` ném `RuntimeError("Simulated Modal Volume commit I/O failure")`, `GET /api/jobs/job_fail_2` ghi log `ERROR` và trả `HTTP 200` với `status: "processing"`, `progress: 99`, `message: "Đang đồng bộ dữ liệu bền vững lên lưu trữ..."` — tuyệt đối không báo `done` giả. |
| **3** | **Giả lập inference giữ `INFERENCE_LOCK` khi shutdown** (không commit giữa chừng) | **PASS** | Thread nền giữ `INFERENCE_LOCK` khi gọi `_graceful_shutdown("SIGTERM", 0.8)` → chờ hết timeout (`1.015s`), ghi log `ERROR: INFERENCE_LOCK still held... skipping final Volume commit`, `commits_during_locked_shutdown = 0`. |
| **4** | **Dirty flag với nhiều lần ghi liên tiếp** (không bỏ sót commit) | **PASS** | Khi ghi 2 (`job_seq_4b`) xảy ra trong lúc commit 1 (`job_seq_4a`) đang tạm dừng giữa chừng (`commit1_paused = true`), sau khi nhả commit 1, `_volume_commit_worker` tiếp tục chạy commit 2 (`commits_delta = 2`), không rơi bất kỳ ghi nào. |
| **5** | **`SIGTERM` và `atexit` không deadlock / không double-commit** | **PASS** | Gọi `_graceful_shutdown("atexit")` ngay sau `_graceful_shutdown("SIGTERM")` trả về ngay trong `0.0s`, `extra_commits = 0`, không deadlock. |
| **6** | **Giả lập Restart** (dữ liệu đã commit vẫn còn; job chạy dở không báo `done`) | **PASS** | Sau khi xóa `JOB_STATUS` trong RAM và gọi `data_volume.reload()`, bản ghi SQLite đã commit (`51A-888.88`, `pending`) vẫn nguyên vẹn; `GET /api/jobs/job_inflight_6` trả **`HTTP 404`**, không bao giờ báo sai thành `done`. |
| **7** | **Request ghi mới nhận `HTTP 503` khi đang shutdown** | **PASS** | Trong trạng thái `shutting_down`, `POST /api/upload` → **`HTTP 503`** (`code: "server_shutting_down"`), `POST /api/violations` → **`HTTP 503`**, `GET /api/health` → `ok: false`, `shutting_down: true`. |
| **8** | **`verify_modal_env.py` + Toàn bộ 390 regression tests** | **PASS** | `scripts/verify_modal_env.py` thoát `0` (`ok: true`, 4/4 checkpoint khớp SHA-256, `ultralytics==8.4.208` có CBAM layer 17, `core_ready=true`, `optional_stop_line_ready=true`, nạp `0.619s`, `ffmpeg=true`, `tesseract=true`, SQLite `integrity_check=ok`). `unittest discover -s tests -p "test_*.py"`: **390 PASS / 0 FAIL / 0 ERROR / 3 SKIP** (`393 tests` trong `33.655s`). |

---

## 2. Xác nhận tuân thủ an toàn
- Không chỉnh sửa `app.py`, `source/*`, `models/*/best.pt`, `data/traffic_evidence.db`, `templates/*`, `functions/*` hay cấu hình Cloudflare production.
- Không tạo/xóa Modal Secret tự động; chưa deploy lên Modal.

---

## 3. Kết luận

**TRẠNG THÁI: READY FOR STAGING DEPLOYMENT (8/8 PASS — DỪNG CHỜ PHÊ DUYỆT)**

Hệ thống Modal adapter (`modal_app.py`) đã đạt toàn bộ 8 tiêu chí kiểm thử trước staging. Sau khi bạn tạo Volume staging (`traffic-ai-staging-data`), tạo Secret (`traffic-ai-secrets`) và xác nhận phê duyệt, có thể tiến hành deploy staging theo `docs/MODAL_DEPLOYMENT.md`.
