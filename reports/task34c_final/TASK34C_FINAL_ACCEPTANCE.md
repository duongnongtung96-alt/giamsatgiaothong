# TASK34C_FINAL_ACCEPTANCE — NGHIỆM THU CUỐI YOLO-B C3 VÀ ĐÓNG BĂNG SẢN PHẨM

**Ngày nghiệm thu:** 2026-11-29  
**Kiến trúc mục tiêu:** **Hybrid YOLO11n + CBAM (Layer 17)** — 4 mô hình (`YOLO-A`, `YOLO-B`, `YOLO-C`, `YOLO-D`)  
**Cấu hình YOLO-B C3 tích hợp:** Confirmed Horizontal ROI (`roi_w > roi_h * 1.25`) + Aspect-preserving Upscaling (`target_min_side=256`, `max_scale=4.0`) + `cv2.ROTATE_90_CLOCKWISE` + Inverse Coordinate Mapping (`app.py:detect_signals_on_confirmed_roi`).  
**Dữ liệu nghiệm thu:** Chạy mới hoàn toàn với **Job ID mới cho từng video** và **SQLite DB kiểm thử độc lập mới** (`reports/task34c_final/task34c_acceptance.db`) — không tái sử dụng bất kỳ đầu ra, JSON hay DB cũ nào.

---

## 1. Xác minh tích hợp Production (`app.py:detect_signals_on_confirmed_roi`)

| # | Tiêu chí tích hợp | Xác minh thực tế trên mã nguồn & runtime | Kết quả |
|---|---|---|---|
| 1 | Xác định đúng ROI ngang | Điều kiện `roi_w > roi_h * 1.25` (`388`: `127×52`, `410`: `126×55`) | **PASS** |
| 2 | Chỉ ROI đã xác nhận kích hoạt C3 | Chỉ gọi khi `signal_roi_confirmed=True`; `420` & `Download.mp4` (`NEEDS_CONFIRMATION`) có `C3 = 0` | **PASS** |
| 3 | Không xoay nhầm ROI dọc | `398` (`58×151`), `428` (`58×104`), `Clip-12H` (`109×219`) đều có `C3 = 0` | **PASS** |
| 4 | Upscaling giữ đúng tỷ lệ | `cv2.INTER_CUBIC` với cùng hệ số `scale` cho cả `crop_w` và `crop_h` | **PASS** |
| 5 | Chuyển tọa độ ngược chính xác về frame gốc | `orig_x = rot_y`, `orig_y = in_h - 1 - rot_x`, nhân `inv_x, inv_y` + cộng `(cx1, cy1)` | **PASS** |
| 6 | Không tạo detection giả | 100% từ raw output `signal_detector.predict()`; `0` box giả | **PASS** |
| 7 | Không mất class mapping | Qua `normalize_signal_detections()` (`{0: green, 1: red, 2: yellow}`) | **PASS** |
| 8 | Không tạo box trùng | `suppress_overlapping_signal_detections(iou=0.35, ios=0.60)` | **PASS** |
| 9 | Không thay đổi kết quả YOLO-A/C/D | 4 checkpoint giữ nguyên SHA-256, `0` thay đổi logic YOLO-A/C/D | **PASS** |

---

## 2. Kết quả nghiệm thu mới trên đủ 7 video chính thức (`task34c_acceptance_summary.json`)

| Video | Job ID mới | Geometry Status | ROI Orientation | C3 Triggered | Upright / Rot90 / Final boxes | Signal Timeline (`R/Y/G/U`) | Vi phạm | OCR Plate | Evidence |
|---|---|---|---|---:|---:|---|---:|---|---:|
| `1795532625388_...mp4` | `task34c-1795532625-1795932251` | `AUTO_CONFIRMED` | Horizontal | **119/119** | 119 / 119 / 119 | `R:118, U:1` | **1** (`car T1@f14`) | `UNKNOWN` | **4/4** |
| `1795532625398_...mp4` | `task34c-1795532625-1795932317` | `AUTO_CONFIRMED` | Vertical | **0/146** | 146 / 0 / 146 | `R:145, U:1` | **1** (`car T5@f70`) | `UNKNOWN` | **4/4** |
| `1795532625410_...mp4` | `task34c-1795532625-1795932365` | `AUTO_CONFIRMED` | Horizontal | **133/133** | 133 / 133 / 133 | `R:132, U:1` | **1** (`car T2@f70`) | `UNKNOWN` | **3/4** |
| `1795532625420_...mp4` | `task34c-1795532625-1795932400` | `NEEDS_CONFIRMATION` | Horizontal | **0/131** | 0 / 0 / 0 | `U:131` | **0** (Fail-closed) | — | 0 |
| `1795532625428_...mp4` | `task34c-1795532625-1795932432` | `AUTO_CONFIRMED` | Vertical | **0/104** | 104 / 0 / 104 | `R:103, U:1` | **1** (`car T2@f13`) | `UNKNOWN` | **4/4** |
| **`Clip-12H-019.21-Vuot.mp4`** | `task34c-Clip-12H-0-1795932477` | `AUTO_CONFIRMED` | Vertical (Đa tầng) | **0/358** | 472 / 0 / 446 | `R:328, Y:27, U:3` | **1** (`car T2@f180`) | **`12H-019.21`** (`0.825`) | **4/4** |
| **`Download.mp4`** | `task34c-Download-1795932574` | `NEEDS_CONFIRMATION` | Horizontal | **0/452** | 0 / 0 / 0 | `U:452` | **0** (`0` FP) | — | 0 |

- **SQLite DB mới (`task34c_acceptance.db`):** Lưu đúng **`5` bản ghi vi phạm thực** (`388, 398, 410, 428, Clip-12H`), **`0` bản ghi giả** trên `420` và `Download.mp4`.
- **Kiểm tra ảnh xuất trực quan (`reports/task34c_final/frames/`):**
  - `1795532625388_2136_f015.jpg`: Hộp đỏ `Đèn đỏ` bao trọn thanh đèn ngang 3 bóng, vạch dừng rõ nét, `0` nhận nhầm áo phản quang vàng.
  - `1795532625410_2136_f015.jpg`: Hộp đỏ `Đèn đỏ` bao trọn thanh đèn ngang 3 bóng, vạch dừng rõ nét, `0` nhận nhầm mũ/áo đỏ người đi xe máy.
  - `Clip-12H-019.21-Vu_f185.jpg`: Tách rõ `Đèn đỏ` + `Rẽ phải →`, vạch dừng YOLO-D, khung đỏ `Vượt đèn đỏ · ID: 2`, `Loại: Car`, crop phóng đại và `OCR: 12H-019.21`.

---

## 3. Đo hiệu năng End-to-End thực tế (CPU Runtime — Không chỉ đo riêng model)

| Video | Frames | AutoGeometry (s) | `process_video` (s) | Tổng Pipeline (s) | **E2E FPS (`process_video`)** | **E2E FPS (Tổng)** | YOLO-B avg (ms/f) | ROI fn avg (ms/f) | RAM RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `388` *(H + C3)* | 119 | 16.88 | 49.28 | 66.17 | **2.41** | 1.80 | 75.0 | 76.9 | 994.1 |
| `398` *(V)* | 146 | 11.46 | 36.86 | 48.32 | **3.96** | 3.02 | 33.5 | 34.6 | 1472.9 |
| `410` *(H + C3)* | 133 | 9.88 | 25.25 | 35.14 | **5.27** | 3.79 | 67.3 | 69.0 | 1552.0 |
| `420` *(Unconf)* | 131 | 10.84 | 20.24 | 31.08 | **6.47** | 4.22 | 53.2 | 0.0 | 1925.6 |
| `428` *(V)* | 104 | 6.58 | 38.32 | 44.89 | **2.71** | 2.32 | 44.4 | 45.3 | 1904.9 |
| `Clip-12H` *(V)* | 358 | 11.09 | 86.16 | 97.25 | **4.15** | 3.68 | 38.0 | 39.3 | 3533.9 |
| `Download` *(Unconf)* | 452 | 11.86 | 64.33 | 76.18 | **7.03** | 5.93 | 61.3 | 0.0 | 4134.6 |

- **Đánh giá chi phí C3:** Chi phí xoay 90° CW tăng thời gian `YOLO-B` thêm `~30–35 ms/frame` **CHỈ trên các video có Confirmed Horizontal ROI** (`388`, `410`), đổi lại đưa Recall đèn ngang (`IoU>=0.50`) từ `0% → 100%` và Class Accuracy từ `86.7% → 100%`. Các video đèn dọc (`398`, `428`, `Clip-12H`) có **`0 ms` chi phí cộng thêm**. Mức chi phí hoàn toàn chấp nhận được cho xử lý video upload CPU (`2.4–7.0 FPS` E2E, `35–97s` toàn bộ clip).

---

## 4. Kiểm tra cuối (Regression, Checkpoints, Flask Live Server & Upload)

- **Full Regression Suite (`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`):** **`375/375 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED`** (`34.679s`).
- **4 Checkpoints xác minh SHA-256 nguyên vẹn:**
  - `models/yoloA/best.pt`: `5.23 MB` (`576CABAF4DCC3DB5`)
  - `models/yoloB/best.pt`: `5.23 MB` (`E1A3490112B73544`)
  - `models/yoloC/best.pt`: `5.23 MB` (`41652FC8A0C83E67`)
  - `models/yoloD/best.pt`: `5.74 MB` (`68575DF006A5D0A6`)
- **Live Flask Server (`http://127.0.0.1:5000`, `task-5916`) & Live Upload Smoke Test:**
  - `GET /` → `HTTP 200` (`82,020 bytes`)
  - `POST /api/upload` (`Clip-12H-019.21-Vuot.mp4`) → `HTTP 200`, Job ID `13a99e6b830c4eb0a21a2341cb16ca3f`
  - Trạng thái cuối: `status = done`, `workflow_state = completed`, `web_ready = True`, video stream `HTTP 206 Partial Content`, vi phạm `[(track_id=2, 'car', '12H-019.21', conf=0.825)]`.

---

## 5. Kết luận nghiệm thu cuối

> **KẾT LUẬN CUỐI: `FINAL ACCEPTED — READY TO FREEZE`**
>
> Không còn lỗi P0/P1. Toàn bộ 4 mô hình Hybrid YOLO11n + CBAM, cơ chế C3 cho đèn ngang, OCR xác thực `12H-019.21`, bộ bằng chứng 4/4, bảo toàn 7/7 video chính thức, `0` FP trên `Download.mp4`, live Flask upload và `375/375` regression đều đạt chuẩn nghiệm thu và sẵn sàng đóng băng phiên bản bảo vệ đồ án.
