# YOLOB_HORIZONTAL_TRAIN_FREE_OPTIMIZATION — TASK 34B

**Mục tiêu:** Cải thiện khả năng phát hiện đầu đèn giao thông ngang của `YOLO-B` bằng các kỹ thuật inference và tiền xử lý ảnh — **giữ nguyên checkpoint `models/yoloB/best.pt` (`SHA-256: E1A3490112B73544`)**, **không huấn luyện lại**, **không thay đổi kiến trúc CBAM**, **không hạ ngưỡng confidence toàn cục**, và **không làm suy giảm đèn dọc / YOLO-A/C/D / OCR**.

---

## 1. Phase 1 — Phân tích nguyên nhân bỏ sót đèn ngang (Ground Truth & Raw Diagnostics)

- **Kiểm tra cấp độ đối tượng huấn luyện của `YOLO-B`:**
  - Trên **đèn dọc 3 bóng** (`388_V1`, `398_V1`, `420_V1`, `428_V1`, `12H_V1`), `YOLO-B` đóng khung **cả cụm đầu đèn dọc 3 bóng** (`h ≈ 2.2–3.0 × w`, `Recall IoU >= 0.30 = 86.7%`, `center = 93.3%`).
  - Trên **đèn ngang 3 bóng** (`388_H1`, `398_H1`, `410_H1`, `420_H1`, `DL_H1`), khảo sát chẩn đoán ở `conf=0.05` (`task34b_experiments_summary.json`) cho thấy:
    - Với `388_H1`, `398_H1`, `410_H1`, `420_H1`: Raw `YOLO-B` chỉ sinh box rất yếu (`conf = 0.212–0.246`, ngay dưới ngưỡng `0.25`) và **chỉ đóng khung 1 bóng đỏ đơn lẻ** (`~28×38 px` thay vì cả cụm ngang `~90×33 px` → `IoU ≈ 0.20–0.29 < 0.30`).
    - Với `Download.mp4` (`DL_H1`): Raw `YOLO-B` gần như mù hoàn toàn ở `640` (`f20 green: conf = 0.080`; `f180 red: conf = 0.095`; `f360 red: conf = 0.063`).
- **Nguyên nhân hình học cốt lõi:** Tập huấn luyện của `YOLO-B` chủ yếu chứa đầu đèn **dọc** bố cục `[ĐỎ trên / VÀNG giữa / XANH dưới]`. Đèn ngang chuẩn Việt Nam có bố cục `[ĐỎ trái | VÀNG giữa | XANH phải]`. Khi **xoay 90° theo chiều kim đồng hồ (`cv2.ROTATE_90_CLOCKWISE`)**, bóng ĐỎ bên trái chuyển lên **TRÊN**, VÀNG ở **GIỮA**, XANH xuống **DƯỚI** — khớp 100% hình học mà `YOLO-B` đã học! Ngược lại xoay `270°` (`90° CCW`) đặt bóng XANH lên trên nên kém ổn định hơn (`80.0%` vs `100.0%`).

---

## 2. Phase 2 & Phase 4 — Ma trận so sánh trên cùng tập Ground Truth (21 frames, 30 đầu đèn: 15 Ngang + 15 Dọc)

*(Toàn bộ thử nghiệm chạy trên cùng `phase3_ground_truth.json`, cùng checkpoint `models/yoloB/best.pt`, `conf = 0.25` trừ biến thể gated.)*

| Phương pháp | Recall ngang (`IoU≥0.30`) | Recall ngang (`IoU≥0.50`) | Recall ngang (`center`) | Recall dọc (`IoU≥0.30` / `ctr`) | Precision (Post `IoU≥0.30`) | F1 (Post `IoU≥0.30`) | Class Acc (Post) | FP (Raw / Post) | Latency (ms/frame) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A. Original `640` (Baseline)** | 6.7% | 0.0% | 33.3% | 86.7% / 93.3% | 100.0% | 0.636 | 100.0% | 7 / **0** | 57.5 ms |
| **B1. Full-frame `960`** | 66.7% | 20.0% | 66.7% | 80.0% / 80.0% | 88.0% | 0.800 | 100.0% | 4 / 3 | 111.9 ms |
| **B2. Full-frame `1280`** | 53.3% | 53.3% | 53.3% | 100.0% / 100.0% | 76.7% | 0.767 | 100.0% | 9 / 7 | 258.9 ms |
| **B3. Blind Upper-Tile 2× (`640`)** | 80.0% | 53.3% | 86.7% | 93.3% / 100.0% | 78.8% | 0.825 | 100.0% | 17 / 7 | 256.1 ms |
| **B4. ROI Crop + 2× (`640`, upright)** | 100.0% | 100.0% | 100.0% | 100.0% / 100.0% | 100.0% | 1.000 | **86.7%** *(sai 4/30)* | 0 / **0** | 86.9 ms |
| **B5. ROI Crop + 3× (`640`, upright)** | 100.0% | 100.0% | 100.0% | 100.0% / 100.0% | 100.0% | 1.000 | **86.7%** *(sai 4/30)* | 0 / **0** | 97.8 ms |
| **C1. Blind Rotation 90° CW (`640`)** | **100.0%** | **100.0%** | **100.0%** | 0.0% / 6.7% | 34.9% | 0.411 | 100.0% | 37 / 28 | 51.8 ms |
| **C2. Blind Rotation 270° CCW (`640`)** | 80.0% | 80.0% | 80.0% | 0.0% / 6.7% | 40.0% | 0.400 | 100.0% | 24 / 18 | 48.5 ms |
| **C3. ROI + 2× + Rotation 90° CW (`640`)** ★ | **100.0%** | **100.0%** | **100.0%** | **100.0% / 100.0%** | **100.0%** | **1.000** | **100.0%** | **0 / 0** | **98.6 ms** |
| **C4. ROI + 2× + Rotation 270° CCW (`640`)** | 100.0% | 100.0% | 100.0% | 100.0% / 100.0% | 100.0% | 1.000 | 100.0% | 0 / 0 | 80.2 ms |
| **D1. Blind TTA (Orig 640 + Rot90 CW)** | 100.0% | 100.0% | 100.0% | 86.7% / 93.3% | 50.0% | 0.651 | 100.0% | 35 / 28 | 125.3 ms |
| **D2. Blind TTA (Orig 640 + Rot90 `960`)** | 100.0% | 100.0% | 100.0% | 86.7% / 100.0% | 43.1% | 0.590 | 100.0% | 44 / 37 | 145.4 ms |
| **D3. Gated Blind TTA (`Rot90 conf≥0.55`)** | 46.7% | 40.0% | 66.7% | 86.7% / 93.3% | 83.3% | 0.741 | 100.0% | 11 / 4 | 105.0 ms |
| **E. Tiền xử lý (`CLAHE-L` / `Denoise` tốt nhất)** | 100.0% | 100.0% | 100.0% | 86.7% / 93.3% | 51.8% | 0.667 | 100.0% | 33 / 26 | 107–119 ms |
| **F. Temporal 5-frame + Blind TTA** | 100.0% | 100.0% | 100.0% | 86.7% / 93.3% | 50.0% | 0.651 | 100.0% | 35 / 28 | 523.3 ms |

### Tác động của từng phép tiền xử lý (Thử nghiệm E — giữ nguyên màu BGR)
- `CLAHE (LAB L-channel)` và `Light Denoise (bilateral)`: giảm nhẹ `2` FP (`28 -> 26`), giữ nguyên `100%` Recall ngang.
- `Gamma 0.8` làm tăng FP (`28 -> 32`); `Gamma 1.25` làm tụt `H_iou30` xuống `93.3%`; `Contrast` và `Sharpen` không mang lại lợi ích rõ rệt.
- **Kết luận E:** Không cần thêm tiền xử lý toàn cục vì hình học xoay `90° CW` mới là yếu tố quyết định.

### Bằng chứng hình ảnh trực quan (Raw Baseline vs Rot90 CW TTA)
- `reports/task34b_horizontal/visuals/388_f010_raw_vs_tta.jpg`: Baseline bỏ sót hoàn toàn đèn ngang `388_H1`; `ROT90` phát hiện chính xác **`red 0.58`** bao trọn cả thanh 3 bóng.
- `reports/task34b_horizontal/visuals/Download_f020_raw_vs_tta.jpg`: Baseline bỏ sót hoàn toàn đèn ngang xanh `DL_H1`; `ROT90` phát hiện chính xác **`green 0.71`** bao trọn cả thanh 3 bóng.
- `reports/task34b_horizontal/visuals/Download_f180_raw_vs_tta.jpg`: Baseline trả rỗng `[]`; `ROT90` phát hiện chính xác **`red 0.68`** bao trọn cả thanh 3 bóng.
- Đồng thời ảnh `388_f010_raw_vs_tta.jpg` cũng cho thấy rõ nguyên nhân FP của blind full-band rotation: chữ watermark màu đỏ `"CẢNH"` xoay 90° thành dải đỏ dọc bị `YOLO-B` nhận nhầm (`conf = 0.44`).

---

## 3. Phase 3 — Đánh giá nhu cầu OpenCV hỗ trợ

- Vì **C3 (`ROI + 2× + Rotation 90° CW`) đã đạt `100.0%` Recall ngang (`IoU >= 0.50`), `100.0%` Recall dọc, `100.0%` Precision, `100.0%` Classification Accuracy và `0` FP hoàn toàn bằng đầu ra thực của `YOLO-B`**, **không cần** thêm OpenCV candidate detector (tránh rủi ro nhận nhầm biển báo tròn hoặc đèn trang trí).

---

## 4. Quyết định tích hợp Production (Theo 7 tiêu chuẩn Mục VII)

### 4.1. ĐƯỢC TÍCH HỢP: `C3 — Confirmed Horizontal ROI + 2× Upscale + Rotation 90° CW`
- **Vị trí tích hợp:** `app.py:detect_signals_on_confirmed_roi()` (khi `roi_w > roi_h * 1.25`).
- **Cải tiến cụ thể:** Bỏ giới hạn cũ `best_upright_conf < 0.45` vốn bỏ qua nhánh xoay `90° CW` khi nhánh upright tự tin nhưng **phân loại sai màu** (`B4: 86.7%` vs `C3: 100.0%`). Nay mọi Confirmed Horizontal ROI đều đối chiếu với nhánh `90° CW` và ưu tiên đầu ra xoay khi `best_rot_conf >= 0.35` (hoặc `> best_upright_conf`).
- **Đạt 7/7 tiêu chuẩn production:**
  1. Recall đèn ngang (`IoU >= 0.50`): `0.0% → 100.0%` (`15/15`).
  2. Precision: `100.0%` (`0` FP).
  3. Đèn dọc (`Clip-12H`, `398`, `428`, ...): **không chạm tới** (`roi_w <= roi_h * 1.25`), `0%` suy giảm.
  4. Không tăng FP từ biển báo (`FP = 0`).
  5. Không tạo box giả (100% từ raw output `YOLO-B` ánh xạ ngược tọa độ chính xác).
  6. Latency: `~98.6 ms` trên ROI ngang (không tăng latency trên ROI dọc).
  7. Regression: kiểm chứng đầy đủ bộ `375` unit tests (`test_horizontal_confirmed_roi_prefers_rot90_cw_even_when_upright_fires_weak_or_misclassified` + toàn bộ `374` test hiện có).

### 4.2. KHÔNG TÍCH HỢP: `D1 / D3 — Blind Full-Band Rotation 90° CW` ở chế độ chưa xác nhận ROI
- **Lý do minh bạch:** Khi chưa có `signal_roi`, xoay toàn bộ dải trên khung hình làm chữ watermark/biển hiệu ngang quay dọc thành `28` FP (giảm Precision xuống `50.0%`); ngay cả khi nâng ngưỡng `conf >= 0.55` vẫn còn `4` FP và Recall ngang giảm còn `46.7%`. Do đó **không ép tích hợp** vào chế độ unconfirmed full-frame, giữ nguyên Precision `100%` (`0` FP) cho luồng xem trước.
- **Lưu ý dữ liệu nguồn:** Kết quả đầy đủ các thử nghiệm lưu tại `reports/task34b_horizontal/task34b_experiments_summary.json` và `reports/task34b_horizontal/task34b_gated_tta.json`.
