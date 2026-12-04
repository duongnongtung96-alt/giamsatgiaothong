# TASK 31B – FINAL RELEASE VERIFICATION REPORT
## Hệ thống Giám sát Phương tiện Vượt đèn đỏ & Nhận dạng Biển số xe (Hybrid YOLO11n + CBAM)

- **Ngày kiểm chứng:** 27/11/2026
- **Trạng thái đóng băng mã nguồn (Release Freeze):** **KHÔNG sửa thêm mã nguồn, KHÔNG thay đổi checkpoint** — toàn bộ kiểm thử Task 31B đều đạt kỳ vọng.
- **Kết luận Nghiệm thu cuối cùng (Final Verdict):** **`READY WITH MANUAL GEOMETRY REVIEW`**

---

## 1. Phiên bản & Môi trường được kiểm tra

- **Phiên bản:** Release Candidate sau **Master Task 31** (Monitoring Region 4 biên + Spatial Filtering chuẩn hóa + Clean Default UI + Event State Machine 7 trạng thái).
- **Interpreter:** `d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ\.venv\Scripts\python.exe` (`Python 3.11.9`, `is_venv = True`).
- **Live Flask Server:** Đang chạy từ `.venv` tại `http://127.0.0.1:5000` (xác minh HTTP 200, 0 lỗi Console/Network).
- **4 Production Checkpoints (bảo toàn 100%, xác minh SHA256):**
  - `models/yoloA/best.pt`: `5.23 MB` | `SHA256_16: 576CABAF4DCC3DB5`
  - `models/yoloB/best.pt`: `5.23 MB` | `SHA256_16: E1A3490112B73544`
  - `models/yoloC/best.pt`: `5.23 MB` | `SHA256_16: 41652FC8A0C83E67`
  - `models/yoloD/best.pt`: `5.74 MB` | `SHA256_16: 68575DF006A5D0A6`

---

## 2. Kết quả kiểm tra Monitoring Region (`61K-102.75`, `858×611`)

- **ID:** `MON-1` (`APPROACH-1`, `status = CANDIDATE`)
- **4 Biên hợp lệ trong tọa độ frame gốc (`858×611`):**
  - `left_boundary`: `[[259, 296], [124, 600]]` (loại chiều ngược bên trái)
  - `right_boundary`: `[[606, 296], [771, 600]]` (loại vỉa hè/xe đỗ bên phải)
  - `upstream_boundary`: `[[259, 296], [606, 296]]` (`y = 296`, cắt giới hạn xe ở xa)
  - `stop_line_boundary`: `[146, 569, 725, 569]` (`yoloD+opencv_hough`, `white_paint_ratio = 0.946`)
- **Kiểm tra hình học đa giác:**
  - `polygon = [[259,296], [606,296], [771,600], [124,600]]`
  - Diện tích: `151,088.0 px²` (`28.82%` diện tích ảnh — hợp lý, không phình bất thường).
  - Tự cắt (`self_intersecting`): **`False`**.
  - Nằm hoàn toàn trong kích thước frame gốc (`coords_in_original_frame`): **`True`**.
  - Ảnh đầu ra đọc lại bằng OpenCV (`output_image_readable`): **`True`**.

---

## 3. Truy vết phát hiện từng đối tượng (Per-Vehicle Detection Trace – `61K-102.75`)

Tổng hợp tầng lọc: **`8 RAW → 4 Road ROI → 2 Monitoring Region → 2 Display`** (`filtered_out_outside_road = 4`, `filtered_out_upstream_far = 2`).

| ID | Lớp | Conf | Contact Point `(cx, y2)` | Road ROI | Monitoring Region | Tracking Eligible | Event Eligible | Display Eligible | Quyết định & Lý do loại trừ |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `veh 0` | `car` | 0.927 | `(442.0, 513.4)` | Có | **Có** | **Có** | **Có** | **Có** | `kept_monitoring_region` (ô tô bạc `61K-102.75`) |
| `veh 1` | `truck` | 0.890 | `(194.6, 230.5)` | Không | Không | Không | Không | Không | `filtered_outside_road_roi` (`outside_approach_road_roi`) |
| `veh 2` | `motorcycle` | 0.868 | `(587.7, 315.4)` | Có | **Có** | **Có** | **Có** | **Có** | `kept_monitoring_region` (xe máy cận cảnh) |
| `veh 3` | `motorcycle` | 0.829 | `(519.8, 243.5)` | Có | **Không** | Không | Không | Không | `filtered_upstream_far` (`outside_monitoring_region_upstream`) |
| `veh 4` | `car` | 0.650 | `(368.1, 136.5)` | Không | Không | Không | Không | Không | `filtered_outside_road_roi` (`outside_approach_road_roi`) |
| `veh 5` | `motorcycle` | 0.604 | `(551.6, 204.2)` | Có | **Không** | Không | Không | Không | `filtered_upstream_far` (`outside_monitoring_region_upstream`) |
| `veh 6` | `truck` | 0.437 | `(64.2, 378.5)` | Không | Không | Không | Không | Không | `filtered_outside_road_roi` (`outside_approach_road_roi`) |
| `veh 7` | `motorcycle` | 0.398 | `(612.0, 218.9)` | Không | Không | Không | Không | Không | `filtered_outside_road_roi` (`outside_approach_road_roi`) |

---

## 4. Kết quả kiểm thử lại toàn bộ 7 Video E2E sau Task 31 (Chế độ Upload + CSDL cô lập)

| Video | Trạng thái trước Task 31 | Trạng thái sau Task 31 | Enforcement Active | Raw Det → Filtered Out (trước ByteTrack) | Unique Tracks | Số Vi phạm | Pipeline FPS | E2E Time (s) | Output Video OpenCV | Đối chiếu |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`398`** | `AUTO_CONFIRMED` (1) | **`AUTO_CONFIRMED`** | `True` | `922` → loại `364` | `2` | **1** | `3.66` | `52.04` | `True` | **KHỚP 100%** |
| **`410`** | `AUTO_CONFIRMED` (1) | **`AUTO_CONFIRMED`** | `True` | `582` → loại `65` | `1` | **1** | `5.00` | `37.49` | `True` | **KHỚP 100%** |
| **`428`** | `AUTO_CONFIRMED` (1) | **`AUTO_CONFIRMED`** | `True` | `528` → loại `320` | `1` | **1** | `3.20` | `39.82` | `True` | **KHỚP 100%** |
| **`388`** | `NEEDS_CONFIRMATION` (0) | **`NEEDS_CONFIRMATION`** | `False` | `864` (fail-closed) | `3` | **0** | `6.28` | `30.87` | `True` | **KHỚP 100%** |
| **`420`** | `NEEDS_CONFIRMATION` (0) | **`NEEDS_CONFIRMATION`** | `False` | `1090` (fail-closed) | `9` | **0** | `5.38` | `36.21` | `True` | **KHỚP 100%** |
| **`cctv_6s_h264.mp4`** | `NEEDS_CONFIRMATION` (0) | **`NEEDS_CONFIRMATION`** | `False` | `314` (fail-closed) | `3` | **0** | `6.04` | `26.55` | `True` | **KHỚP 100%** |
| **`Download.mp4`** | `0` FP | **`NEEDS_CONFIRMATION`** | `False` | `7218` (0 FP) | `62` | **0** | `4.94` | `104.44` | `True` | **KHỚP 100% (0 FP)** |

---

## 5. Truy vết Tracking & Stop-line Crossing chi tiết (3 Video `AUTO_CONFIRMED`)

| Video | Track ID | Journey (Evidence) | Loại xe | Contact Point `prev → cur` | Signed Distance `prev → cur` | Segment Param `s` | Pre-Obs | Crossing Frame | Crossing Timestamp (s) | Signal Window tại Crossing | Trạng thái cuối |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`398`** | `5` | `journey_3` | `car` | `(476.6, 679.3) → (484.4, 665.4)` | `-4.34 → +9.65` | `0.391` | `10` | `70` | `2.505` | `['red', 'red', 'red']` | `crossing_red` / `VIOLATION_CONFIRMED` |
| **`410`** | `2` | `journey_1` | `car` | `(756.2, 645.7) → (754.2, 637.5)` | `-3.69 → +4.54` | `0.291` | `70` | `70` | `2.437` | `['red', 'red', 'red']` | `crossing_red` / `VIOLATION_CONFIRMED` |
| **`428`** | `1` | `journey_1` | `car` | `(793.8, 683.6) → (797.3, 655.8)` | `-3.59 → +24.25` | `0.517` | `13` | `13` | `0.446` | `['red', 'red', 'red']` | `crossing_red` / `VIOLATION_CONFIRMED` |

- **Xác minh lọc trước ByteTrack:** Trên `398` (`364/922`), `410` (`65/582`), `428` (`320/528`), hàng trăm detection ngoài vùng giám sát bị `DetectionFilter` loại **trước** khi vào `PreTrackByteTracker`.
- Cả 3 xe vi phạm đều có đủ lịch sử pre-line (`10–70` frame), `s ∈ [0.291, 0.517]` nằm gọn trong đoạn vạch dừng hữu hạn `[0, 1]`, không trùng sự kiện.

---

## 6. Kết quả kiểm tra 8 kịch bản Violation Engine

| # | Kịch bản kiểm thử | Kết quả | Trạng thái |
| :--- | :--- | :--- | :---: |
| 1 | Đèn đỏ, xe dừng trước vạch | `violation=False`, `state=NEAR_STOP_LINE` | **PASS** |
| 2 | Đèn xanh, xe vượt vạch | `violation=False`, `state=NOT_VIOLATION` | **PASS** |
| 3 | Đèn đỏ, xe vượt vạch + chống lặp frame sau | `violation=True`, `dup_suppressed=True`, `state=VIOLATION_CONFIRMED` | **PASS** |
| 4 | Đèn chuyển đỏ **sau** khi đã vượt vạch (xanh→đỏ) | `v_at_cross=False`, `v_after_red=False`, `state=NOT_VIOLATION` | **PASS** |
| 5 | Đèn `UNKNOWN` tại thời điểm cắt vạch | `violation=False`, `state=NEEDS_REVIEW` | **PASS** |
| 6 | Xe ngoài `Monitoring Region` | `kept=0`, `rejected=1` (chặn trước ByteTrack) | **PASS** |
| 7 | Xe đi chiều đối diện | `violation=False` | **PASS** |
| 8 | Nhiều xe đồng thời (`T81` vượt đỏ, `T82` dừng, `T83` vượt đỏ) | `T81=True`, `T82=False`, `T83=True` | **PASS** |

---

## 7. Kiểm tra Evidence & Database cô lập (`isolated_traffic_evidence.db`)

- **CSDL cô lập:** `reports/task31b_release_verification/isolated_traffic_evidence.db` (CSDL production `data/traffic_evidence.db` **không bị chạm tới**).
- **Tổng số bản ghi lưu:** `3` bản ghi (`id=1` video `398`, `id=2` video `410`, `id=3` video `428`); **0 bản ghi trùng lặp** (`isolated_db_duplicates = 0`).
- **Tính sạch của dữ liệu:** `test_only = 0`, `demo_event_code = null`, `light_state = 'red'`, `crossing_frame_index` & `crossing_timestamp_seconds` khớp 100% với `CrossingGate`.
- **Kiểm tra đọc ngược OpenCV (`cv2.imread` & `cv2.VideoCapture`):**
  - `398`: `evidence_path=True`, `vehicle_crop_path=True`, `plate_crop_path=True`, output video `True`.
  - `410`: `evidence_path=True`, `vehicle_crop_path=True`, `plate_crop_path=null` (xe xa không thấy biển → `UNKNOWN` trung thực), output video `True`.
  - `428`: `evidence_path=True`, `vehicle_crop_path=True`, `plate_crop_path=True`, output video `True`.
  - Toàn bộ **7/7 video đầu ra** đọc được bình thường bằng `cv2.VideoCapture`.

---

## 8. Kiểm tra Website trên Chrome thực tế (`http://127.0.0.1:5000`)

- **Customer / Public UI (`Tra cứu vi phạm`, `Nhận diện AI`, `Camera công cộng`, `Hướng dẫn`):** **PASS** (0 lỗi JS Console, 0 lỗi Network 4xx/5xx).
- **Bảng kết quả Nhận diện AI:** Xác minh đúng **5 cột** (`STT | Thời gian | Phương tiện | Biển số | Chứng cứ`), không lộ nút quản trị (`Chi tiết` / `Xem hồ sơ`).
- **Tra cứu công khai (`GET /api/violations/search`):** **HTTP 200 PASS**.
- **Bảo mật cổng Admin:** Từ chối `admin / admin123` đúng thiết kế (hệ thống không đặt mật khẩu mặc định, chỉ dùng tài khoản tạo bằng CLI).
- **Browser Local File Upload & Tab Admin sau đăng nhập (`Hồ sơ vi phạm`, `Geometry Review`):** **`NOT VERIFIED`** trên Chrome MCP (do giới hạn không chọn file cục bộ qua sandbox và không có mật khẩu mặc định).
  - **Hướng dẫn kiểm thử thủ công trực tiếp trên trình duyệt cho người dùng:**
    1. Mở `http://127.0.0.1:5000` trên Chrome → vào tab **Nhận diện AI** → chọn ảnh `uploads/3ae23d4d...c40.jpg` → bấm **Xử lý** → xác nhận chỉ hiện 2 xe vùng giám sát + 1 vạch dừng cam mảnh.
    2. Chọn video `datasets/test_videos/1795532625398_213613169602811173_4786259612591525823.mp4` (`398`) → bấm **Xử lý** → xác nhận video phát được và bảng 5 cột hiện đúng 1 vi phạm.
    3. Bấm **Cổng xác thực cán bộ nghiệp vụ** → đăng nhập bằng tài khoản Admin đã tạo qua CLI → kiểm tra tab **Hồ sơ vi phạm**, xem ảnh bằng chứng và mở **Geometry Review**.

---

## 9. Hiệu năng & Tài nguyên (CPU-Only)

- **Pipeline FPS thực đo trên 7 video:** **`3.20 – 6.28 FPS`** (`398: 3.66`, `410: 5.00`, `428: 3.20`, `388: 6.28`, `420: 5.38`, `cctv_6s: 6.04`, `Download: 4.94`).
  - *Lưu ý trung thực:* Tốc độ `3.20–6.28 FPS` trên PyTorch CPU **KHÔNG phải realtime**; phù hợp demo hậu kiểm video upload, cần PyTorch CUDA trên GTX 1650 nếu chạy realtime RTSP.
- **Độ trễ chi tiết theo thành phần (ví dụ video `398`, `52.04s` E2E):**
  - Decode: `0.36s` | YOLO-A + ByteTrack: `9.99s` (model `8.43s`) | YOLO-B: `6.17s` | YOLO-C (6 crop calls): `0.44s` | Tesseract OCR (4 calls / 80 passes): `10.14s` | Video Write: `1.02s`.
- **Bộ nhớ Python traced heap cực đại (`tracemalloc` qua cả 7 video):** **`49.68 MB`** (ổn định, không rò rỉ bộ nhớ).
- **Toàn vẹn video đầu ra:** `7/7` video đọc lại thành công bằng OpenCV.

---

## 10. Trạng thái Regression

- **Kết quả cuối cùng (giữ nguyên phiên bản Task 31, không sửa thêm code):** **354/354 PASS** (`Failed: 0`, `Errors: 0`, `Skipped: 0`, `33.083s`, `ACTUAL_EXIT_CODE: 0`) — log gốc: `reports/task31_final_acceptance/final_test_results.txt`.

---

## 11. Hạn chế còn lại (Remaining Limitations)

1. **AutoGeometry 3/6 video cần Geometry Review:** `388`, `420`, `cctv_6s_h264.mp4` cố tình fail-closed ở `NEEDS_CONFIRMATION` khi thiếu vạch dừng/làn rõ nét và cần Admin xác nhận thủ công.
2. **Tesseract OCR trên biển số nhỏ/xa:** Biển `<25px` chiều cao (như `61K-102.75` `41×21 px` hoặc biển mờ trong CCTV `398/410/428`) trả về `UNKNOWN` an toàn thay vì đoán sai; trạng thái OCR là **`PARTIAL`**.
3. **Tốc độ CPU (`3.20–6.28 FPS`)** chưa đạt realtime; **Live RTSP thực địa** và **Browser Upload qua Chrome MCP** giữ trạng thái **`NOT VERIFIED`**.

---

## Kết luận Nghiệm thu cuối cùng (Final Verdict)

**`READY WITH MANUAL GEOMETRY REVIEW`**

Phiên bản **Task 31 (Hybrid YOLO11n + CBAM)** đã vượt qua toàn bộ kiểm chứng phát hành cuối cùng (Task 31B) mà **không phát sinh lỗi nào cần sửa code**, chính thức **đóng băng làm Release Candidate** sẵn sàng cho buổi demo đồ án tốt nghiệp.
