# TASK 17 — FINAL ACCEPTANCE & H02 EVIDENCE CLOSURE REPORT

**Ngày đóng băng:** 26/11/2026 (sẵn sàng mốc 28/11/2026)  
**Quyết định đóng băng:** **`READY WITH KNOWN LIMITATIONS`**  
**Checkpoint khôi phục:** `.codex_backups/task17_freeze_checkpoint.patch`

---

## 1. Giải thích sai lệch đo đạc Task 15 vs Task 16 & Exit Code 1 ở `task-3749`

- **Exit code 1 của `task-3749` (lần chạy profiling đầu Task 16):** Kiểm tra `task-3749.log` cho thấy script Python hoàn thành 100%, không có Python traceback và ghi đầy đủ `before_profile_and_audit.json`; exit code 1 phát sinh từ cảnh báo `stderr` của `libopenh264` trên Windows PowerShell chứ không làm sai lệch số liệu profiling.
- **Chênh lệch `55.98s` (Task 15) vs `79.19s` (Task 16 BEFORE) trên `398`:**
  - Task 15 đo qua `POST /api/upload` khi model đã được khởi động nóng (warm-up) sẵn trong cùng tiến trình từ bước OCR trước đó.
  - Task 16 đo khởi động lạnh (cold CPU kernel warmup) + gọi tường minh `estimate_upload_context(..., stop_line_detector=loaded.stop_line_detector)` (chạy thêm YOLO-D `2.85M` params trên CPU).

---

## 2. Khả năng tăng tốc phần cứng (GPU / CUDA)

- **Phần cứng thực tế trên máy:** **`NVIDIA GeForce GTX 1650` (4 GB VRAM)**, Driver `572.47`, **CUDA Driver `12.8`** (`nvidia-smi` hoạt động bình thường), kèm Intel UHD Graphics.
- **Nguyên nhân hệ thống đang chạy CPU-only:** Môi trường `.venv` hiện cài gói **`torch 2.15.0+cpu`** (`torch.version.cuda = None`, `torch.cuda.is_available() = False`).
- **Xử lý an toàn:** Không tự ý gỡ/cài lại PyTorch hay CUDA trước mốc đóng băng 28/11 để tránh rủi ro xung đột thư viện; ghi nhận rõ đây là giới hạn phần mềm môi trường hiện tại (`1.89 FPS` trên CPU, có thể tăng tốc mạnh khi chuyển sang PyTorch CUDA wheel `cu121/cu124` sau khi đóng băng).

---

## 3. Đối chứng YOLO gốc vs YOLO cải tiến CBAM Attention

- **Kết quả kiểm tra toàn bộ đĩa (`models/`, `training_results/`, `runs/`, `datasets/`):**
  - Cả 3 model đang chạy (`models/yoloA/best.pt`, `models/yoloB/best.pt`, `models/yoloC/best.pt`) đều đã tích hợp **`CBAM` (`ChannelAttention` + `SpatialAttention`)**.
  - **Không tồn tại checkpoint YOLO gốc (không CBAM)** và **không tồn tại tập dữ liệu huấn luyện/val gốc** (chỉ có 7 video test trong `datasets/test_videos/`) trên máy hiện tại.
- **Trạng thái:** **`BLOCKED`** (không tự train lại từ đầu khi thiếu dataset gốc, tuyệt đối không bịa số liệu A/B).
- **Hướng xử lý cho Chương 3 báo cáo H02:** Trình bày số liệu thực tế đã ghi nhận trong `training_results/` (`YOLO-A mAP@0.5 = 0.6593`, `YOLO-B = 0.9950`, `YOLO-B V2 = 0.9526`, `YOLO-C = 0.9948`); nếu cần bảng so sánh A/B với YOLO gốc, tải đúng tập val/test đã dùng khi train trên Colab/Kaggle và chạy `model.val(split='test', imgsz=640)` cho cả 2 bản.

---

## 4. Kết quả OCR-only (GT crop) vs End-to-End (YOLO-C crop) — `ocr_gt_vs_e2e.csv`

- **Phát hiện & hoàn tác hồi quy từ Task 16:** Phép đo Task 17 phát hiện việc bỏ `PSM 11` ở Task 16 làm tụt End-to-End Plate Exact Match từ `4/5 (80.0%)` xuống `2/5 (40.0%)`. Đã lập tức khôi phục `psm_order = (6, 7, 11) / (7, 6, 11)` trong `app.py` (giữ lại 2 tối ưu không giảm chính xác: bỏ `960px` thừa trong AutoGeometry + `roi_imgsz = 320`).
- **Kết quả trên 5 biển số đủ rõ độc lập ngoài `train/` (cùng preprocessing & cấu hình Tesseract):**

| Mã ảnh | Ground Truth | OCR-only (GT crop 94%) | End-to-End (YOLO-C crop) | Raw OCR |
|---|---|---|---|---|
| `IMG_02` | `20B1-267.35` | `UNKNOWN` | `UNKNOWN` | `20-B1 267.39` (8/9 ký tự đúng, từ chối an toàn) |
| `IMG_05` | `20A-155.46` | **`20A-155.46`** | **`20A-155.46`** | `20A-155.46` |
| `IMG_06` | `20AK-025.57` | `UNKNOWN` | **`20AK-025.57`** | `20-AK 025.57` |
| `IMG_07` | `51A-175.56` | **`51A-175.56`** | **`51A-175.56`** | `51A-175.56` |
| `IMG_09` | `59K2-894.26` | `UNKNOWN` | **`59K2-894.26`** | `59-K2 894.26` |

- **Tổng hợp chỉ số (5 mẫu đọc được):**
  - **OCR-only (GT crop sát biên):** Plate Exact Match **`2/5 (40.0%)`**, Character Accuracy **`42/43 (97.7%)`**, Read Coverage **`2/5 (40.0%)`**, False Acceptance **`0/5 (0.0%)`**.
  - **End-to-End (YOLO-C crop có biên tự nhiên ~3%):** Plate Exact Match **`4/5 (80.0%)`**, Character Accuracy **`42/43 (97.7%)`**, Read Coverage **`4/5 (80.0%)`**, False Acceptance **`0/5 (0.0%)`**.
  - *(Nhận xét thực nghiệm: biên ngoài nhẹ ~3% của YOLO-C giúp Tesseract LSTM đọc biển 2 dòng ổn định hơn so với crop cắt quá sát ký tự.)*
- **Trên 6 video CCTV góc rộng (`17–30px`):** tách riêng hoàn toàn (`UNREADABLE`, hệ thống trả `UNKNOWN`, `0%` biển sai).

---

## 5. Nghiệm thu Chrome thực tế (Hướng dẫn người dùng tự kiểm tra 8 bước)

- Tự động hóa Chrome trên máy: **`NOT VERIFIED`** (`DevToolsActivePort ENOENT`, không tuyên bố UI PASS tự động).
- **Khởi chạy ứng dụng:** `.\.venv\Scripts\python.exe app.py` → mở Google Chrome tại `http://127.0.0.1:5000` (đã xác nhận `APP_BOOT_CHECK: / -> 200`, `/api/admin/overview -> 403`).
- **Checklist 8 bước:** (1) Điều hướng & F12 không lỗi đỏ; (2) Upload JPG (`bien_so_xe.jpg`); (3) Upload MP4 (`398`); (4) Xem tiến trình & video kết quả phát được; (5) Chỉ xe SUV trắng vi phạm có khung đỏ `Vượt đèn đỏ · Loại: Car`, không có Geometry Review; (6) Mở chi tiết & ảnh bằng chứng; (7) Tra cứu hồ sơ; (8) Kiểm tra Customer (không thấy cấu hình camera) vs Admin (`Hồ sơ vi phạm` + `Xuất biên bản PDF` + `Camera giao thông`).

---

## 6. Regression cuối cùng, Rủi ro còn lại & Quyết định đóng băng

- **Regression cuối cùng (`scripts/run_regression.py`):** **`338/338 PASS`**, `Failed: 0`, `Errors: 0`, **`ACTUAL_EXIT_CODE: 0`** (`31.994s`, `reports/task17_final_acceptance/final_test_results.txt`).
- **Yêu cầu H02 đã đáp ứng:** Kiến trúc 3 model YOLO-A/B/C tích hợp CBAM + ByteTrack + CrossingGate + ViolationEngine + Tesseract OCR + Evidence + DB + Web Flask + Phân quyền + Xuất PDF; Public Auto Upload chạy thực tế `4/6` dương tính (`388, 398, 410, 428`) và `0` FP trên `Download.mp4`.
- **Yêu cầu / Giới hạn còn tồn tại:**
  1. Đối chứng A/B YOLO gốc vs CBAM: `BLOCKED` do thiếu checkpoint baseline & tập dữ liệu train/val gốc trên máy.
  2. Chrome click-through: `NOT VERIFIED` tự động, cần người dùng chạy checklist 8 bước trên Chrome.
  3. OCR trên video CCTV xa/nhỏ (`17–30px`): trả `UNKNOWN` an toàn (`0%` biển sai).
  4. AutoGeometry trên cảnh che vạch / bóng râm mạnh (`420`, `cctv_6s`): giữ an toàn `NEEDS_CONFIRMATION`.
  5. Hiệu năng trên `torch 2.15.0+cpu`: `~1.89 FPS` (chưa khai thác GTX 1650 do bản PyTorch CPU).
- **Quyết định đóng băng:** **`READY WITH KNOWN LIMITATIONS`** — Hệ thống đã ổn định, trung thực, an toàn để đóng băng ngày 28/11 và chuyển sang viết báo cáo tốt nghiệp H02.
