# 10 – DATASET & MODEL TRAINING FORENSIC AUDIT

Tất cả số liệu dưới đây được trích xuất nguyên văn từ các tệp log trong `training_results/` và `models/`. Bất kỳ thông số nào không có bằng chứng trong log gốc được ghi rõ là **`NOT_AVAILABLE`** (không tự suy diễn).

---

## 1. Bảng tổng hợp thông số huấn luyện & Metrics theo từng mô hình

| Thông số | YOLO-A (50K — **ACTIVE**) | YOLO-B V2 (**ACTIVE**) | YOLO-B FINAL 35K (*ROLLED BACK / BACKUP*) | YOLO-C Hybrid (*ACTIVE `41652FC8` vs 40K `083A8FF9`*) | YOLO-D 40E (**ACTIVE**) |
|---|---|---|---|---|---|
| **Trạng thái production** | **ACTIVE** (`AF0D61101F345B00`) | **ACTIVE** (`E1A3490112B73544`) | Lưu backup (`1501A053F8E443C8`) — gây FP biển báo trên `12H` | **ACTIVE:** `41652FC8A0C83E67`; Log `results.csv` thuộc bản 40K `083A8FF9` (backup) | **ACTIVE** (`68575DF006A5D0A6`) |
| **Kiến trúc** | Hybrid YOLO11n + CBAM (L17) | Hybrid YOLO11n + CBAM (L17) | Hybrid YOLO11n + CBAM (L17) | Hybrid YOLO11n + CBAM (L17) | Hybrid YOLO11n-seg + CBAM (L17) |
| **Nguồn log gốc** | `training_results/yoloA/YOLO_A_Hybrid_CBAM_50K_20261130_171153/` | `models/yoloB/model_info.json` | `training_results/yoloB/YOLOB_FINAL_35K/` | `models/yoloC/args.yaml`, `training_results/yoloC/results.csv` | `training_results/yoloD/args.yaml`, `results.csv`, `train_config.json` |
| **Dataset / Quy mô** | `yoloA_50k` — **50,000 ảnh** | `NOT_AVAILABLE` trong repo | `YOLOB_FINAL_35K` — **35,000 ảnh** | `YOLO_C_Vietnam_40K/FINAL_40K` (40K ảnh theo đường dẫn; số ảnh chính xác `NOT_AVAILABLE`) | `YOLO_D_dataset/data_721.yaml` (tổng ảnh chính xác `NOT_AVAILABLE`) |
| **Split Train / Val / Test** | `35,000 / 10,000 / 5,000` | `NOT_AVAILABLE` | `24,500 / 7,000 / 3,500` | `NOT_AVAILABLE` | Tỷ lệ gợi ý `7:2:1` theo tên file (`data_721.yaml`), số cụ thể `NOT_AVAILABLE` |
| **Image size / Epochs / Batch** | `640` / `50` / `8` | `NOT_AVAILABLE` | `640` / `50` / `32` | `640` / `50` / `16` | `640` / `40` / `8` |
| **Optimizer / Seed / AMP** | `AdamW` / `42` / `amp` (`args.yaml`) | `NOT_AVAILABLE` | `AdamW` / `42` | `AdamW` / `42` / `amp=true`, `cos_lr=true` | `AdamW` / `42` / `lr0=0.001`, `lrf=0.01`, `wd=0.0005`, `cos_lr=true`, `amp=true` |
| **Môi trường / Phần cứng** | Google Colab (`/content/...`, GPU `"0"`) | `NOT_AVAILABLE` | Google Colab — **NVIDIA A100** (theo `YOLOB_FINAL_README.txt`) | Google Colab (`/content/...`, GPU `"0"`) | Google Colab (`/content/...`, GPU `"0"`) |
| **Training duration** | `NOT_AVAILABLE` | `NOT_AVAILABLE` | `NOT_AVAILABLE` | `NOT_AVAILABLE` | `NOT_AVAILABLE` |
| **Val Precision (Box)** | `0.82620` (ep 50) | `NOT_AVAILABLE` | `0.95402` (ep 49) | `0.98731` (ep 50 — log 40K) | `0.76343` (ep 39) |
| **Val Recall (Box)** | `0.72113` (ep 50) | `NOT_AVAILABLE` | `0.88644` (ep 49) | `0.98209` (ep 50 — log 40K) | `0.77225` (ep 39) |
| **Val mAP@50 (Box)** | `0.80866` (ep 50) | `NOT_AVAILABLE` | `0.92218` (ep 49) | `0.98857` (ep 50 — log 40K) | `0.82487` (ep 39) |
| **Val mAP@50-95 (Box)** | `0.64893` (ep 50) | `NOT_AVAILABLE` | `0.71640` (ep 49) | `0.73356` (ep 50 — log 40K) | `0.48538` (ep 39) |
| **Val Mask Metrics (YOLO-D)** | — | — | — | — | `P(M)=0.64846`, `R(M)=0.69575`, `mAP50(M)=0.67629`, `mAP50-95(M)=0.26648` |
| **Independent Test Metrics** | `NOT_AVAILABLE` trong repo | `NOT_AVAILABLE` | `P=0.9560, R=0.8690, mAP50=0.9031, mAP50-95=0.7058` (`independent_test_metrics.json`) | `NOT_AVAILABLE` | `NOT_AVAILABLE` |

---

## 2. Phân biệt Baseline YOLO11n vs Hybrid YOLO11n + CBAM & Lưu ý trung thực

1. **Bằng chứng kiến trúc Hybrid CBAM trong 4 checkpoint đang chạy:** Đã xác minh 100% bằng `load_models()` — cả 4 checkpoint (`YOLO-A`, `YOLO-B`, `YOLO-C`, `YOLO-D`) đều có module `CBAM` tại **Layer 17** (`Detect/Segment` nhận đầu vào từ `[17, 20, 23]`).
2. **Dữ liệu so sánh định lượng Baseline (không CBAM) vs Hybrid CBAM:** Trong thư mục `training_results/` hiện tại **KHÔNG có tệp `results.csv` của bản Baseline (không CBAM)** cho YOLO-A, YOLO-B, YOLO-C và YOLO-D → Đánh dấu **`NOT_AVAILABLE`** trong repo hiện tại (nếu cần đưa bảng so sánh Baseline vs Hybrid CBAM vào Chương Thực nghiệm, cần bổ sung file log gốc từ Google Drive/Colab).
3. **Lưu ý quan trọng về đồng bộ checkpoint và log cho báo cáo tốt nghiệp:**
   - **YOLO-B:** Bản đang chạy ổn định 5/5 video là **V2 (`E1A3490112B73544`)**; bản **FINAL 35K (`1501A053F8E443C8`)** đạt mAP50 `0.9031` trên tập test độc lập 3,500 ảnh nhưng gặp domain shift (nhận nhầm biển báo tròn đỏ với `conf=0.738` trên video thực địa `12H`) nên đã rollback về V2 ở lượt Hotfix 2026-12-01. **Không được gắn nhầm metrics 35K vào mô hình V2 đang chạy mà phải trình bày rõ sự đánh đổi giữa benchmark offline và độ ổn định thực địa.**
   - **YOLO-C:** Tương tự, log `results.csv` (`mAP50=0.98857`) thuộc đợt train 40K (`083A8FF911B3BC8B`), còn checkpoint đang chạy thực tế là bản Hybrid CBAM (`41652FC8A0C83E67`) do bản 40K cắt hẹp biên trái làm hỏng OCR trên clip `12H`.
