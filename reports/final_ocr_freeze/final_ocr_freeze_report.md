# FINAL OCR VALIDATION & SYSTEM FREEZE REPORT

**Ngày nghiệm thu:** 26/11/2026  
**Kết luận đóng băng:** **`READY WITH KNOWN LIMITATIONS`**

---

## 1. Những lỗi thực sự phát hiện được (phân loại A–G)

| Nhóm lỗi | Phát hiện thực tế từ dữ liệu 6 video dương tính + 1 video âm tính |
|---|---|
| **A. Detection lỗi** | `cctv_6s_h264.mp4`: biển số xe máy quá nhỏ/mờ (~18×14px) ở khoảng cách xa nên YOLO-C không phát hiện được trên các frame mẫu. |
| **B. Crop lỗi** | `398` (`66×30px`): box YOLO-C lấy thừa khoảng ~45% nền cản sau bên trái biển số (biển thực tế chỉ ~34×26px). |
| **C. Preprocessing lỗi** | Không phát hiện lỗi làm hỏng ký tự do preprocessing; cả 6 biến thể (`raw_gray`, `upscale_3x`, `clahe_3x`, `unsharp_3x`, `otsu_3x`, `adaptive_3x`) và `2line_split` đều cho cùng kết quả vì độ phân giải gốc quá thấp. |
| **D. Tesseract đọc sai / cấu hình** | Trong `app.py:2138`, Tesseract chưa tắt từ điển tiếng Anh (`load_system_dawg=0`, `load_freq_dawg=0`) nên có thể kéo chuỗi ký tự về từ tiếng Anh (`LATE`, `QUEL`). Đã sửa triệt để. |
| **E. Multi-frame voting lỗi** | Không có lỗi ghép sai hay hợp thức hóa chuỗi sai; mọi chuỗi rác đều bị loại sạch về `UNKNOWN`. |
| **F. Track/Evidence association lỗi** | **0 lỗi** — mọi `vehicle_crop` và `plate_crop` đều khớp đúng phương tiện và đúng `Track ID` của sự kiện vi phạm. |
| **G. Không đủ chất lượng hình ảnh** | **Nguyên nhân chủ đạo trên cả 6/6 video CCTV thực tế:** kích thước crop biển số chỉ `42–66px` rộng và `17–30px` cao (chiều cao nét ký tự chỉ `~10–12px` dưới nén H.264), thấp hơn ngưỡng vật lý của Tesseract 5 LSTM (~24–32px/ký tự); riêng `410` là xe `TẬP LÁI` không có biển chuẩn phía sau. |

---

## 2. Những lỗi đã sửa & File thay đổi

- **`app.py` (dòng 2138):** bổ sung `-c load_system_dawg=0 -c load_freq_dawg=0` vào lệnh `pytesseract.image_to_data()` để tắt từ điển ngôn ngữ tự nhiên cho mã biển số.
- **Không sửa** checkpoint YOLO-A/B/C, kiến trúc Attention, DB schema hay `source/plate_validator.py`.

---

## 3. Bảng kiểm chứng OCR theo từng biển số độc lập (`ocr_manifest.csv` & `ocr_contact_sheet.jpg`)

| Video | Frame / Time | Kích thước crop gốc | Đánh giá mắt độc lập (Ground Truth) | OCR Raw (Pipeline) | Final OCR | Phân loại lỗi |
|---|---|---|---|---|---|---|
| **`388`** | `f014 / 0.480s` | `56×17px` (1 dòng) | `UNREADABLE` (nét nhòe ~11px) | `TST` | `UNKNOWN` | **G** (độ phân giải thấp) |
| **`398`** | `f070 / 2.505s` | `66×30px` (2 dòng) | `UNREADABLE` (dư nền trái + nét ~10px) | `3328` | `UNKNOWN` | **B + G** |
| **`410`** | `f070 / 2.520s` | `NONE` | `NO_VALID_PLATE` (`TẬP LÁI`) | `UNKNOWN` | `UNKNOWN` | **G** (xe tập lái, từ chối đúng) |
| **`420`** | `f034 / 1.203s` | `56×20px` (1 dòng) | `UNREADABLE` (nét nhòe ~11px) | `LESX` | `UNKNOWN` | **G** (độ phân giải thấp) |
| **`428`** | `f013 / 0.453s` | `42×27px` (2 dòng) | `UNREADABLE` (nhòe khối ~10px) | `AL` | `UNKNOWN` | **G** (độ phân giải thấp) |
| **`cctv_6s`** | `f050 / 2.019s` | `NONE` | `UNREADABLE` (quá nhỏ/xa) | `UNKNOWN` | `UNKNOWN` | **A + G** |
| **`Download.mp4`** | N/A | N/A | `NO_VIOLATION` (âm tính) | N/A | N/A | Không có vi phạm (0 FP) |

---

## 4. Chỉ số định lượng OCR (tính trên 6 mẫu độc lập, KHÔNG đếm trùng frame)

- **Số mẫu dương tính kiểm tra:** `6` phương tiện độc lập (`4` có crop YOLO-C, `1` xe `TẬP LÁI`, `1` biển quá nhỏ không detect được).
- **Tỷ lệ biển số `UNREADABLE` / `UNKNOWN`:** **`6/6` (`100%`)** — mọi ảnh đều dưới ngưỡng độ phân giải đọc chắc chắn cho Tesseract (`17–30px` chiều cao tổng).
- **OCR Read Coverage (tỷ lệ trả biển số xác nhận):** **`0/6` (`0.0%`)** trên tập CCTV nén thấp này (trung thực trả `UNKNOWN`).
- **Tỷ lệ OCR sai nhưng vẫn được hệ thống chấp nhận (False-Acceptance Rate):** **`0/6` (`0.0%`)** — cả 108 lượt thử nghiệm ablation (`ocr_ablation.csv`) lẫn 4 sự kiện Auto Upload đều **không chấp nhận bất kỳ biển số sai nào**.
- **Plate-level Exact Match Accuracy (trên tập biển đọc được):** `N/A (0/0 mẫu đọc chắc chắn được trên tập 6 video CCTV hiện có)`.
- **Character-level Accuracy (trên tập biển đọc được):** `N/A (0/0 mẫu đọc chắc chắn được)`.

---

## 5. Kết quả từng video dương tính / âm tính (Public Auto Upload)

- **AUTO_CONFIRMED & bắt đúng 1 vi phạm thật (4/6):** `388`, `398`, `410`, `428`.
- **NEEDS_CONFIRMATION an toàn (2/6):** `420` (xe đè che vạch sơn mờ), `cctv_6s_h264.mp4` (bóng râm ngang đè mặt đường bê tông). Cả 2 đều bắt đúng `1` vi phạm khi có cấu hình cố định qua `Camera giao thông`.
- **Video đối chứng âm tính (`Download.mp4`):** **`0` false positive**.

---

## 6. Kết quả kiểm tra Chrome thực tế

- **Trạng thái:** **`NOT VERIFIED` (`BLOCKED: DevToolsActivePort ENOENT`)** — trình duyệt Chrome trên máy chưa bật remote debugging (`DevToolsActivePort`), nên không thể tự động điều khiển Chrome trực tiếp. Không tuyên bố Chrome UI PASS.
- Toàn bộ route Flask, HTML/JS contract, RBAC (`Customer` vs `Admin`), ẩn Geometry Review trên tab `Nhận diện AI`, `Camera giao thông`, `Hồ sơ vi phạm`, tách hồ sơ `DEMO`, và `GET /api/admin/violations/<id>/report.pdf` đã kiểm chứng qua Flask `test_client()`.

---

## 7. Regression cuối cùng & Exit Code

- **Lệnh thực thi:** `.\.venv\Scripts\python.exe scripts\run_regression.py --output reports\final_ocr_freeze\final_test_results.txt`
- **Kết quả:** **`338/338 PASS`**, `Failed: 0`, `Errors: 0`, `Skipped: 0`, Elapsed: `36.928s`, **`ACTUAL_EXIT_CODE: 0`**.

---

## 8. Rủi ro còn lại (ghi nhận trung thực cho báo cáo tốt nghiệp H02)

1. **Giới hạn độ phân giải OCR với Tesseract:** Trên video CCTV góc rộng nén H.264 nơi biển số chỉ cao `17–30px`, Tesseract không đọc được chính xác từng ký tự và trả `UNKNOWN` an toàn (0% biển sai). Để đọc biển số ở khoảng cách xa cần camera độ phân giải cao hơn hoặc thay bộ đọc bằng mô hình deep-learning OCR (CRNN/PaddleOCR) ở hướng phát triển tiếp theo.
2. **AutoGeometry trên video bị che vạch / bóng râm mạnh (`420`, `cctv_6s`):** Giữ trạng thái an toàn `NEEDS_CONFIRMATION` (không tự đoán vạch dừng), cần cấu hình 1 lần tại `Camera giao thông` cho camera cố định.
3. **Kiểm thử thao tác trực tiếp trên Chrome:** Cần người dùng mở `http://127.0.0.1:5000` trên Chrome thực tế để nghiệm thu mắt thường trước buổi bảo vệ.

---

## 9. Kết luận đóng băng

**`READY WITH KNOWN LIMITATIONS`** — Hệ thống đã ổn định, trung thực khoa học, không false positive, không hiển thị biển số sai, luồng Public Auto Upload chạy thực tế được trên `4/6` video dương tính, và `338/338` regression PASS (`ACTUAL_EXIT_CODE: 0`).
