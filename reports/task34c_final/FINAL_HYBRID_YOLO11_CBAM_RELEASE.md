# FINAL_HYBRID_YOLO11_CBAM_RELEASE — PHIÊN BẢN ĐÓNG BĂNG ĐỒ ÁN TỐT NGHIỆP

**Tên đề tài:** Hệ thống Giám sát và Phát hiện Phương tiện Vi phạm Lỗi Vượt Đèn Đỏ Sử dụng Trí Tuệ Nhân Tạo  
**Phiên bản Release:** `v1.0.0-final-freeze (Task 34C Accepted)`  
**Trạng thái:** **`FINAL ACCEPTED — READY TO FREEZE`**

---

## 1. Kiến trúc hệ thống (Frozen Architecture)

**Hybrid YOLO11n + CBAM (Layer 17)** gồm **4 mô hình chuyên biệt** phối hợp trong cùng một pipeline nghiệp vụ khép kín:

1. **`YOLO-A` (Vehicle Detection + ByteTrack):** `models/yoloA/best.pt` (`5.23 MB`, `SHA-256: 576CABAF4DCC3DB5`, task `detect`, `{0: bus, 1: car, 2: motorbike, 3: truck}`) → Spatial Filtering → Monitoring Region → `PreTrackByteTracker`.
2. **`YOLO-B` (Traffic Light Detection + C3 Horizontal ROI + Multi-Aspect Post-Processing):** `models/yoloB/best.pt` (`5.23 MB`, `SHA-256: E1A3490112B73544`, task `detect`, `{0: green, 1: red, 2: yellow}`):
   - **C3 Confirmed Horizontal ROI (`app.py:detect_signals_on_confirmed_roi`):** Khi `roi_w > roi_h * 1.25`, phóng đại giữ tỷ lệ (`target_min_side=256`, `INTER_CUBIC`) + xoay `90° CW` để khớp hình học đèn dọc của `YOLO-B` rồi ánh xạ ngược tọa độ (`Recall IoU>=0.50: 100%`, `Class Acc: 100%`, `FP: 0`).
   - **Multi-Aspect & Anti-FP (`source/signal_aspects.py`):** Tách đèn đỏ hình tròn và mũi tên xanh rẽ phải (`POST_PROCESSING_DERIVED`, không bao giờ để mũi tên xanh ghi đè đèn đỏ); NMS liên lớp (`IoU>=0.35`, `IoS>=0.60`); khử biển báo phản quang.
3. **`YOLO-D` (Stop-line Segmentation + AutoGeometry):** `models/yoloD/best.pt` (`5.74 MB`, `SHA-256: 68575DF006A5D0A6`, task `segment`, `{0: stop_line}`) → `StopLineStabilizer` → `estimate_upload_context` → `CrossingGateRegistry` → `ViolationEngine`.
4. **`YOLO-C` (Event-Gated License Plate Detection + Temporal Median Tesseract OCR):** `models/yoloC/best.pt` (`5.23 MB`, `SHA-256: 41652FC8A0C83E67`, task `detect`, `{0: license_plate}`) — chỉ kích hoạt khi `ViolationEngine` xác nhận vi phạm → `TrackCropBuffer` → `_ocr_multiframe_temporal_median` (`cv2.phaseCorrelate` + adaptive glare filter + `Tesseract 5 LSTM`) → `validate_vietnamese_plate(channel="ocr")` → `Evidence (4/4)` → `SQLite` → `Web UI`.

---

## 2. Tổng hợp kết quả nghiệm thu cuối cùng

- **Video demo chính thức (`datasets/test_videos/Clip-12H-019.21-Vuot.mp4`):**
  - AutoGeometry zero-override: `AUTO_CONFIRMED` (`YOLO-D` Stop-line `(622, 583, 1063, 583)`, `signal_roi (1181, 215, 1290, 434)`).
  - Tín hiệu: `328` frame `red`, `27` frame `yellow`, `0` frame `green` sai; hiển thị tách bạch `Đèn đỏ` + `Rẽ phải →`.
  - Vi phạm: `1` sự kiện duy nhất (`car`, `Track ID 2`, vượt vạch `f180` / `5.999s`, xác nhận `f182` / `6.090s`), `0` FP trên xe bán tải pha đèn vàng.
  - OCR xác thực 100% (vượt kiểm thử che biển số Task 34): `raw_ocr = "12H-019 21"` → **`12H-019.21`** (`ocr_confidence = 0.825`, `format_valid`, `province_code = 12`).
  - Bằng chứng: Đủ **4/4 tệp ảnh giải mã được** (`original_frame`, `annotated_evidence`, `vehicle_crop`, `plate_crop`), video phát `HTTP 206` trực tiếp trên website.
- **Toàn bộ 7 video chính thức (`datasets/test_videos/`):**
  - **`5/7` video** (`388`, `398`, `410`, `428`, `Clip-12H-019.21-Vuot.mp4`) xác nhận đúng vi phạm vượt đèn đỏ và lưu `5` bản ghi SQLite hợp lệ.
  - **`2/7` video** (`420`, `Download.mp4`) fail-closed an toàn (`NEEDS_CONFIRMATION`, **`0` False Positive**).
  - **`1/7` video** (`Clip-12H-019.21-Vuot.mp4`) đạt OCR exact match `12H-019.21`; 4 video độ phân giải biển số thấp/mờ (`388, 398, 410, 428`) trả trung thực `UNKNOWN` (`0%` bịa biển số).
- **Regression Suite:** **`375/375 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED`** (`34.679s`).
- **Live Server:** Đang chạy ổn định tại `http://127.0.0.1:5000` (`GET /` → `200`, `POST /api/upload` → `200`, `video_http` → `206`).

---

## 3. Giới hạn đã định lượng trung thực (Cho mục Hạn chế & Hướng phát triển trong khóa luận)

1. **Đèn ngang ở chế độ chưa xác nhận ROI (Raw Full-Frame `YOLO-B`):** Do checkpoint `models/yoloB/best.pt` chủ yếu học đèn dọc, raw full-frame `YOLO-B` có Recall thấp trên đầu đèn ngang (`33.3%` center, `0%` `IoU>=0.30`). Cơ chế **C3** đã giải quyết triệt để (`100%` Recall & `100%` Class Acc) khi có Confirmed Horizontal ROI; cần bổ sung dữ liệu huấn luyện đèn ngang và lớp mũi tên rẽ cho phiên bản tương lai.
2. **Nhãn mũi tên rẽ phải (`Rẽ phải →`):** Là kết quả hậu xử lý hình thái học (`POST_PROCESSING_DERIVED`) từ `source/signal_aspects.py`, không phải raw class của `YOLO-B`.
3. **OCR trên video nén thấp/mờ chuyển động (`388, 398, 410, 428`):** Chiều cao ký tự biển số dưới ngưỡng đọc vật lý của Tesseract nên hệ thống trả trung thực `UNKNOWN` thay vì suy đoán.
4. **Phiên đăng nhập Admin trên trình duyệt:** Flask sử dụng `TRAFFIC_AI_SECRET_KEY` (hoặc sinh ngẫu nhiên khi khởi động lại); người dùng cần đăng nhập lại tài khoản Admin sau mỗi lần restart server nếu không đặt biến môi trường `TRAFFIC_AI_SECRET_KEY`.
