# TASK 15 — CORE SYSTEM COMPLETION & QUALITY CLOSURE (ĐỒ ÁN TỐT NGHIỆP H02)

**Ngày hoàn thành:** 26/11/2026  
**Kết luận đóng băng:** **`READY WITH KNOWN LIMITATIONS`** *(chỉ còn mục kiểm thử click-through trực tiếp trên trình duyệt Chrome sống do máy chưa bật `DevToolsActivePort`, và bảng A/B đối chiếu riêng YOLO gốc vs YOLO+Attention trên cùng tập test cần tổng hợp bổ sung từ log huấn luyện khi viết Chương 3).*

---

## 1. Code/File đã thay đổi & Bảo vệ trạng thái (Section A)

- **Checkpoint khôi phục nhẹ:** đã lưu diff tại `.codex_backups/task15_checkpoint.patch` (không tạo ZIP khổng lồ, không sao chép `models/`, `datasets/`, `.venv/`).
- **Checkpoints hiện hành (nguyên vẹn, không thay đổi):**
  - YOLO-A: `models/yoloA/best.pt` (`5.48 MB`)
  - YOLO-B: `models/yoloB/best.pt` (`5.48 MB`)
  - YOLO-C: `models/yoloC/best.pt` (`5.48 MB`)
  - YOLO-D (tùy chọn): `models/yoloD/best.pt` (`6.02 MB`)
- **Không sửa thêm mã nguồn ứng dụng trong Task 15** (giữ nguyên bản ổn định đã đạt `338/338 PASS, ACTUAL_EXIT_CODE: 0` sau khi tắt từ điển Tesseract `-c load_system_dawg=0 -c load_freq_dawg=0` ở lượt trước).

---

## 2. Nguyên nhân lỗi gốc & Cách đã khắc phục (tổng hợp toàn chu kỳ hoàn thiện)

1. **YOLO-A/B separation:** bỏ ngưỡng cứng `cy > 0.58*H`, chuyển sang liên kết đèn theo hình học (`signal_roi` + `road_roi.polygon` + loại bbox phương tiện YOLO-A) và phân giải đèn trội khi có bóng mờ yếu (`top_score >= 0.55`, `margin >= 0.12`).
2. **AutoGeometry & Stop-line:** sửa liên kết quỹ đạo đa mẫu (`gap <= 2`, tương thích họ xe 4 bánh/2 bánh), hỗ trợ quỹ đạo phối cảnh màn ảnh rộng, nhận diện cặp đèn lặp khác độ cao (`|cy0 - cy1| >= 0.12`), lọc vạch dừng nền trung vị theo mặt nạ `road_roi`, và tự xác thực approach thưa khi đủ 4 bằng chứng vật lý độc lập.
3. **OCR Tesseract:** tắt từ điển tiếng Anh (`load_system_dawg=0`, `load_freq_dawg=0`), tách chế độ PSM theo tỷ lệ biển 1 dòng / 2 dòng, không chấp nhận chuỗi sai dù confidence cao.
4. **Web UI & Nghiệp vụ:** ẩn hoàn toàn Geometry Review khỏi tab `Nhận diện AI` (cả Public lẫn Admin), đổi `Quản trị Admin` → `Hồ sơ vi phạm`, chuyển toàn bộ cấu hình camera sang `Camera giao thông`, ẩn box vàng xe thường trên video public, bổ sung `Xuất biên bản PDF`.

---

## 3. Kết quả kiểm chứng OCR độc lập (Section B — `readable_ocr_contact_sheet.jpg`)

### 3.1. Tập ảnh biển số đủ rõ (9 ảnh độc lập ngoài `train/`, gồm 5 biển đọc được bằng mắt + 4 ảnh không đọc được)

| Mã ảnh | Kích thước crop YOLO-C | Ground Truth (mắt độc lập) | End-to-End (YOLO-C → Tesseract) | Raw OCR | Đánh giá |
|---|---|---|---|---|---|
| `IMG_05` | `762×248px` (1 dòng vàng) | `20A-155.46` | **`20A-155.46`** | `20A-155.46` | **EXACT MATCH (8/8)** |
| `IMG_06` | `303×245px` (2 dòng) | `20AK-025.57` | **`20AK-025.57`** | `20-AK 025.57` | **EXACT MATCH (9/9)** |
| `IMG_07` | `159×55px` (1 dòng) | `51A-175.56` | **`51A-175.56`** | `51A-175.56` | **EXACT MATCH (8/8)** |
| `IMG_09` (`ngatu_f15`) | `48×42px` (2 dòng, video thật) | `59K2-894.26` | **`59K2-894.26`** | `59-K2 894.26` | **EXACT MATCH (9/9)** |
| `IMG_02` | `294×229px` (2 dòng) | `20B1-267.35` | `UNKNOWN` (từ chối an toàn) | `20-B1 267.39` | 8/9 ký tự đúng (`5→9`), **không chấp nhận sai** |
| `IMG_01, 03, 04, 08` | `36×24` / `0×0` / cắt nửa | `UNREADABLE` (4 mẫu) | `UNKNOWN` (4/4) | — | **0% False Acceptance** |

- **Trên 5 biển đọc được độc lập (`IMG_02, 05, 06, 07, 09`):**
  - **Plate-level Exact Match Accuracy:** **`4/5` (`80.0%`)**
  - **Character-level Accuracy (raw Tesseract):** **`42/43` (`97.7%`)**
  - **OCR Read Coverage:** **`4/5` (`80.0%`)**
  - **False Acceptance Rate (trên cả 9 ảnh + 6 video CCTV = 15 mẫu độc lập):** **`0/15` (`0.0%`)**
- **Trên 6 video CCTV góc rộng nén H.264 (`388, 398, 410, 420, 428, cctv_6s`):** tách riêng hoàn toàn — cả `6/6` là `UNREADABLE` / `NO_VALID_PLATE` (`17–30px` chiều cao tổng), hệ thống trả `UNKNOWN` an toàn (`0%` đọc sai).

---

## 4. Kết quả 7 video Public Auto Upload (`POST /api/upload`, 0 confirm)

| Video | AutoGeometry | Red Frames | Confirmed Violations | Evidence (`Veh/Plate/Orig/Ann`) | OCR |
|---|---|---|---|---|---|
| `388` | **`AUTO_CONFIRMED`** | `113` | **`1`** (`car`, `f014`) | `1/1/1/1` | `UNKNOWN` |
| `398` | **`AUTO_CONFIRMED`** | `142` | **`1`** (`car`, `f070 / 2.505s`) | `1/1/1/1` | `UNKNOWN` |
| `410` | **`AUTO_CONFIRMED`** | `121` | **`1`** (`car`, `f070`) | `1/0/1/1` (từ chối `TẬP LÁI`) | `UNKNOWN` |
| `428` | **`AUTO_CONFIRMED`** | `103` | **`1`** (`car`, `f013`) | `1/1/1/1` | `UNKNOWN` |
| `420` | `NEEDS_CONFIRMATION` | `0` | `0` (xe đè che vạch sơn mờ) | `0/0/0/0` | — |
| `cctv_6s_h264.mp4` | `NEEDS_CONFIRMATION` | `0` | `0` (bóng râm ngang trên đường bê tông) | `0/0/0/0` | — |
| `Download.mp4` (âm tính) | `NEEDS_CONFIRMATION` | `0` | **`0` (0 FP)** | `0/0/0/0` | — |

---

## 5. Kết quả AutoGeometry & Violation Engine

- 100% sự kiện xác nhận đều thỏa mãn đầy đủ 6 điều kiện: track trước/sau vạch, contact point cắt vạch dừng hợp lệ, đúng hướng `up`, tín hiệu `RED` tại đúng frame crossing, không suy luận từ 1 frame đơn lẻ, không tạo vi phạm trùng.
- Video `420` và `cctv_6s` hoạt động chính xác (mỗi video `1` vi phạm thật) khi được cấu hình 1 lần qua `Camera giao thông`.

---

## 6. Kết quả kiểm tra Web App, RBAC & Chrome (Sections E & H)

- **Upload JPG (`bien_so_xe.jpg`)**: `status=done`, trả đúng `/results/..._result.png`.
- **Upload MP4 (`398`)**: `status=done`, `workflow_state=completed`, `1` sự kiện xác nhận, đầy đủ 4 tệp chứng cứ.
- **Phân quyền RBAC:** Public gọi `/api/admin/overview` (`403`), `POST /api/camera-zones/CAM-01` (`403`), `/api/admin/violations/1/report.pdf` (`403`) đều bị chặn chặt chẽ.
- **Kiểm thử Chrome trực tiếp:** **`NOT VERIFIED`** — nguyên nhân xác định rõ là `DevToolsActivePort ENOENT` (Chrome trên máy chưa bật remote debugging). Không lấy `test_client()` thay thế cho nghiệm thu trình duyệt sống.

---

## 7. Hiệu năng thực tế (Section F — `web_rbac_perf.json`)

- **Video `398` (1280×720, 146 frames) qua `POST /api/upload` (gồm cả AutoGeometry 24-frame pre-pass + YOLO-A/B/C + ByteTrack + CrossingGate + Evidence + VideoWriter):**
  - Tổng thời gian xử lý: **`55.98 giây`**
  - Tốc độ hiệu dụng toàn luồng: **`2.61 FPS`** (**`383.4 ms/frame`**)
  - Điểm tiêu tốn chính: 2 lượt decode/inference (`estimate_upload_context` + `process_video`) và ghi video đầu ra fallback codec khi thiếu `openh264-2.5.0-win64.dll`.

---

## 8. Kết quả thực nghiệm huấn luyện hiện có trong `training_results/` (Section G — trung thực 100%)

| Mô hình | Epochs (Best) | Precision | Recall | mAP@0.5 | mAP@0.5:0.95 |
|---|---|---|---|---|---|
| **YOLO-A (Vehicle)** | 30 (ep 26) | `0.6484` | `0.6238` | `0.6593` | `0.4755` |
| **YOLO-B (Signal)** | 40 (ep 2) | `0.9963` | `0.9970` | `0.9950` | `0.6867` |
| **YOLO-B V2 finetune** | 30 (ep 30) | `0.9469` | `0.9154` | `0.9526` | `0.7150` |
| **YOLO-C (License Plate)** | 30 (ep 23) | `0.9945` | `0.9882` | `0.9948` | `0.7020` |
| **YOLO-D (Optional Seg)** | 40 (ep 39) | `0.7634` (B) / `0.6485` (M) | `0.7723` (B) / `0.6958` (M) | `0.8249` (B) / `0.6763` (M) | `0.4854` (B) / `0.2665` (M) |

- **Ghi chú khoa học trung thực:** Chưa có tệp kết quả đánh giá A/B song song giữa *YOLO gốc* và *YOLO+CBAM/Coordinate Attention* trên cùng một tập test trong `training_results/`. Cần trích xuất hoặc chạy 1 lượt đánh giá đối chiếu trên cùng tập val/test nếu đưa bảng so sánh trực tiếp vào Chương 3 báo cáo H02 (tuyệt đối không ước lượng số liệu).

---

## 9. Regression cuối cùng & Exit Code

- Không thay đổi code ứng dụng sau lần chạy sạch gần nhất (`reports/final_ocr_freeze/final_test_results.txt`):
  - **Command:** `.\.venv\Scripts\python.exe scripts\run_regression.py --output reports\final_ocr_freeze\final_test_results.txt`
  - **Kết quả:** **`338/338 PASS`**, `Failed: 0`, `Errors: 0`, **`ACTUAL_EXIT_CODE: 0`** (`36.928s`).

---

## 10. Giới hạn còn tồn tại

1. Kiểm thử click-through trên trình duyệt Chrome sống chưa thực hiện tự động được (`DevToolsActivePort ENOENT`).
2. OCR Tesseract đạt `80.0%` Plate Exact Match (`97.7%` char accuracy, `0%` False Acceptance) trên biển số đủ rõ (`>= 42px` cao), nhưng trả `UNKNOWN` trên biển số CCTV xa/nhỏ (`17–30px`).
3. AutoGeometry giữ an toàn `NEEDS_CONFIRMATION` trên cảnh vạch dừng bị che khuất hoặc bóng râm mạnh (`420`, `cctv_6s`).
4. Thiếu `openh264-2.5.0-win64.dll` nên VideoWriter fallback sang codec dự phòng.

---

## 11. Mức độ đáp ứng đề cương H02

| Hạng mục đề cương H02 | Trạng thái | Ghi chú |
|---|---|---|
| 3 mô hình YOLO-A/B/C + Attention + ByteTrack | **ĐẠT** | Hoạt động ổn định, bảo toàn checkpoint gốc |
| Tự động phát hiện vượt đèn đỏ theo Crossing + Signal History | **ĐẠT** | `4/6` video Public Auto Upload + `6/6` khi cấu hình camera cố định, `0` FP trên `Download.mp4` |
| Nhận dạng biển số bằng Tesseract OCR | **ĐẠT CÓ GIỚI HẠN** | `80.0%` Plate / `97.7%` Char trên biển đủ rõ, `0%` biển sai; trả `UNKNOWN` trên CCTV nhỏ |
| Lưu bằng chứng + Cơ sở dữ liệu + Xuất biên bản PDF | **ĐẠT** | Đầy đủ 4 ảnh chứng cứ, đồng bộ DB, xuất PDF A4 tiếng Việt |
| Ứng dụng Web Flask + Phân quyền Customer/Admin | **ĐẠT (cần mở Chrome kiểm mắt)** | RBAC `403`, Upload JPG/MP4 hoạt động, tách `Camera giao thông` và `Hồ sơ vi phạm` |
