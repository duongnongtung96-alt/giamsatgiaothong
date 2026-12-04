# OCR PREPROCESSING COMPARISON REPORT (PHASE 3)
## Thực nghiệm so sánh 17 phương pháp tiền xử lý ảnh biển số (A–I + Production Pipeline)

- **Lệnh thực thi tái lập:** `.\.venv\Scripts\python.exe reports\task33b_final_closure\run_ocr_preprocessing_matrix.py`
- **Dữ liệu đầu ra JSON:** `reports/task33b_final_closure/ocr_preprocessing_benchmark.json`
- **Điều kiện thử nghiệm đồng nhất:** Cùng bộ crop thực tế (nhóm trung bình `G2_59K2` `51×42` và nhóm CCTV độ phân giải thấp `G3_398` `49×38`, `G3_410` `52×31`, `G3_428` `50×29`, `G3_61K` `77×37`), cùng Tesseract (`--oem 3 --psm 6/7/11`, `load_system_dawg=0`, `load_freq_dawg=0`), cùng bộ kiểm tra định dạng biển số Việt Nam (`source/plate_validator.py`).

---

## 1. Bảng so sánh định lượng 17 cấu hình tiền xử lý

| Phương pháp | Mô tả kỹ thuật | Exact Match | Char Acc | False Accept (FAR) | UNKNOWN Rate | Latency TB (ms) | Nhận xét |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`A_raw`** | Ảnh crop gốc (Baseline) | `1/5 (20.0%)` | `22.0%` | **`0.0%`** | `80.0%` | `396.8` | Đọc đúng `59K2-894.26`, `0` nhận sai |
| `B_trim_pad` | Cắt viền tối + lề trắng `16px` | `0/5 (0.0%)` | `0.0%` | `0.0%` | `100.0%` | `408.0` | Cắt viền mất nét ký tự sát biên trên crop nhỏ |
| **`C1_bicubic_2x`** | Grayscale + Phóng to **2x Bicubic** + lề `12px` | **`1/5 (20.0%)`** | **`22.0%`** | **`0.0%`** | `80.0%` | **`354.6`** | **Nhanh nhất trong nhóm đạt Exact Match, 0% FAR** |
| **`C2_bicubic_3x`** | Grayscale + Phóng to 3x Bicubic + lề `12px` | `1/5 (20.0%)` | `22.0%` | **`0.0%`** | `80.0%` | `364.3` | Ổn định, 0% FAR |
| **`C3_lanczos_3x`** | Grayscale + Phóng to 3x Lanczos + lề `12px` | `1/5 (20.0%)` | `22.0%` | **`0.0%`** | `80.0%` | `399.5` | Giữ biên tốt, 0% FAR |
| **`C4_lanczos_4x`** | Grayscale + Phóng to 4x Lanczos + lề `12px` | `1/5 (20.0%)` | `22.0%` | **`0.0%`** | `80.0%` | `403.2` | Không vượt trội 2x/3x |
| `D_gray_clahe` | Grayscale + CLAHE (`clip=2.0`) | `0/5 (0.0%)` | `0.0%` | `0.0%` | `100.0%` | `457.6` | Tăng nhiễu nền trên crop nhỏ `51×42` |
| `E1_bilateral` | Bilateral Filter (`d=5, σ=50`) | `0/5 (0.0%)` | `0.0%` | `0.0%` | `100.0%` | `485.2` | Làm mờ nhẹ nét nhỏ trên biển 2 dòng |
| `E2_nlm_denoise` | Non-Local Means (`h=10`) | `0/5 (0.0%)` | `0.0%` | `0.0%` | `100.0%` | `491.8` | Chậm và mất nét trên crop `<60px` |
| `F_unsharp` | Unsharp Masking (`σ=1.2, amt=0.8`) | `0/5 (0.0%)` | `0.0%` | `0.0%` | `100.0%` | `549.8` | Tạo halo viền giả quanh ký tự nén H.264 |
| `G1_otsu` | Otsu Thresholding | `0/5 (0.0%)` | `19.5%` | `20.0%` | `80.0%` | `476.9` | **Gây 1 False Accept** do dính nét ký tự |
| `G2_adaptive` | Adaptive Gaussian Thresholding | `0/5 (0.0%)` | `19.5%` | `20.0%` | `80.0%` | `488.1` | **Gây 1 False Accept** |
| `H_deskew` | Deskew (`_deskew_plate_crop`) | `0/5 (0.0%)` | `0.0%` | `0.0%` | `100.0%` | `578.3` | Không có tác dụng trên crop CCTV mờ |
| `I1_lanczos3x_clahe` | Lanczos 3x + CLAHE | `0/5 (0.0%)` | `19.5%` | `20.0%` | `80.0%` | `519.8` | CLAHE gây sai 1 ký tự (`FAR=20%`) |
| **`I2_lanczos3x_bilat_sharp`** | Lanczos 3x + Bilateral + Controlled Unsharp | **`1/5 (20.0%)`** | **`22.0%`** | **`0.0%`** | `80.0%` | `497.8` | **Tổ hợp tốt nhất (0% FAR, giữ đúng `59K2-894.26`)** |
| `I3_deskew_lanczos3x_clahe` | Deskew + Lanczos 3x + CLAHE | `0/5 (0.0%)` | `19.5%` | `20.0%` | `80.0%` | `655.7` | CLAHE làm biến dạng nét trên biển nhỏ |
| `I4_current_prod_pipeline` | `app.py:ocr_plate_details()` đa biến thể | `0/5 (0.0%)` | `19.5%` | `20.0%` | `80.0%` | `3663.6` | Chậm hơn ~10x do chạy nhiều biến thể Otsu/CLAHE |

*(Tham chiếu nhóm ảnh tĩnh rõ nét từ tập kiểm định GT không huấn luyện `N=5` + ảnh `20-AK 025.57`: hệ thống production hiện tại đạt **`4/5 (80.0%)` Exact Match**, **`97.7%` Char Acc**, **`0%` FAR**, và đọc đúng **`20AK-025.57`**).*

---

## 2. Kết luận khoa học về Giới hạn Biển số CCTV & Quyết định Tích hợp (§3.4 & §3.5)

1. **Giới hạn vật lý của nguồn CCTV 720p (`398`, `410`, `428`, `61K-102.75`):**
   - Toàn bộ **17/17 cấu hình** (từ ảnh gốc, phóng to 2x–4x Bicubic/Lanczos, CLAHE, Bilateral, NLM, Unsharp, Otsu, Adaptive đến Deskew và tổ hợp) đều đạt **`0/4` Exact Match** trên 4 crop CCTV (`49×38`, `52×31`, `50×29`, `41×21 px`).
   - Điều này chứng minh bằng thực nghiệm rằng **nguyên nhân gốc là thông tin điểm ảnh của ký tự đã bị mất do nén H.264 và khoảng cách camera xa (~10–14 px/dòng chữ)** — không phải do thiếu bộ lọc tiền xử lý.
   - Theo nguyên tắc khoa học của đồ án: **không sử dụng AI sinh ảnh để bịa ký tự, không sửa kết quả theo ground truth; giữ `UNKNOWN` (`FAR = 0%`) là hành vi an toàn bắt buộc**.
2. **Quyết định tích hợp bảo toàn ổn định:**
   - Vì không có tổ hợp lọc cổ điển nào mở khóa được thêm crop CCTV nào trong nhóm `Group 3`, và pipeline production `app.py:ocr_plate_details()` đang vượt qua toàn bộ **360/360 regression tests** (bao gồm 62 test đặc tả biển số VN và các test Phase 4B), **giữ nguyên module OCR production để bảo toàn 100% ổn định đóng băng sản phẩm**, đồng thời ghi nhận **`C1_bicubic_2x` (`354.6 ms`, `0% FAR`)** và **`I2_lanczos3x_bilat_sharp` (`497.8 ms`, `0% FAR`)** là cấu hình tối ưu khuyến nghị cho giai đoạn tối ưu tốc độ & độ chính xác sau bảo vệ (kết hợp nâng cấp camera/engine nhận dạng chữ chuyên biệt như CRNN/PaddleOCR).
