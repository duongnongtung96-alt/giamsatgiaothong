# MODAL CONCURRENCY & PERSISTENCE AUDIT

- **Phạm vi:** `modal_app.py` phối hợp với `app.py` (không sửa logic nhận diện, database schema hay API contract)
- **Nhánh:** `deploy/modal-backend`
- **Ngày audit:** `2026-12-05`

---

## 1. Các lỗi Concurrency & Persistence phát hiện trong bản `modal_app.py` đầu tiên

| # | Vấn đề | Mức độ | Phân tích kỹ thuật từ mã nguồn thực tế |
|---|---|---|---|
| **1** | **`@modal.concurrent(max_inputs=16)` gây tranh chấp SQLite write (`database is locked`)** | **CAO** | `app.py:get_db_connection()` gọi `sqlite3.connect(DB_PATH)` với timeout mặc định `5.0s`, không có write lock cấp ứng dụng. Các route ghi HTTP (`POST /api/violations`, `POST /api/admin/violations/<id>/review`, `DELETE /api/admin/violations/<id>`, `POST/PUT/DELETE /api/camera-zones`) **không giữ `INFERENCE_LOCK`**. Nếu 16 HTTP input chạy song song trên network-backed Modal Volume, hai giao dịch ghi SQLite hoặc 1 HTTP write + 1 `volume.commit()` có thể xung đột gây `OperationalError: database is locked`. |
| **2** | **`after_request` giữ `INFERENCE_LOCK` làm treo response `POST /api/upload` & `confirm-geometry`** | **CAO** | `POST /api/upload` và `POST /api/jobs/<id>/confirm-geometry` khởi chạy `threading.Thread(..., daemon=True)` rồi trả HTTP response ngay. Thread nền lập tức giữ `INFERENCE_LOCK` trong suốt 10–180 giây xử lý video. Bản cũ gọi `with traffic_app.INFERENCE_LOCK: data_volume.commit()` ngay trong `after_request`, khiến HTTP response bị chặn đến khi hết video (nguy cơ timeout Cloudflare proxy). |
| **3** | **Bỏ sót commit dữ liệu từ background thread (video kết quả, evidence, SQLite violation)** | **CAO** | Nếu `after_request` của `POST /api/upload` chạy trước khi thread nền xử lý xong, `data_volume.commit()` chỉ commit file input. Sau đó thread nền ghi `results/web_outputs/*`, `evidence/*` và gọi `record_violation()` vào SQLite rồi đổi `JOB_STATUS[id]["status"] = "done"`. Client chỉ gọi `GET /api/jobs/<id>` nên `after_request` không bao giờ commit lại — nếu container restart bất thường, toàn bộ kết quả & hồ sơ mới có thể mất. |
| **4** | **`commit_lock.acquire(blocking=False)` âm thầm bỏ qua commit khi trùng thời điểm** | **TRUNG BÌNH** | Khi 2 request ghi nối tiếp nhau, request thứ hai gặp `commit_lock.acquire(blocking=False) == False` sẽ return ngay và **không bao giờ** đẩy dữ liệu mới ghi lên Modal Volume. |
| **5** | **Thiếu `data_volume.reload()` lúc khởi động container** | **TRUNG BÌNH** | Khi container khởi động lại sau restart hoặc sau khi chủ dự án cập nhật DB bằng `modal volume put`, cần gọi `data_volume.reload()` 1 lần duy nhất trước khi mở SQLite (và tuyệt đối không reload khi đang ghi). |

---

## 2. Kiểm tra an toàn từng luồng dữ liệu

| Luồng | Trạng thái sau khi sửa | Cơ chế bảo vệ |
|---|---|---|
| **HTTP Concurrency** | **An toàn (Tuần tự)** | Đặt `MAX_INPUTS=1` (`@modal.concurrent(max_inputs=1)`) kết hợp `max_containers=1` cho staging ban đầu. Hai HTTP request không bao giờ chạy song song → loại bỏ hoàn toàn HTTP-vs-HTTP race condition trên SQLite, `JOB_STATUS`, `UPLOAD_JOB_CONTEXTS`, `PUBLIC_UPLOAD_RATE_BUCKETS`. |
| **Async Upload & Polling (`POST /api/upload` → `GET /api/jobs/<id>`)** | **An toàn, không bị chặn** | `POST /api/upload` và `/confirm-geometry` được nhận diện là async launcher → chỉ bật cờ `commit_needed.set()` mà **không** chờ `INFERENCE_LOCK`, trả response ngay trong ~50ms để giải phóng slot HTTP duy nhất cho `GET /api/jobs/<id>`. |
| **Ghi Evidence + SQLite trong thread nền** | **An toàn, không mất dữ liệu** | Thread nền giữ `INFERENCE_LOCK` trong toàn bộ `run_uploaded_job` / `run_confirmed`. Daemon `_volume_commit_worker` theo dõi cờ `commit_needed` và phát hiện mọi job mới đạt trạng thái kết thúc (`done`, `needs_confirmation`, `error`, `cancelled`) qua `JOB_STATUS_LOCK`, sau đó mới acquire `INFERENCE_LOCK` + `commit_lock` để gọi `data_volume.commit()` — bảo đảm không bao giờ commit giữa chừng khi đang ghi file/DB và không bỏ sót kết quả background job. |
| **HTTP Write đồng bộ (`review`, `delete`, `camera-zones`, `POST /api/violations`)** | **An toàn, không rơi commit** | Nếu `INFERENCE_LOCK` đang rảnh, commit đồng bộ ngay trong `after_request` dưới `commit_lock` + `INFERENCE_LOCK`. Nếu `INFERENCE_LOCK` đang bận xử lý video nền, bật cờ `commit_needed.set()` để `_volume_commit_worker` commit ngay khi `INFERENCE_LOCK` được nhả (xóa cờ trước khi commit để mọi ghi mới phát sinh trong lúc commit đều kích hoạt vòng commit kế tiếp). |
| **SQLite Journal Mode & Integrity** | **An toàn** | Startup gọi `data_volume.reload()` 1 lần trước khi mở DB, kiểm tra `PRAGMA integrity_check == ok`, và tự chuyển về `PRAGMA journal_mode=DELETE` nếu phát hiện `WAL` (tránh file `-shm` không an toàn trên network volume). |

---

## 3. Giới hạn còn lại cần lưu ý
- Trong khoảng thời gian một background `confirm-geometry` đang gọi `record_violation()` ghi 1 dòng SQLite, nếu Admin đồng thời gửi 1 request ghi DB khác (ví dụ lưu `camera_zones`), SQLite dựa vào busy timeout mặc định `5s` của `sqlite3.connect(DB_PATH)` (đủ cho giao dịch ghi đơn lẻ <50ms, nhưng nếu sau này tăng `max_inputs > 1` cần cân nhắc bổ sung `timeout=30` hoặc chuyển sang PostgreSQL managed).
- Chưa deploy staging và chưa thay đổi Cloudflare production `BACKEND_ORIGIN`.

---

## 4. Audit bổ sung: Lifecycle & Graceful Shutdown

### 4.1. Rủi ro phát hiện trước khi bổ sung
1. **Daemon `_volume_commit_worker` có thể bị ngắt đột ngột khi Modal scaledown/shutdown:**
   - Vì `daemon=True` và không có `shutting_down` event + `atexit`/`SIGTERM` hook, khi container nhận tín hiệu dừng, Python có thể kết thúc ngay trong lúc `data_volume.commit()` đang chạy hoặc khi `commit_needed` vẫn còn dữ liệu bẩn chưa flush.
2. **Đánh dấu `committed_job_states` quá sớm (trước khi `commit()` thành công):**
   - Bản trước cập nhật `committed_job_states[jid] = sig` ngay trong hàm phát hiện trước khi `data_volume.commit()` hoàn tất. Nếu `commit()` lỗi hoặc bị cắt giữa chừng, job đã bị coi như đã commit.
3. **Báo `status: "done"` cho client trước khi Volume commit thành công:**
   - Khi `app.py` đổi `JOB_STATUS[jid]["status"] = "done"` trong RAM, client gọi `GET /api/jobs/<id>` có thể nhận `"done"` trước khi `_volume_commit_worker` kịp gọi `data_volume.commit()`.
4. **Trạng thái job bị mất trong RAM khi container restart giữa chừng:**
   - `JOB_STATUS`, `UPLOAD_JOB_CONTEXTS`, `UPLOAD_JOB_RUNTIME` chỉ nằm trong RAM. Nếu container bị restart trong lúc job đang chạy (`queued`/`processing`), toàn bộ dict RAM bị xóa trống.

### 4.2. Cơ chế đã bổ sung trong `modal_app.py` (không sửa `app.py`)
1. **Graceful Shutdown (`shutting_down` + `atexit` + `SIGTERM`):**
   - Khi nhận `SIGTERM` hoặc `atexit`, bật `shutting_down.set()` → `@flask_app.before_request` từ chối ngay các request ghi/upload mới bằng **`HTTP 503`** (`code: "server_shutting_down"`), đồng thời `/api/health` báo `ok: false, shutting_down: true`.
   - Chờ `commit_worker.join(timeout=5.0)` hoàn tất vòng commit đang chạy.
   - Nếu còn dữ liệu bẩn (`commit_needed` hoặc terminal jobs chưa commit), chờ tối đa `20.0s` để lấy `INFERENCE_LOCK` (non-blocking poll mỗi `0.25s`).
   - **Tuyệt đối không commit khi đang ghi:** Chỉ gọi `data_volume.commit()` cuối cùng nếu lấy được `INFERENCE_LOCK`. Nếu hết `20.0s` mà inference/background thread vẫn đang giữ `INFERENCE_LOCK`, **bỏ qua commit cuối** và ghi log `ERROR` rõ ràng để bảo vệ tính toàn vẹn DB & evidence.
2. **Chỉ ghi nhận `committed_job_states` SAU khi `data_volume.commit()` thành công:**
   - Đã tách `_snapshot_uncommitted_terminal_jobs()` (chỉ đọc) khỏi việc cập nhật `committed_job_states` (chỉ thực hiện sau khi `data_volume.commit()` không ném lỗi).
3. **Durable-Done Gate trên `GET /api/jobs/<job_id>`:**
   - Trong `after_request`, nếu response trả `status == "done"` nhưng `(job_id, result_filename)` chưa có trong `committed_job_states`: thử commit đồng bộ ngay nếu `INFERENCE_LOCK` rảnh; nếu không thể commit (hoặc `commit()` lỗi), ghi log `ERROR`, bật `commit_needed.set()` và giữ response ở `status: "processing", progress: 99, message: "Đang đồng bộ dữ liệu bền vững lên lưu trữ..."` — **không bao giờ báo `done` khi dữ liệu chưa được lưu bền vững**.
4. **Xử lý khi container khởi động lại giữa lúc có job đang chạy:**
   - Sau restart, `JOB_STATUS` trong RAM rỗng nên `GET /api/jobs/<job_id>` trả **`HTTP 404`** (`"Không tìm thấy tác vụ."`), **không bao giờ báo sai thành `"done"`**.
   - Các hồ sơ vi phạm và evidence của những job trước đó đã commit vẫn tồn tại đầy đủ nhờ `data_volume.reload()` khi khởi động.

### 4.3. Rủi ro còn lại & Đề xuất cho giai đoạn sau Staging
- **Rủi ro nền tảng với `@modal.wsgi_app()` function-based:** Trên Modal, tín hiệu `SIGTERM` đôi khi được xử lý bởi lớp ASGI/WSGI wrapper trước khi tới handler Python; nếu cần lifecycle hook gốc mạnh hơn từ Modal runtime khi lên production, **đề xuất** chuyển `flask_backend` sang dạng `@app.cls(...)` với `@modal.exit()` (nhưng chưa cần đổi trong staging ban đầu).
- **Rủi ro mất tiến độ job đang chạy khi container bị kill đột ngột (OOM/preemption):** Vì `JOB_STATUS` nằm trong RAM, job đang chạy dở sẽ trả `404` và người dùng cần tải lại video. Nếu sau này muốn khôi phục trạng thái job qua restart, cần bảng `jobs` trong DB (không thực hiện lúc này để giữ nguyên schema DB đã nghiệm thu).
