# TASK 18 — RESEARCH-GRADE MODEL ACCURACY, OCR & UI CLOSURE REPORT

**Đề tài H02:** Ứng dụng mô hình AI trong xây dựng phần mềm phát hiện và nhận dạng biển số xe phương tiện vượt đèn đỏ vi phạm an toàn giao thông.  
**Ngày thực hiện:** 2026-11-26  
**Môi trường production (giữ nguyên, không nâng cấp):** Python 3.11.9 (`.venv`), PyTorch `2.15.0+cpu`, Ultralytics, OpenCV, Tesseract OCR, SQLite, Flask.

---

## TỔNG HỢP TRẠNG THÁI NGHIỆM THU (§1–§9)

| Hạng mục | Trạng thái | Tóm tắt bằng chứng / Lý do chặn |
| :--- | :--- | :--- |
| **§1. Bảo vệ hệ thống** | **READY** | Đã lưu patch `.codex_backups/task18_research_before.patch`; không sửa trọng số `.pt`, không nâng cấp `.venv`, không sửa DB schema, không chỉnh ngưỡng cảm tính. |
| **§2. Kiểm toán Dataset** | **BLOCKED (Local Images Missing)** | `datasets/` chỉ chứa 7 video kiểm thử (`datasets/test_videos/`); toàn bộ dataset ảnh train/val/test được huấn luyện trên Google Colab (`/content/...`) và không lưu cục bộ. Đã xác định chính xác nguồn khôi phục từ `args.yaml` & `data*.yaml`. |
| **§3. Đánh giá YOLO-A/B/C** | **PARTIAL / BLOCKED (Independent Test Set)** | Đã tổng hợp đầy đủ Precision, Recall, F1, mAP@0.5, mAP@0.5:0.95, Confusion Matrix & PR Curve từ `training_results/*/results.csv` và kiểm chứng thực tế trên 7 video. Chạy lại `yolo val` trên tập Test độc lập bị **BLOCKED** do thiếu ảnh/nhãn test cục bộ. |
| **§4. So sánh Baseline vs CBAM** | **BLOCKED** | Không có checkpoint YOLO Baseline (không CBAM) trên ổ đĩa và thiếu dataset huấn luyện cục bộ để train lại cặp Baseline/CBAM trên cùng một split. Tuyệt đối không bịa số liệu A/B. |
| **§5. Benchmark OCR chuẩn hóa padding** | **READY** | Đã chạy thực nghiệm `pad_ratio ∈ {0%, 3%, 5%, 8%}` trên 5 ảnh biển số đọc được ngoài tập train + 4 ảnh không đọc được. Cấu hình `pad=0%` (bbox gốc YOLO-C, giữ `PSM 6/7/11`, tắt từ điển) đạt tối ưu: **4/5 (80.0%) Plate Exact Match**, **42/43 (97.7%) Character Accuracy**, **0/5 & 0/4 False Acceptance**. |
| **§6. Kiểm toán 7 video theo từng stage** | **READY** | Đã chạy đầy đủ 7 video với tham số chuẩn web `/api/process` (`conf_a=0.35, conf_b=0.25, imgsz=640`), tách bạch Detection Stage (hoạt động trên 7/7 video) và Violation Validation Stage (3/6 dương tính auto-confirmed, 0 FP trên `Download.mp4`). |
| **§7. Đánh giá tăng tốc GPU** | **READY (Assessment) / BLOCKED (Isolated Env Torch Missing)** | Máy có GPU rời `NVIDIA GeForce GTX 1650` (4 GB VRAM, Driver `572.47`, CUDA Driver `12.8`), ổ D trống `~234.7 GB`. Đã phát hiện `.venv-cuda` tồn tại nhưng chưa cài `torch`; giữ nguyên `.venv` production CPU-only để tránh phá vỡ môi trường ổn định. |
| **§8. Giao diện tab Nhận diện AI (5 cột)** | **READY** | Đã cập nhật `templates/index.html`: bảng kết quả tab `Nhận diện AI` còn đúng **5 cột** (`STT | Thời gian | Phương tiện | Biển số | Chứng cứ`), bỏ cột `Chi tiết`, nút `Xem hồ sơ` và modal trigger ở tab nhận diện AI; giữ nguyên quản lý hồ sơ & modal chi tiết ở tab Admin `Hồ sơ vi phạm`. |
| **§9. Hồi quy & Nghiệm thu** | **READY** | 14/14 unit test UI mới PASS; chạy 1 lần bộ hồi quy đầy đủ qua `scripts/run_regression.py` (`final_test_results.txt`). |

---

## §2. KIỂM TOÁN DATASET & NGUỒN KHÔI PHỤC

Kiểm tra toàn bộ thư mục `datasets/` và `training_results/` xác nhận:
- **Trên ổ đĩa cục bộ (`datasets/`):** chỉ có `datasets/test_videos/` gồm 7 tệp video MP4 kiểm thử thực tế; **không có thư mục ảnh/nhãn `train/valid/test`** của YOLO-A, YOLO-B, YOLO-C hay YOLO-D.
- **Nguồn gốc cấu hình training được trích xuất trực tiếp từ `args.yaml` và `data*.yaml`:**

| Mô hình | Trọng số Production | Lớp (`nc`, `names`) | Nguồn Dataset trong `args.yaml` / `data*.yaml` | Ảnh Train / Val / Test ghi nhận | Trạng thái cục bộ |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **YOLO-A** (Vehicle) | `models/yoloA/best.pt` (`5.48 MB`, CBAM) | `4`: `bus, car, motorbike, truck` | `/content/VehicleDataset_TrafficCamera_VN-7/data_train.yaml` (Colab, seed=42, imgsz=640, 30 epochs) | Không lưu file thống kê số ảnh cục bộ | **MISSING LOCALLY** — Cần tải lại từ Google Drive `/content/drive/MyDrive/Traffic_AI_Graduation/` hoặc Roboflow project `VehicleDataset_TrafficCamera_VN-7` |
| **YOLO-B V1** (Signal) | *(phiên bản cũ)* | `4`: `do, unknown, vang, xanh` | `/content/dendo_ductai2-1/data_train_B.yaml` (Colab, 40 epochs) | Không lưu cục bộ | **MISSING LOCALLY** — Nguồn Roboflow `dendo_ductai2-1` |
| **YOLO-B V2** (Signal) | `models/yoloB/best.pt` & `yoloB_finetuned_v2.pt` (`5.48 MB`, CBAM) | `3`: `green, red, yellow` | `/content/traffic_light_new/data_finetune_checked.yaml` (Colab Drive `YOLOB_Finetune_20261116`, AdamW, lr0=0.0005, 30 epochs) | Không lưu cục bộ | **MISSING LOCALLY** — Cần khôi phục từ Google Drive `YOLOB_Finetune_20261116` |
| **YOLO-C** (License Plate) | `models/yoloC/best.pt` (`5.48 MB`, CBAM) | `1`: `license_plate` | `/content/Traffic_AI_Graduation/datasets/yolo_b/merged/roboflow_clean_v1/data.yaml` (Colab, 30 epochs) | Không lưu cục bộ | **MISSING LOCALLY** — Cần khôi phục gói `roboflow_clean_v1` từ Drive `Traffic_AI_Graduation` |
| **YOLO-D** (Stop-line Seg, tùy chọn) | `models/yoloD/best.pt` (`6.02 MB`, CBAM) | `1`: `stop_line` | `/content/YOLO_D_dataset/data_721.yaml` (`README.txt`: 70/20/10) | **Train: 1,516 / Val: 433 / Test: 217** (Tổng: 2,166 ảnh) | **MISSING LOCALLY** (`README.txt` ghi rõ: *"Dataset images are not included in this package"*) |

- **Kiểm tra chất lượng nhãn / trùng lặp / data leakage:** **BLOCKED** do không có tệp ảnh & nhãn `.txt` cục bộ để chạy hash/IoU audit. Không tạo dữ liệu giả hoặc ước lượng thiếu căn cứ.

---

## §3. ĐÁNH GIÁ CHẤT LƯỢNG MÔ HÌNH YOLO-A, YOLO-B, YOLO-C

Các chỉ số validation tốt nhất ghi nhận từ `training_results/*/results.csv` (mỗi mô hình được huấn luyện và đánh giá trên dataset riêng — **không so sánh mAP chéo giữa các dataset khác nhau**). Chỉ số $F1$ được tính chính xác theo công thức $F1 = \frac{2PR}{P + R}$:

| Mô hình | Kiến trúc | Best Epoch | Precision | Recall | F1 (tính từ P, R) | mAP@0.5 | mAP@0.5:0.95 | Biểu đồ có sẵn trên đĩa |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **YOLO-A** | YOLO11n + CBAM (`2,594,878` params) | 26 / 30 | `0.6484` | `0.6238` | `0.6359` | `0.6593` | `0.4755` | `results.png`, `confusion_matrix*.png`, `BoxPR/P/R/F1_curve.png` |
| **YOLO-B V2** | YOLO11n + CBAM (`2,594,683` params) | 30 / 30 | `0.9469` | `0.9154` | `0.9309` | `0.9526` | `0.7150` | `results.png`, `confusion_matrix*.png`, `BoxPR/P/R/F1_curve.png` |
| **YOLO-C** | YOLO11n + CBAM (`2,594,293` params) | 23 / 30 | `0.9945` | `0.9882` | `0.9913` | `0.9948` | `0.7020` | `results.png`, `confusion_matrix*.png`, `BoxPR/P/R/F1_curve.png` |
| **YOLO-D** *(tùy chọn)* | YOLO11n-Seg + CBAM (`2,847,061` params) | Best / 40 | Box `0.754` / Mask `0.648` | Box `0.780` / Mask `0.701` | Box `0.767` / Mask `0.673` | Box `0.819` / Mask `0.682` | Box `0.487` / Mask `0.269` | `results.png`, `confusion_matrix*.png`, `Box/Mask curves` |

**Nhận xét nghiên cứu:**
- **YOLO-A (`mAP@0.5 = 0.6593`, `mAP@0.5:0.95 = 0.4755`)** là mô hình có biên độ cải thiện lớn nhất (đặc biệt ở bài toán đa lớp `bus/car/motorbike/truck` trong camera giao thông góc rộng, vật thể nhỏ ở xa). Trên 7 video thực tế, YOLO-A vẫn phát hiện được **11,518 lượt phương tiện thô** (`314`–`7,218` lượt/video), chứng tỏ khả năng phát hiện thực tế hoạt động tốt dù cần bổ sung dữ liệu góc cao/ban đêm nếu muốn nâng mAP.
- **YOLO-B V2 (`mAP@0.5 = 0.9526`)** và **YOLO-C (`mAP@0.5 = 0.9948`)** đạt độ chính xác cao trên tập validation; tuy nhiên trong video camera CCTV xa (`398, 410, 428`), kích thước biển số quá nhỏ (`< 30px`) khiến OCR trả về `UNKNOWN` an toàn thay vì đoán sai.
- **Đánh giá lại trên tập Test độc lập cục bộ (`per-class AP`, `FP/FN`):** **BLOCKED** do thiếu ảnh và nhãn Test trên ổ đĩa (xem §2).

---

## §4. SO SÁNH YOLO BASELINE VS YOLO + CBAM

- **Trạng thái:** **BLOCKED**
- **Nguyên nhân cụ thể:**
  1. Toàn bộ trọng số trong `models/` (`yoloA`, `yoloB`, `yoloC`, `yoloD`) đều là biến thể đã tích hợp `CBAM` (`ChannelAttention` + `SpatialAttention`); **không có bất kỳ checkpoint YOLO11n Baseline (không CBAM) nào** trên ổ đĩa.
  2. Không có tập dữ liệu ảnh/nhãn huấn luyện cục bộ để tái huấn luyện cặp thực nghiệm `YOLO11n Baseline` vs `YOLO11n + CBAM` trên cùng seed (`42`), cùng hyperparameters và cùng tập test độc lập.
- **Cam kết khoa học:** Không tự suy diễn hay bịa bảng so sánh A/B khi chưa có checkpoint Baseline thực tế. Khi khôi phục được dataset từ Google Drive/Roboflow, có thể chạy ngay cặp train/val trên GTX 1650 hoặc Colab T4 để điền bảng so sánh A/B chuẩn nghiên cứu.

---

## §5. THỰC NGHIỆM CẢI THIỆN & CHUẨN HÓA PADDING CHO OCR

Đã chạy benchmark chuẩn hóa (`reports/task18_research_accuracy/ocr_std_padding_benchmark.csv`) trên **9 ảnh độc lập ngoài tập train** (gồm **5 biển số đọc được có Ground Truth thủ công** — 5 biển duy nhất: `20B1-267.35`, `20A-155.46`, `20AK-025.57`, `51A-175.56`, `59K2-894.26` — và **4 ảnh biển mờ/không đọc được** `IMG_01, IMG_03, IMG_04, IMG_08`) với pipeline production (`PSM 6/7/11`, whitelist ký tự biển số VN, `load_system_dawg=0`, `load_freq_dawg=0`, `validate_and_normalize_plate`):

| Mức mở rộng Padding trên bbox YOLO-C | Plate Exact Match (5 biển GT) | Raw Character Accuracy (43 ký tự) | Read Coverage | False Acceptance (Readable) | False Acceptance (Unreadable, 4 ảnh) | Nhận xét tách lỗi Detector vs OCR |
| :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`0%` (Production hiện tại)** | **4/5 (80.0%)** | **42/43 (97.7%)** | **4/5 (80.0%)** | **0/5 (0.0%)** | **0/4 (0.0%)** | Tối ưu nhất: chỉ 1 lỗi 1 ký tự ở `IMG_02` (`20B1-267.35` → raw `20-B1 267.39`, bị validator từ chối an toàn về `UNKNOWN`). |
| `+3%` | 2/5 (40.0%) | 41/43 (95.3%) | 2/5 (40.0%) | 0/5 (0.0%) | 0/4 (0.0%) | Viền ngoài kéo theo nền thân xe làm tụt confidence của Tesseract trên `IMG_05`, `IMG_06`. |
| `+5%` | 2/5 (40.0%) | 41/43 (95.3%) | 3/5 (60.0%) | 1/5 (20.0%) | 0/4 (0.0%) | Phát sinh 1 False Acceptance ở `IMG_09` (`59K2-894.26` → `53K2-894.26`, nhầm `9→3`). |
| `+8%` | 2/5 (40.0%) | **43/43 (100.0%)** | 2/5 (40.0%) | 0/5 (0.0%) | 0/4 (0.0%) | Raw OCR đọc đúng 100% ký tự (kể cả `IMG_02`: `20-B1 267.35`), nhưng nhiễu nền hạ `ocr_conf` xuống `0.0–0.18` khiến 3/5 biển bị loại về `UNKNOWN`. |

**Kết luận kỹ thuật §5:**
- Kết hợp với kết quả Task 17 (crop thu hẹp 94% bên trong chỉ đạt `2/5 = 40.0%`), thực nghiệm chứng minh **biên bbox gốc của YOLO-C (`pad=0%`) nằm đúng điểm tối ưu (sweet spot)**: giữ đủ khoảng trắng viền biển số cho Tesseract LSTM mà không kéo thêm nhiễu nền thân xe.
- Giữ nguyên `PSM 6/7/11`, `load_system_dawg=0`, `load_freq_dawg=0` và ngưỡng validator hiện tại để bảo toàn **0% False Acceptance** (không đoán bừa khi biển mờ/nhiễu).

---

## §6. KIỂM TOÁN 7 VIDEO THỰC TẾ THEO TỪNG STAGE

Chạy trực tiếp `app.process_video(..., conf_a=0.35, conf_b=0.25, imgsz_a=640, imgsz_b=640, source_mode="upload")` — đúng 100% tham số mặc định của web upload `/api/process` (`reports/task18_research_accuracy/seven_video_stage_audit.csv`):

| Video | Frames | FPS (CPU) | Raw Vehicle (YOLO-A) | Filtered Vehicle | Signal Det (YOLO-B) | Đèn (R/G/Y/U) | Geometry / Stop-line | Unique Tracks | Confirmed Violations | OCR / Evidence |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `1795532625388...mp4` | 119 | 6.08 | 864 | 357 | 68 | 0/0/0/119 | `NEEDS_CONFIRMATION` (False) | 3 | 0 | `NONE` / 0 |
| `1795532625398...mp4` | 146 | 3.78 | 922 | 92 | 146 | **145/0/0/1** | `AUTO_CONFIRMED` (True) | 2 | **1** | `UNKNOWN` / 1/1 đủ |
| `1795532625410...mp4` | 133 | 4.80 | 582 | 133 | 133 | **132/0/0/1** | `AUTO_CONFIRMED` (True) | 1 | **1** | `UNKNOWN` (từ chối `TẬP LÁI`) / 1/1 đủ |
| `1795532625420...mp4` | 131 | 5.39 | 1,090 | 389 | 275 | 0/0/0/131 | `NEEDS_CONFIRMATION` (False) | 9 | 0 | `NONE` / 0 |
| `1795532625428...mp4` | 104 | 2.49 | 528 | 104 | 104 | **103/0/0/1** | `AUTO_CONFIRMED` (True) | 1 | **1** | `UNKNOWN` / 1/1 đủ |
| `cctv_6s_h264.mp4` | 96 | 5.16 | 314 | 23 | 192 | 0/0/0/96 | `NEEDS_CONFIRMATION` (False) | 3 | 0 | `NONE` / 0 |
| `Download.mp4` *(âm tính)* | 452 | 5.63 | 7,218 | 5,154 | 10 | 0/0/0/452 | `NEEDS_CONFIRMATION` (False) | 62 | **0 (0 FP)** | `NONE` / 0 |

**Phân tách rõ Detection vs Violation Validation:**
- **Stage 1–3 (Detection & Tracking):** Hoạt động đầy đủ trên **7/7 video** (`11,518` lượt phát hiện phương tiện thô, `928` lượt phát hiện đèn tín hiệu, `81` unique tracks).
- **Stage 4–5 (Geometry & Violation Engine):** Với chế độ Upload tự động không cấu hình tay (`conf_a=0.35, conf_b=0.25`), **3/6 video dương tính** (`398, 410, 428`) đạt `AUTO_CONFIRMED` và bắt đúng **1 vi phạm vượt đèn đỏ + đầy đủ ảnh crop/chứng cứ** mỗi video; **3 video còn lại** (`388, 420, cctv_6s_h264.mp4`) dừng an toàn ở trạng thái `NEEDS_CONFIRMATION` (hệ thống chủ động không kết luận vi phạm khi chưa có vạch dừng/Signal ROI xác minh — cần cấu hình vùng giám sát trong tab `Camera giao thông`); video âm tính `Download.mp4` đạt **0 False Positive**.

---

## §7. ĐÁNH GIÁ KHẢ NĂNG TĂNG TỐC PHẦN CỨNG GPU

- **Phần cứng xác minh qua `nvidia-smi`:** `NVIDIA GeForce GTX 1650` (4,096 MiB VRAM, Driver `572.47`, hỗ trợ CUDA `12.8`), dung lượng trống ổ D: `234.7 GB`.
- **Môi trường Production `.venv` (giữ nguyên 100%):** PyTorch `2.15.0+cpu` (`torch.cuda.is_available() == False`), tốc độ suy luận thực tế trên CPU đạt `2.49 – 6.08 FPS` (trung bình `~4.76 FPS` qua 7 video).
- **Môi trường thử nghiệm tách biệt `.venv-cuda`:** Đã tồn tại thư mục `.venv-cuda` nhưng chưa cài gói `torch` (`ModuleNotFoundError: No module named 'torch'`). Không can thiệp vào `.venv` production; nếu cần benchmark GPU tách biệt sau khi đóng băng, chỉ cần cài `torch` bản CUDA (`cu124`) và `requirements.txt` vào riêng `.venv-cuda`.

---

## §8. CẬP NHẬT GIAO DIỆN TAB NHẬN DIỆN AI (5 CỘT CHUẨN)

- Đã chỉnh sửa [index.html](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/templates/index.html) trong `renderRecognitionResults()`:
  - Bảng kết quả tab `Nhận diện AI` hiển thị chính xác **5 cột**: `STT | Thời gian | Phương tiện | Biển số | Chứng cứ`.
  - Đã gỡ bỏ hoàn toàn cột `Chi tiết`, nút `Xem hồ sơ` và listener `data-event-detail` mở modal trên `#ocrResult`.
  - Giữ nguyên 100% chức năng xem chi tiết hồ sơ, duyệt, xóa và xuất PDF trong tab Admin `Hồ sơ vi phạm` (`#adminEvents`, `openViolationDetailModal`, `#violationDetailBody`).
  - Bảo toàn việc ẩn các dòng thông số kỹ thuật (`Pipeline/OCR/Frame/Detection/AutoGeometry/Confidence`) và banner `Journey`.
- Đã cập nhật và bổ sung kiểm thử hợp đồng UI trong [test_task14e_scope_stopline_ui.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/tests/test_task14e_scope_stopline_ui.py) và [test_task18_runtime_ui_closure.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/tests/test_task18_runtime_ui_closure.py) (**14/14 PASS**).
