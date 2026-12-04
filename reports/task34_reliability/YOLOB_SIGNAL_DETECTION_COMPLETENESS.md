# YOLOB_SIGNAL_DETECTION_COMPLETENESS — TASK 34 PHASE 3

**Mục tiêu:** Kiểm toán độc lập khả năng phát hiện đầy đủ đầu đèn giao thông (đèn ngang, đèn dọc, nhiều bóng, đa khía cạnh, điều kiện thiếu sáng và vật thể gây nhầm) của **`YOLO-B` (`models/yoloB/best.pt`, `imgsz=640`, `conf=0.25`)** trên toàn bộ **7 video chính thức** trong `datasets/test_videos/`.

---

## 1. Tập Ground Truth độc lập (21 khung hình, 30 đầu đèn đủ điều kiện)

Mỗi video được trích 3 khung hình đại diện (đầu/giữa/cuối) kèm lưới tọa độ `100 px` (`reports/task34_reliability/phase3_yolob/frames/*_grid.jpg`) và gán nhãn Ground Truth độc lập bằng kiểm tra trực quan (`phase3_ground_truth.json`):

| Video | Số frame GT | Đầu đèn đủ điều kiện (`eligible=True`) | Hướng | Trạng thái GT |
|---|---|---|---|---|
| `1795532625388_...mp4` | 3 (`f10, 59, 104`) | `388_H1` `[605,32,697,65]` + `388_V1` `[1069,215,1107,325]` | 1 Ngang + 1 Dọc | Red |
| `1795532625398_...mp4` | 3 (`f10, 73, 131`) | `398_H1` `[603,44,690,77]` + `398_V1` `[1048,220,1086,333]` | 1 Ngang + 1 Dọc | Red |
| `1795532625410_...mp4` | 3 (`f10, 66, 118`) | `410_H1` `[706,13,795,48]` *(đèn trái quay lưng, không tính)* | 1 Ngang | Red |
| `1795532625420_...mp4` | 3 (`f10, 65, 116`) | `420_H1` `[608,49,697,82]` + `420_V1` `[1045,224,1084,335]` | 1 Ngang + 1 Dọc | Red |
| `1795532625428_...mp4` | 3 (`f10, 52, 89`) | `428_V1` `[575,0,616,98]` | 1 Dọc | Red |
| `Download.mp4` | 3 (`f20, 180, 360`) | `DL_H1` `[505,68,575,96]` | 1 Ngang | `f20`: Green; `f180,360`: Red |
| `Clip-12H-019.21-Vuot.mp4` | 3 (`f10, 140, 185`) | `12H_V1` `[1195,240,1278,408]` *(đa khía cạnh, ban đêm)* | 1 Dọc | `f10`: Yellow; `f140,185`: Red (+ `→` xanh) |
| **Tổng cộng** | **21 frames** | **30 đầu đèn GT** (`15` Ngang + `15` Dọc) | `15` H / `15` V | `28` Red, `1` Yellow, `1` Green |

---

## 2. Kết quả định lượng Raw `YOLO-B` vs Hậu xử lý (Layer 1 vs Layer 2)

### 2.1. Tổng thể (30 đầu đèn GT)
| Chỉ số | Raw `YOLO-B` (`IoU >= 0.30`) | Raw `YOLO-B` (`center-in-GT`) | Sau Hậu xử lý (Layer 2) |
|---|---:|---:|---:|
| True Positives (TP) | **13 / 30** | **19 / 30** | 19 / 30 *(không tạo box giả)* |
| False Negatives (FN) | **17 / 30** | **11 / 30** | 11 / 30 |
| False Positives (FP) | **7** | **7** | **0** *(khử 7/7 = 100%)* |
| Duplicate boxes (trùng đầu đèn) | **2** | **2** | **0** *(khử 2/2 = 100%)* |
| Precision | **59.09%** | **67.86%** | **100.00%** *(trên các đầu đèn đã khớp)* |
| Recall | **43.33%** | **63.33%** | **63.33%** |
| F1-score | **0.5000** | **0.6552** | — |
| Classification Accuracy (`Red/Yellow/Green`) | — | **94.74%** (`18/19`) | **100.00%** (`19/19`) |

### 2.2. Tách riêng Đèn Ngang (Horizontal) vs Đèn Dọc (Vertical) — Phát hiện trọng yếu
| Nhóm hình học đèn | GT | Raw TP (`IoU >= 0.30`) | Raw TP (`IoU >= 0.50`) | Raw TP (`center-in-GT`) | Recall (`IoU >= 0.30`) | Recall (`center`) | Raw Class Acc |
|---|---:|---:|---:|---:|---:|---:|---:|
| **A. Đèn ngang (Horizontal)** | **15** | **0** | **0** | **5** | **0.00%** | **33.33%** | 100% (`5/5`) |
| **B. Đèn dọc (Vertical)** | **15** | **13** | **7** | **14** | **86.67%** | **93.33%** | 92.86% (`13/14`) *(→ **100%** sau Layer 2)* |

### 2.3. Theo trạng thái màu đèn
| Trạng thái GT | Số lượng GT | Raw phát hiện (`center`) | Raw đúng màu | Sau Layer 2 đúng màu |
|---|---:|---:|---:|---:|
| **Red** | 28 | 18 (`64.3%`) | 17 (`94.4%`) | **18 (`100.0%`)** |
| **Yellow** | 1 | 1 (`100.0%`) | 1 (`100.0%`) | **1 (`100.0%`)** |
| **Green** *(ngang trên `Download.mp4 f20`)* | 1 | **0 (`0.0%`)** | 0 | 0 *(raw YOLO-B bỏ sót hoàn toàn)* |

---

## 3. Phân tầng nguyên nhân lỗi (Theo 7 tầng mục 3.5)

| Loại lỗi quan sát được | Số lượng | Tầng gây lỗi chính xác | Giải thích kỹ thuật |
|---|---:|---|---|
| Bỏ sót đầu đèn ngang (`388_H1`, `398_H1`, `410_H1`, `420_H1`, `DL_H1`) | **10/15** miss hoàn toàn + **5/15** chỉ đóng khung 1 bóng đơn (`IoU < 0.30`) | **Tầng 1 — Raw `YOLO-B` không phát hiện** | Trọng số `models/yoloB/best.pt` học chủ yếu trên đèn dọc; khi gặp thanh đèn ngang 3 bóng, model hoặc bỏ sót hoàn toàn (như `Download.mp4`: `0/3`, `388_H1`: `0/3`) hoặc chỉ đóng khung 1 bóng đỏ đơn lẻ (`~26×40 px` thay vì cả thanh ngang `~90×33 px`). |
| Bỏ sót 1 frame đèn dọc ban đêm (`Clip-12H f185` full-frame) | **1/15** | **Tầng 1 — Raw `YOLO-B` drop ở full-frame** | Ở full-frame `1572×1080 -> 640`, `f185` rớt ngưỡng `0.25`; trong runtime pipeline, **Confirmed ROI Crop + Temporal Smoothing** bù hoàn toàn (`328/328` frame đỏ ổn định). |
| Phân loại sai đèn đỏ + mũi tên xanh thành `green` (`Clip-12H f140`) | **1/19** | **Tầng 1 — Raw `YOLO-B` → Đã sửa ở Tầng 6** | Raw `YOLO-B` không có class mũi tên nên gán nhãn `green`; `analyze_signal_head_aspects()` sửa chính xác thành `red` (`100%` class accuracy). |
| 7 False Positives (áo phản quang vàng `388 f104`, mũ/áo đỏ người đi xe máy `410 f10/f66`, áo xanh người đi xe máy `Download f20/f360`, biển cấm đỗ `Clip-12H f10`, đèn cổng `Clip-12H f10`) | **7** | **Tầng 1 — Raw `YOLO-B` → Đã khử 100% ở Tầng 3/6** | `_filter_unconfirmed_signal_detections()` (lọc bbox nằm trong xe YOLO-A + lọc biển báo phản quang + lọc đèn cắt mép trên) khử **`7/7` FP (`fp_after_post = 0`)**. |
| 2 Duplicate boxes chồng lấn (`398 f73`, `420 f65`) | **2** | **Tầng 1 — Raw `YOLO-B` → Đã khử 100% ở Tầng 4** | NMS liên lớp (`suppress_overlapping_signal_detections`) khử **`2/2` box trùng (`duplicates_after_post = 0`)**. |

---

## 4. Kết luận Phase 3 (Trung thực tuyệt đối)

- **KHÔNG thể tuyên bố `YOLO-B` phát hiện đầy đủ mọi đầu đèn ngang và dọc.**
- **Điểm mạnh đã xác minh:**
  - Trên **đèn dọc (Vertical)**: Raw `YOLO-B` đạt **`93.3%` Recall (`center`) / `86.7%` (`IoU >= 0.30`)**, kết hợp với Layer 2 hậu xử lý đạt **`100%` độ chính xác trạng thái**, **`0` FP**, **`0` duplicate**.
- **Hạn chế mô hình thật đã định lượng (Tầng 1 — Raw `YOLO-B`):**
  - Trên **đèn ngang (Horizontal)**: Raw `YOLO-B` chỉ đạt **`33.3%` Recall (`center`) và `0.0%` (`IoU >= 0.30`)**, bỏ sót hoàn toàn đèn ngang trên `Download.mp4` (`0/3`) và `388_H1` (`0/3`).
  - Lý do 5/7 video (`388, 398, 410, 428, Clip-12H`) vẫn vận hành chính xác ở cấp pipeline là nhờ có **đầu đèn dọc song song** (`388, 398, 428, Clip-12H`) hoặc pha **AutoGeometry xoay 90° + Confirmed ROI Crop** (`410`).
- **Tệp dữ liệu kiểm chứng:**
  - `reports/task34_reliability/phase3_yolob/phase3_ground_truth.json`
  - `reports/task34_reliability/phase3_yolob/phase3_yolob_eval_results.json`
  - `reports/task34_reliability/phase3_yolob/frames/*_grid.jpg`
