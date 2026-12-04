# TASK 33C — PHÂN TÍCH NGUYÊN NHÂN GỐC (ROOT CAUSE ANALYSIS)

**Ngày nghiệm thu:** 28/11/2026  
**Kiến trúc:** Hybrid YOLO11n + CBAM (Layer 17) gồm **đầy đủ 4 mô hình YOLO-A (xe), YOLO-B (đèn), YOLO-C (biển số), YOLO-D (vạch dừng `segment`)** + Event Gate + Tesseract OCR (bảo toàn 4 checkpoint gốc `models/yoloA..D/best.pt`; chi tiết kiểm chứng từng model xem `TASK33C_FOUR_MODEL_VERIFICATION.md`).

---

## 1. P0 — Lỗi `Lỗi hệ thống nội bộ khi xử lý yêu cầu` trên `/admin#nhan-dien-ai` (HTTP 500)

### Triệu chứng thực tế
Khi cán bộ Admin đăng nhập tại `/admin#nhan-dien-ai` và bấm **Xử lý** (`POST /api/upload`), giao diện trả về HTTP `500` với thông báo `"Lỗi hệ thống nội bộ khi xử lý yêu cầu."` và không sinh video kết quả (xảy ra 4 lần liên tiếp trong log server `task-4913.log` lúc `21:04:03` và `21:05:22–21:05:24`, trace IDs `dc0f664888`, `5020a74429`, `179b70bcbc`, `cf25447e2f`).

### Bằng chứng Traceback gốc (`task-4913.log` dòng 600–872)
```text
File "...\app.py", line 6096, in upload_file
  mode = str(request.form.get("mode", "analysis") or "analysis").strip().lower()
File "...\werkzeug\formparser.py", line 400, in parse
  _write(event.data)
File "...\tempfile.py", line 724, in rollover
  newfile.write(file.getvalue())
OSError: [Errno 28] No space left on device
127.0.0.1 - - [28/Nov/2026 21:05:24] "POST /api/upload HTTP/1.1" 500 -
```

### Nguyên nhân gốc
1. Ổ hệ thống **`C:` chỉ còn `0.04 GB` (`~40 MB`) trống** (trong khi ổ workspace **`D:` còn `234.31 GB` trống**).
2. Khi Werkzeug phân tích dữ liệu `multipart/form-data` tại `POST /api/upload`, `tempfile.SpooledTemporaryFile` xả bộ đệm ra thư mục tạm mặc định `C:\Users\ADMIN\AppData\Local\Temp`, gặp ngay **`OSError: [Errno 28] No space left on device`**.
3. `pytesseract` cũng sử dụng `tempfile.gettempdir()` cho mỗi lần gọi `tesseract.exe`, nên khi chuyển thư mục tạm sang đường dẫn có dấu tiếng Việt (`D:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ\runtime_tmp`), `tesseract.exe` trên Windows không mở được đường dẫn Unicode và phát sinh `ocr_exception`.

### Giải pháp đã triển khai (`app.py`)
1. Thêm `_resolve_ascii_runtime_tmp_dir()` ngay khi khởi động `app.py`, tự động trỏ `TMP`, `TEMP`, `TMPDIR` và `tempfile.tempdir` sang thư mục **thuần ASCII trên cùng ổ đĩa workspace** (`D:\traffic_ai_tmp` — còn `234.31 GB` trống).
2. Cập nhật `handle_internal_server_error` phân biệt `errno.ENOSPC` (trả HTTP `507` với thông báo rõ nguyên nhân đĩa tạm thay vì lỗi 500 chung chung).
3. Bổ sung vòng lặp retry `PermissionError` (`WinError 5`) trong `transcode_video_for_web()` khi thay thế tệp `_h264.mp4 -> .mp4` trên Windows.

---

## 2. Nguyên nhân tỷ lệ nhận diện video giảm từ `3/6` xuống `2/5`

Kiểm tra mốc thời gian các tệp trong `uploads/` từ phiên thử nghiệm của người dùng (`20:59–21:05`):
- `20:59:42`: `388` → `NEEDS_CONFIRMATION` (fail-closed đúng thiết kế)
- `21:00:23`: `398` → `AUTO_CONFIRMED`, 1 vi phạm ô tô
- `21:02:03`: `410` → `AUTO_CONFIRMED`, 1 vi phạm ô tô
- `21:04:27`: `420` → `NEEDS_CONFIRMATION` (fail-closed đúng thiết kế)
- `21:05:22–21:05:24`: Video thứ 5 (`428` — vốn là video `AUTO_CONFIRMED`) **bị crash HTTP 500 `ENOSPC`** ngay lúc upload.

=> **Không có sự suy giảm thuật toán hay model AI.** Sau khi vá `D:\traffic_ai_tmp`, kiểm thử lại qua đúng endpoint Admin `POST /api/upload` (`mode="monitoring"`) cho kết quả **`6/6` HTTP 200, `0` lỗi 500, khôi phục đủ `3/6` `AUTO_CONFIRMED` (`398`, `410`, `428`) + `3/6` fail-closed `NEEDS_CONFIRMATION` (`388`, `420`, `Download.mp4`)**.

---

## 3. Nguyên nhân ảnh ô tô `61K-102.75` và 3 video `398`, `410`, `428` vẫn ra `UNKNOWN`

### 3.1. Ảnh tĩnh `61K-102.75` (`858×611 px`) — Hai lớp nguyên nhân độc lập
1. **Lớp nghiệp vụ (Event Gate):** Ảnh giao lộ đơn khung hình (`INTERSECTION_SCENE`) đồng thời có đèn Đỏ và đèn Xanh (`NEEDS_GEOMETRY_REVIEW`), không có bằng chứng chuỗi thời gian (`temporal_evidence=False`), nên hệ thống chủ động khóa YOLO-C/OCR (`GATED_OFF_REQUIRES_VIOLATION_CONFIRMED`).
2. **Lớp giới hạn vật lý độ phân giải của Tesseract OCR:** Khi chạy trực tiếp YOLO-A + YOLO-C trên ảnh này:
   - YOLO-A phát hiện ô tô (`conf=0.9273`, crop `120×122 px`).
   - YOLO-C phát hiện biển số (`conf=0.5949`, crop có padding `59×30 px`, vùng biển số thực bên trong chỉ **`~28×15 px`**, tương đương **7–8 pixel chiều cao mỗi dòng ký tự** cho 2 dòng `61K` / `102-75`).
   - Kiểm chứng thực nghiệm (`test_tight_plate_ocr.py`):
     - Crop YOLO-C gốc (`59×30 px`): `raw_ocr='LL'`, `conf=0.19` → `UNKNOWN`.
     - Cắt sát thủ công từng dòng (`28×8 px`) và phóng to `6x Lanczos4` + viền trắng: Tesseract LSTM (`--psm 7 --oem 3`) trả về **`TOP=''`, `BOT=''`**.
   - **Kết luận khoa học:** Chiều cao ký tự `7–8 px` nằm dưới ngưỡng giải mã vật lý của Tesseract 5 LSTM (~16–20 px/ký tự). Mắt người đọc được nhờ tri thức ngữ cảnh biển số 2 dòng Việt Nam, nhưng Tesseract không thể đọc mà không dùng mô hình neural OCR chuyên biệt hoặc suy diễn giả tạo (đều bị cấm trong phạm vi Task 33C).

### 3.2. Các video ô tô trong workspace (`398`, `410`, `428`, `Hàng loạt phương tiện vi phạm.mp4`)
Quét toàn bộ khung hình bằng `diag_car_plates.py` cho thấy:
- `398`: Crop biển số ô tô lớn nhất toàn video (`f48`, `88×44 px`) bị nhòe nén H.264 nặng — ngay cả mắt người cũng không đọc được ký tự.
- `410`: Biển số trắng bị lóa sáng phía trên biển phụ xanh `"TẬP LÁI"` — `0` phát hiện YOLO-C tin cậy trên biển thật.
- `428`: Crop biển số ô tô lớn nhất toàn video (`f66`, `61×32 px`) bị nhòe chuyển động hoàn toàn — mắt người cũng không đọc được.
- `Hàng loạt phương tiện vi phạm.mp4`: Crop lớn nhất (`f300`, `78×46 px`, biển thật bên trong `~27×16 px`, 7–8 px/dòng) — Tesseract trả `raw_ocr='CE'` → `UNKNOWN`.

**Hệ thống bảo toàn 0% False Acceptance Rate (0% FAR)**: khi ảnh/video không đủ độ phân giải vật lý, hệ thống trả về `UNKNOWN` kèm ảnh crop biển số để cán bộ hậu kiểm, tuyệt đối không bịa biển số.
