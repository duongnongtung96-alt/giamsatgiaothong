# TASK 27/11 — COMPLETE MAIN HYBRID AI MODELS REPORT (YOLO11n + CBAM)

**Ngày thực hiện:** 2026-11-27  
**Phạm vi:** Kiểm kê toàn bộ `training_results/` & `models/`, xác minh computational graph CBAM thực tế, đánh giá inference từng model (YOLO-A/B/C/D), kiểm thử 8 kịch bản vi phạm bắt buộc, đối chiếu tích hợp E2E và chốt điều kiện giữ nguyên cho huấn luyện **YOLO11n Baseline (không Attention)** vào ngày mai.  
*(Không triển khai baseline hôm nay; không sửa đổi trọng số hybrid production.)*

---

## A & B. Training Result & Checkpoint Audit (Truy xuất trực tiếp từ đĩa & SHA256)

| Model | Training Status | Checkpoint Production (`SHA256_16`) | Architecture | Attention (Verified in Graph) | Dataset (`args.yaml`) | Epochs | Best Val Metrics (`results.csv`) | Integration Status |
| :--- | :---: | :--- | :--- | :--- | :--- | :---: | :--- | :--- |
| **YOLO-A** (Vehicle) | `COMPLETE` | `models/yoloA/best.pt` (`576CABAF4DCC3DB5`, `5.23 MB`) *(lưu ý: `models/yolo-A/best.pt` `D3BF314B...` là bản cũ không dùng)* | `YOLO11n` (`DetectionModel`, `2,594,878` params, 4 classes: `bus, car, motorbike, truck`) | **CBAM** tại **Layer 17** (P3 Neck `(1,64,80,80)`) | `/content/VehicleDataset_TrafficCamera_VN-7` *(MISSING LOCALLY)* | 30 (Best ep 26) | P=`0.6484`, R=`0.6238`, F1=`0.6359`, mAP@50=`0.6593`, mAP@50-95=`0.4755` | **COMPLETE** (Core required) |
| **YOLO-B** (Signal V2) | `COMPLETE` | `models/yoloB/best.pt` == `yoloB_finetuned_v2.pt` == `training_results/yoloB/V2_finetune_30epochs/best.pt` (`E1A3490112B73544`, `5.23 MB`) | `YOLO11n` (`DetectionModel`, `2,594,683` params, 3 classes: `0:green, 1:red, 2:yellow`) | **CBAM** tại **Layer 17** (P3 Neck `(1,64,80,80)`) | `/content/traffic_light_new/data_finetune_checked.yaml` *(MISSING LOCALLY)* | 30 (Best ep 30) | P=`0.9469`, R=`0.9154`, F1=`0.9309`, mAP@50=`0.9526`, mAP@50-95=`0.7150` | **COMPLETE** (Core required + `roi_imgsz=480` + `SignalStateSmoother` + confirmed ROI lamp verify) |
| **YOLO-C** (Plate) | `COMPLETE` | `models/yoloC/best.pt` (`41652FC8A0C83E67`, `5.23 MB`) | `YOLO11n` (`DetectionModel`, `2,594,293` params, 1 class: `license_plate`) | **CBAM** tại **Layer 17** (P3 Neck `(1,64,80,80)`) | `/content/Traffic_AI_Graduation/datasets/yolo_b/merged/roboflow_clean_v1` *(MISSING LOCALLY)* | 30 (Best ep 23) | P=`0.9945`, R=`0.9882`, F1=`0.9913`, mAP@50=`0.9948`, mAP@50-95=`0.7020` | **COMPLETE** (On-demand ONLY on confirmed violators + Tesseract OCR) |
| **YOLO-D** (Stop-line Seg) | `COMPLETE` | `models/yoloD/best.pt` (`68575DF006A5D0A6`, `5.74 MB`) | `YOLO11n-Seg` (`SegmentationModel`, `2,847,061` params, 1 class: `stop_line`) | **CBAM** tại **Layer 17** (P3 Neck `(1,64,80,80)`) | `/content/YOLO_D_dataset/data_721.yaml` (1,516/433/217 ảnh, *MISSING LOCALLY*) | 40 | Box mAP@50=`0.819` / Mask mAP@50=`0.682` (Box mAP@50-95=`0.487` / Mask=`0.269`) | **PARTIAL / OPTIONAL** (Chạy trong `AutoGeometry` cùng OpenCV/Hough; chỉ dùng khi đạt đủ geometric gates, nếu không fallback OpenCV) |

- **Kiểm tra ảnh mới trong `datasets/test_videos/`:** Không có file ảnh tĩnh nào trong `datasets/test_videos/` (chỉ có 7 video MP4 độc lập + 1 bản copy `1795532625428... - Copy.mp4`). Đã xác minh thêm trên 2 frame trích thực tế (`398 f70`, `Download f90`) và 2 ảnh trong `uploads/` (`plate_IMG05_20A15546`, `recent_upload_bien_so`).

---

## C. Architecture & Attention Verification (Chứng minh thực thi trong Computational Graph)

Đã đăng ký `register_forward_hook` trực tiếp lên từng lớp Attention và chạy forward tensor `(1, 3, 640, 640)` qua cả 4 model (`reports/task27_hybrid_models/task27_hybrid_audit.json`):
- **Cả 4 mô hình (YOLO-A, YOLO-B, YOLO-C, YOLO-D)** đều có module **`CBAM` (`ChannelAttention` + `SpatialAttention`)** gắn trực tiếp tại **Layer 17** (nhánh P3 small-object Neck đầu vào trực tiếp của `Detect`/`Segment` head `[17, 20, 23]`).
- **Xác minh hook thực thi:** `in_shape = (1, 64, 80, 80) → out_shape = (1, 64, 80, 80)` trên cả 4 model — chứng minh CBAM thực sự nằm trong computational graph chứ không chỉ là tên file hay metadata.

---

## D. Standalone Inference Result từng Model (CPU, Warmed-up `640×640`)

Thời gian load toàn bộ 4 model: **`0.255s`** (`Python 3.11.9`, `PyTorch 2.15.0+cpu`, `Ultralytics 8.4.208`, `OpenCV 5.0.0`, `Intel 8-core CPU`, `16.96 GB RAM`).

| Model | Latency (ms/frame) | Kết quả thực tế trên mẫu kiểm chứng | Nhận xét vai trò |
| :--- | :---: | :--- | :--- |
| **YOLO-A** | `47.6 – 96.9 ms` | `398 f70`: `7` phương tiện (`car 0.919`, `motorcycle 0.848`...); `Download f90`: `18` phương tiện (`truck 0.860`, `car`, `motorcycle`); `recent_upload`: `4` phương tiện (`car 0.922`). | Phát hiện đa lớp tốt cả ở cự ly xa; kết hợp `DetectionFilter` + `VehicleZoneFilter` để loại làn đối diện & ngoài corridor. |
| **YOLO-B** | `46.3 – 54.4 ms` | `398 f70`: `2` `red_light` (`0.362, 0.266`). Kết hợp `roi_imgsz=480` + confirmed ROI lamp verify + `SignalStateSmoother`: `99.34%` frame accuracy, `0` flicker trên `Download.mp4` (`GREEN→YELLOW→RED`). | Chính xác cao trong confirmed ROI; trên full-frame đèn ngang nhỏ (`Download f90`) dễ rớt nếu chưa khóa Signal ROI. |
| **YOLO-C** | `44.0 – 52.8 ms` | `plate_IMG05`: phát hiện biển (`0.274`) → Tesseract OCR ra chính xác **`20A-155.46`** (`ocr_conf=0.79`). Chỉ chạy on-demand khi ViolationEngine xác nhận vi phạm (không chạy mọi frame). | 4/5 (`80.0%`) Plate Exact Match, `97.7%` Char Accuracy, `0%` False Acceptance trên ảnh biển rõ ngoài tập train. |
| **YOLO-D** | `58.6 – 75.5 ms` | `recent_upload`: `stop_line` (`conf=0.364`, `has_masks=True`, `[373,490,573,507]`); `Download f90`: `stop_line` (`conf=0.180`, `has_masks=True`). | Chạy tự động trong `AutoGeometry` (`source/media_analysis.py:2455`); chỉ được chọn nếu vượt qua toàn bộ geometric gates, ngược lại fallback OpenCV/Hough. |

Ảnh kết quả trực quan đã lưu: `vis_frame_398_f70.jpg`, `vis_frame_Download_f90.jpg`, `vis_plate_IMG05_20A15546.jpg`, `vis_recent_upload_bien_so.jpg`.

---

## E, F & G. Kiểm thử 8 kịch bản vi phạm (§VI), Tích hợp E2E & Hiệu năng Pipeline

- **8/8 kịch bản vi phạm bắt buộc (`all_8_passed: true`):**
  1. Xe đi khi đèn xanh → `0` vi phạm (`PASS`)
  2. Xe dừng trước vạch khi đèn đỏ → `0` vi phạm (`PASS`)
  3. Xe vượt vạch khi đèn đỏ → `1` vi phạm (`PASS`)
  4. Xe vượt vạch khi đèn xanh rồi sau đó chuyển đỏ → `0` vi phạm (`PASS`)
  5. Xe ở làn đối diện → `0` vi phạm (`PASS`)
  6. Xe ngoài Enforcement Corridor → `0` vi phạm (`PASS`)
  7. Đèn `UNKNOWN` → `0` vi phạm (`PASS`)
  8. Nhiều xe cùng xuất hiện (1 vượt đỏ, 1 dừng, 1 ngược chiều) → chỉ bắt đúng `track_id = 1` (`PASS`)
- **Hiệu năng & kết quả E2E trên 7 video thật (từ Task 19, cùng codebase không đổi):**
  - Tốc độ pipeline CPU: **`2.44 – 5.23 FPS`** (YOLO-C & OCR chỉ chạy on-demand cho xe vi phạm, không chạy lặp trên mọi frame).
  - `3/6` video dương tính (`398, 410, 428`) đạt `AUTO_CONFIRMED`, bắt đúng `1` vi phạm/video tại đúng frame crossing khi đèn `RED`, đầy đủ ảnh crop & chứng cứ; `388, 420, cctv_6s_h264.mp4` dừng an toàn ở `NEEDS_CONFIRMATION`; `Download.mp4` đạt **`0` False Positive**.
  - Regression toàn hệ thống hiện tại: **`346/346 PASS`**, `ACTUAL_EXIT_CODE: 0`.

---

## H & I. Lỗi đã xử lý & Các vấn đề chưa hoàn thiện

- **Đã hoàn thiện ổn định (Task 18 + 18A + 19):** `roi_imgsz=480`, `SignalStateSmoother` có bounded hold + chuyển pha 1 frame không rò `RED`, `verify_signal_roi_lamp_state` cho confirmed ROI, overlay tiếng Việt 3 màu, bảng kết quả 5 cột tab Nhận diện AI.
- **Giới hạn còn tồn tại (trung thực, không che giấu):**
  1. **Dataset huấn luyện (`train/val/test`) không có trên ổ đĩa cục bộ** (nằm trên Google Colab/Drive) → chưa thể chạy audit trùng lặp/leakage hoặc `yolo val` trên tập test độc lập cục bộ (`BLOCKED`).
  2. **YOLO-A có `mAP@50 = 0.6593`** (thấp nhất trong 4 model) — nếu có dataset gốc sau này nên ưu tiên cải thiện dữ liệu góc rộng/vật thể xa cho YOLO-A.
  3. **`datasets/test_videos/` chưa có ảnh tĩnh mới** và chỉ có `Download.mp4` chứa chuyển pha `GREEN→YELLOW→RED` (chưa có clip `RED→GREEN`).
  4. **Môi trường production chạy CPU-only** (`torch 2.15.0+cpu`, dù máy có GTX 1650 4 GB VRAM).

---

## J. Đánh giá khả năng dùng mô hình Hybrid làm mô hình chính

- **Kết luận: `COMPLETE` cho vai trò mô hình chính Hybrid (YOLO11n + CBAM) trong hệ thống đồ án**, sẵn sàng làm mốc chuẩn (primary hybrid system) để đối chứng với YOLO11n Baseline vào ngày mai. Cả 4 checkpoint load nhanh (`0.255s`), CBAM thực thi thật tại Layer 17, 8/8 kịch bản vi phạm PASS, 3 trạng thái đèn đạt `99.34%` trên `Download.mp4` (confirmed ROI), và `346/346` regression tests PASS.

---

## K. Cấu hình & điều kiện BẮT BUỘC GIỮ NGUYÊN cho ngày mai huấn luyện YOLO11n Baseline

Để phép so sánh **YOLO11n Baseline (không Attention)** vs **YOLO11n + CBAM (Hybrid)** ngày mai có giá trị khoa học tuyệt đối (công bằng 100%, không lệch biến số):
1. **Kiến trúc:** Dùng đúng `yolo11n.yaml` (cho A/B/C) và `yolo11n-seg.yaml` (cho D), **chỉ bỏ duy nhất module CBAM ở Layer 17**, giữ nguyên Backbone/Neck/Head `nc` và `names` tương ứng từng model.
2. **Dataset & Split:** Dùng **chính xác cùng tập `train / valid / test`** của bản Hybrid (khôi phục từ Google Drive / Roboflow theo đường dẫn trong `args.yaml`: `VehicleDataset_TrafficCamera_VN-7`, `traffic_light_new`, `roboflow_clean_v1`, `YOLO_D_dataset`). Không đánh giá trên 2 tập dữ liệu khác nhau.
3. **Hyperparameters cố định (từ `args.yaml`):**
   - `imgsz=640`, `batch=8`, `seed=42`, `deterministic=True`, `amp=True`, `close_mosaic=10`
   - **YOLO-A:** `epochs=30`, `optimizer=auto`, `lr0=0.01`, `lrf=0.01`, `mosaic=0.5`, `fliplr=0.0`
   - **YOLO-B V2:** `epochs=30`, `optimizer=AdamW`, `lr0=0.0005`, `lrf=0.01`, `mosaic=1.0`, `fliplr=0.5`
   - **YOLO-C:** `epochs=30`, `optimizer=auto`, `lr0=0.01`, `lrf=0.01`, `mosaic=0.3`, `fliplr=0.0`
4. **Cô lập thư mục xuất:** Lưu toàn bộ kết quả baseline vào `training_results/baseline_yolo11n/` và `models_baseline/` — **tuyệt đối không ghi đè `models/yoloA..D/best.pt`**.
5. **Tiêu chí so sánh ngày mai:** Đối chiếu cùng trên tập Validation/Test độc lập và cùng bộ video thực tế: `Params`, `GFLOPs`, `Precision`, `Recall`, `F1`, `mAP@0.5`, `mAP@0.5:0.95`, `Latency (ms)` và `FPS`.
