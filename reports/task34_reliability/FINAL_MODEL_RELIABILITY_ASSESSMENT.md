# FINAL_MODEL_RELIABILITY_ASSESSMENT — TASK 34

**Hệ thống:** Hybrid YOLO11n + CBAM (Layer 17) gồm 4 mô hình `YOLO-A` (Vehicle), `YOLO-B` (Traffic Light), `YOLO-C` (License Plate), `YOLO-D` (Stop-line Segmentation)  
**Checkpoints xác minh nguyên vẹn (0 thay đổi):**
- `models/yoloA/best.pt` (`5.23 MB`, `576CABAF4DCC3DB5`)
- `models/yoloB/best.pt` (`5.23 MB`, `E1A3490112B73544`)
- `models/yoloC/best.pt` (`5.23 MB`, `41652FC8A0C83E67`)
- `models/yoloD/best.pt` (`5.74 MB`, `68575DF006A5D0A6`)

---

## 1. Trả lời trực diện 10 câu hỏi bắt buộc của Task 34

| # | Câu hỏi kiểm toán | Kết luận có bằng chứng |
|---|---|---|
| 1 | **OCR có thực sự chạy từ ảnh gốc không?** | **CÓ (100% xác minh).** Trên bản sao đổi tên trung tính `neutral_original_clip.mp4`: `YOLO-C` gọi `predict()` thực tế `18` lần (`24` boxes), trích crop `87×40` từ frame gốc (`SHA-256: ac7ed8a2...`), `Tesseract` gọi thực tế `174` lần, sinh `raw_ocr = "12H-019 21"` → chuẩn hóa `"12H-019.21"` (`conf = 0.825`, `format_valid`) và ghi vào SQLite mới `run_original.db`. |
| 2 | **Có dấu hiệu hardcode hoặc sử dụng dữ liệu cũ không?** | **KHÔNG.** Kiểm chứng chống giả mạo trên `neutral_occluded_clip.mp4` (che vùng biển số, cùng geometry, Job ID & DB mới): `ViolationEngine` vẫn kích hoạt (`1` vi phạm), `YOLO-C` vẫn chạy `18` lần, kết quả trả **`UNKNOWN`** (`conf = 0.0`), `0` rò rỉ `"12H-019.21"`, `0` tái sử dụng cache/evidence/DB cũ. |
| 3 | **Mũi tên rẽ phải do raw model phát hiện hay hậu xử lý?** | **`POST_PROCESSING_DERIVED` (Hậu xử lý hình thái học).** Checkpoint `models/yoloB/best.pt` chỉ có 3 lớp `{0: green, 1: red, 2: yellow}`, không có class `right_arrow`. Nhãn `Rẽ phải →` sinh từ `source/signal_aspects.py:classify_green_arrow_direction()`. |
| 4 | **Mũi tên có được xác định đúng không?** | **CÓ, ĐÚNG VỚI ẢNH NGUỒN.** Crop phóng đại `f160_signal_head_3x.png` và mặt nạ lõi sáng `f160_arrow_core_mask_3x.png` xác nhận mũi tên xanh chỉ phải có thật (`solidity = 0.6704`, `right/left span = 1.333`). Khi không đạt ngưỡng (`f140`), hệ thống không vẽ mũi tên; và mũi tên xanh **không bao giờ ghi đè đèn đỏ hình tròn**. |
| 5 | **YOLO-B có bỏ sót đèn ngang không?** | **CÓ — BỎ SÓT ĐÁNG KỂ.** Trên 15 đầu đèn ngang GT (`388, 398, 410, 420, Download`): Raw `YOLO-B` bỏ sót hoàn toàn `10/15` (`66.7%`) và `5/15` còn lại chỉ đóng khung 1 bóng đơn (`IoU < 0.30`). |
| 6 | **YOLO-B có bỏ sót đèn dọc không?** | **RẤT ÍT.** Trên 15 đầu đèn dọc GT (`388, 398, 420, 428, Clip-12H`): Raw `YOLO-B` phát hiện **`14/15` (`93.3%` center)** / **`13/15` (`86.7%` `IoU >= 0.30`)**; 1 frame dropout ở full-frame (`Clip-12H f185`) được bù hoàn toàn bằng Confirmed ROI Crop. |
| 7 | **Recall từng loại đèn là bao nhiêu?** | **Đèn dọc:** `93.33%` (`center`) / `86.67%` (`IoU >= 0.30`). **Đèn ngang:** `33.33%` (`center`) / `0.00%` (`IoU >= 0.30`). **Tổng hợp 30 đầu đèn GT:** `63.33%` (`center`) / `43.33%` (`IoU >= 0.30`). |
| 8 | **Các False Positive còn tồn tại là gì?** | Ở tầng **Raw `YOLO-B`**: còn `7` FP (áo phản quang vàng, mũ/áo đỏ, áo xanh người đi xe máy, biển cấm đỗ, đèn cổng trang trí) và `2` duplicate boxes. Ở tầng **Sau hậu xử lý (Layer 2)**: **`0` FP và `0` duplicate boxes** (`100%` được khử). |
| 9 | **Mô hình có đủ ổn định để đóng băng không?** | **ĐỦ ỔN ĐỊNH ĐỂ ĐÓNG BĂNG CHO PHẠM VI BẢO VỆ ĐỒ ÁN (với giới hạn được công bố minh bạch)**, nhưng **CHƯA ĐẠT chuẩn nhận diện đầy đủ đèn ngang ở mức raw model** (không được tuyên bố `YOLO-B` phủ tốt đèn ngang). |
| 10 | **Có cần sửa gì trước khi nghiệm thu chính thức?** | (a) Trong phạm vi đồ án hiện tại: **Không cần sửa thêm code pipeline** (bảo toàn `374/374` regression PASS, `5/7` video xác nhận vi phạm, `0` FP trên `420` & `Download.mp4`, demo `Clip-12H-019.21-Vuot.mp4` đạt E2E hoàn chỉnh). Chỉ cần người dùng thực hiện 1 bước đăng nhập lại Admin trên Chrome để kiểm tra lưu DB `data/traffic_evidence.db`. (b) Hướng phát triển sau bảo vệ: bổ sung dữ liệu huấn luyện đèn ngang 3 bóng và lớp mũi tên rẽ cho `YOLO-B`. |

---

## 2. Đối chiếu bảo toàn kết quả (Phase 4)

- **Unit & Integration Regression:** **`374/374 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED`** (không chỉnh sửa mã nguồn vận hành trong Task 34).
- **7 Video chính thức (`reports/task33f_closure/official_regression_e2e/all_official_e2e_summary.json`):**
  - `5/7` video xác nhận đúng vi phạm vượt đèn đỏ (`388`, `398`, `410`, `428`, `Clip-12H-019.21-Vuot.mp4`).
  - `2/7` video fail-closed an toàn (`420`, `Download.mp4`) với **`0` False Positive**.
  - `1/7` video demo chính thức (`Clip-12H-019.21-Vuot.mp4`) đạt OCR exact match **`12H-019.21`** (`conf = 0.825`, `4/4` bằng chứng giải mã được).

---

## 3. Quyết định đóng băng trung thực (Theo Mục VI)

> **VERDICT: `CONDITIONALLY READY TO FREEZE FOR GRADUATION DEFENSE — NOT FULL HORIZONTAL-SIGNAL COMPLETENESS`**
>
> - **ĐẠT & ĐÃ XÁC MINH:** Tính xác thực 100% của OCR (vượt kiểm thử che biển số), nguồn gốc minh bạch của mũi tên rẽ phải (`POST_PROCESSING_DERIVED` có căn cứ hình thái thực), hiệu quả khử 100% FP/duplicate của hậu xử lý, độ ổn định cao của `YOLO-B` trên đèn dọc (`93.3%` center recall), và hoàn chỉnh chuỗi E2E 4 mô hình trên video demo `Clip-12H-019.21-Vuot.mp4` cùng bảo toàn `374/374` regression.
> - **GIỚI HẠN MÔ HÌNH CÔNG BỐ TRUNG THỰC:** Raw `YOLO-B` (`models/yoloB/best.pt`) bỏ sót đáng kể **đầu đèn ngang** (`33.3%` center recall, `0.0%` tại `IoU >= 0.30`). Vì vậy không tuyên bố mô hình nhận diện đầy đủ mọi đầu đèn ngang; cần ghi rõ giới hạn này trong phần Đánh giá hạn chế & Hướng phát triển của báo cáo đồ án.
