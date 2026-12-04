# BÁO CÁO KIỂM TOÁN NGHIỆM THU CUỐI VALIDATOR – TASK 07D

- **Ngày kiểm toán:** 2026-11-23
- **Chế độ thực thi:** **100% READ-ONLY** (không chỉnh sửa bất kỳ source code, test, template, checkpoint hay cơ sở dữ liệu production nào — xác nhận **`38/38` file giữ nguyên SHA-256** và khớp tuyệt đối với trạng thái kết thúc Task 07C).
- **Kết luận cuối Task 07D:** **`PASS`** — Đủ toàn bộ 6/6 điều kiện nghiệm thu Mục 8.

---

## 1. Điều tra Baseline `exit code 1` ở Task 07C (Mục 2)

Chi tiết bằng chứng và tái hiện thực nghiệm lưu tại [baseline_failure_investigation.md](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07d_final_acceptance/baseline_failure_investigation.md):

- **Không có bất kỳ test FAIL/ERROR/SKIP hay lỗi import/môi trường nào ở baseline 182 tests:** giải mã UTF-16LE toàn bộ `432` dòng của `reports/task07c_validator_implementation/baseline_regression.txt` (sinh từ `task-1159`) xác nhận kết thúc chính xác bằng **`Ran 182 tests in 11.738s — OK`**.
- **Nguyên nhân gốc của `exit code 1`:** Lệnh baseline chạy trong **Windows PowerShell 5.1** với `2>&1 | Tee-Object ... | Select-Object -Last 15`. Vì Python `unittest` (và cảnh báo OpenCV `moov atom not found`) ghi ra `stderr`, PowerShell 5.1 bọc `stderr` thành `NativeCommandError` và trả exit code `1` cho shell dù Python `unittest` thoát mã `0`. Đã tái hiện thực nghiệm trực tiếp (`PS5.1 2>&1 stderr repro rc = 1`).
- **Vì sao lần chạy sau (`190/190`) và Task 07D trả `exit_code = 0`:** Do chạy trực tiếp qua Python `subprocess.run(..., capture_output=True)`, giữ nguyên mã thoát thực của `unittest` (`0`).

---

## 2. Kiểm tra độc lập Source Code & Bộ Test (`190/190 PASS`, Mục 3)

Đã kiểm tra trực tiếp [source/plate_validator.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/source/plate_validator.py), [tests/test_plate_validator.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/tests/test_plate_validator.py) và các wrapper trong [app.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py), sau đó chạy độc lập 3 nhóm kiểm thử:

| Nhóm kiểm thử chạy độc lập | Số lượng | PASS | FAIL | ERROR | SKIP | Exit Code | Thời gian | File log |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| **Validator mới (`tests.test_plate_validator`)** | **8 methods (`62` spec cases)** | **8 (`62/62`)** | **0** | **0** | **0** | **`0`** | `2.881s` | [validator_test_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07d_final_acceptance/validator_test_results.txt) |
| **13 file regression cũ (`PYTHONPATH=tests`)** | **182** | **182** | **0** | **0** | **0** | **`0`** | `12.846s` | [regression_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07d_final_acceptance/regression_results.txt) |
| **Tổng Full Discovery (`discover -s tests`)** | **190** | **190** | **0** | **0** | **0** | **`0`** | `14.197s` | [regression_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07d_final_acceptance/regression_results.txt) |

---

## 3. Kiểm tra 4 Video Production trên DB tạm cô lập (`4/4 PASS`, Mục 4)

Chạy thực tế cả 4 video theo đúng hình học đã xác minh ở Task 06C (không tự chỉnh cấu hình), lưu chi tiết tại [four_video_e2e_results.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07d_final_acceptance/four_video_e2e_results.csv):

| Video | Frame xử lý | Geometry Status | Violation | YOLO-C Calls | Tesseract Calls | DB tạm Rows | Duplicate (Run 2) | Evidence đọc được | Classification | Raw OCR | Final Plate | Reason Code | Kết quả |
|---|---:|---|---:|---:|---:|---:|---:|---|---|---|---|---|---|
| `cctv_6s_h264.mp4` | 96 | `ADMIN_CONFIRMED` (`y=470`) | **1** | 4 | **0** | **1** | **0** | **3/3** | `UNVERIFIED` | `UNKNOWN` | `UNKNOWN` | `plate_crop_too_small` | **PASS** |
| `giao_thong_nga_tu.mp4` | 52 | `ADMIN_CONFIRMED` (`y=432`) | 0 | **0** | **0** | 0 | 0 | `0/0` | `N/A` | `N/A` | `N/A` | `no_violation_ocr_not_invoked` | **PASS** |
| `Download.mp4 (150f)` | 150 | `NEEDS_CONFIRMATION` | 0 | **0** | **0** | 0 | 0 | `0/0` | `N/A` | `N/A` | `N/A` | `geometry_unconfirmed_violation_blocked` | **PASS** |
| `test_traffic.mp4 (30f)` | 30 | `NEEDS_CONFIRMATION` | 0 | **0** | **0** | 0 | 0 | `0/0` | `N/A` | `N/A` | `N/A` | `geometry_unconfirmed_violation_blocked` | **PASS** |

- Xác nhận giữ nguyên 100% hợp đồng **Violation-Only OCR** (0 YOLO-C / 0 Tesseract khi không có vi phạm), **Tiny Crop Gate** (`0` Tesseract calls trên `cctv_6s_h264.mp4`), **deduplication** (`0` bản ghi trùng khi chạy lại), và **evidence persistence** (`3/3` ảnh toàn cảnh + crop xe + crop biển số giải mã hợp lệ trên DB tạm; DB production không bị chạm).

---

## 4. Kiểm tra 7 mẫu OCR – Tách rạch ròi 3 chỉ số độc lập (Mục 5)

Chạy trực tiếp qua production `resolve_violation_plate_from_crops()`, lưu chi tiết tại [ocr_sample_acceptance.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07d_final_acceptance/ocr_sample_acceptance.csv). **Tuyệt đối không gộp 3 chỉ số thành 1 tỷ lệ PASS chung:**

| Sample | Ground Truth | (1) Validator trên chuỗi Ground Truth | (2) OCR thực tế đọc khớp từ ảnh (Resolver) | (3) Fallback `UNKNOWN` an toàn (khi OCR chưa đạt) | Chống False Accept | Raw OCR thực tế | Calls |
|---|---|---|---|---|---|---|---:|
| **`S035`** | `20A-155.46` | **ĐẠT** (`CURRENT_STANDARD: 20A-155.46`) | Chưa tự chấp nhận qua resolver *(nhưng đọc đúng `20A-155.46`, `conf=0.79` qua `/api/plate-ocr-test`)* | **ĐẠT** (`SAFE_UNKNOWN: below_confidence_threshold`) | **0 false accept** (không trả `20A-159.46`) | `20A-155.46` | 15 |
| **`S034`** | `20B1-267.35` | **ĐẠT** (`CURRENT_STANDARD: 20B1-267.35`) | **KHỚP CHÍNH XÁC** (`20B1-267.35`, `conf=0.597`) | Không cần fallback | **0 false accept** (không trả `20B1-267.39`) | `20-B 1267.3 5` | 15 |
| **`S014`** | `59X3-080.50` | **ĐẠT** (`CURRENT_STANDARD: 59X3-080.50`) | Chưa tự chấp nhận (`conf=0.465 < 0.55`) | **ĐẠT** (`SAFE_UNKNOWN: below_confidence_threshold`) | **0 false accept** | `59-X3 08050` | 15 |
| **`S037`** | `51A-175.56` | **ĐẠT** (`CURRENT_STANDARD: 51A-175.56`) | **KHỚP CHÍNH XÁC** (`51A-175.56`, `conf=0.71`) | Không cần fallback | **0 false accept** | `51A-175.56` | **1** |
| **`S036`** | `20AK-025.57` | **ĐẠT** (`CURRENT_STANDARD: 20AK-025.57`) | Chưa tự chấp nhận (Tesseract đọc nhầm `'2'→'7'`: `70-AK 075.57`, `conf=None`) | **ĐẠT** (`SAFE_UNKNOWN: below_confidence_threshold`) | **0 false accept** (không chấp nhận `70AK-075.57`) | `70-AK 075.57` | 15 |
| **`S002`** | `59K2-894.26` | **ĐẠT** (`CURRENT_STANDARD: 59K2-894.26`) | **KHỚP CHÍNH XÁC** (`59K2-894.26`, `conf=0.815`) | Không cần fallback | **0 false accept** | `59-K2 894.26` | 6 |
| **`S001`** | `UNREADABLE` (tiny) | **ĐẠT** (`UNVERIFIED: UNKNOWN`, `plate_crop_too_small`) | Không áp dụng (ảnh quá nhỏ `10×9`) | **ĐẠT** (`SAFE_UNKNOWN_TINY_GATE_0_CALLS`) | **0 false accept** | `UNKNOWN` | **0** |

**Tổng hợp 3 chỉ số tách biệt:**
- **Chỉ số 1 — Validator trên chuỗi Ground Truth:** **`7/7`** (`6/6` chuỗi biển đọc được nhận dạng chính xác gồm cả `S036` `20AK-025.57` + `1/1` mẫu quá nhỏ `S001` chặn đúng `UNVERIFIED`).
- **Chỉ số 2 — OCR thực tế đọc khớp từ ảnh qua `resolve_violation_plate_from_crops()`:** **`3/6` mẫu đọc được** (`S034`, `S037`, `S002`) — cộng thêm `S035` khớp chính xác qua `/api/plate-ocr-test`; còn `S014` và `S036` chưa đạt ngưỡng OCR do giới hạn đọc ảnh 2 dòng của Tesseract (ngoài phạm vi validator).
- **Chỉ số 3 — Fallback `UNKNOWN` an toàn & Chống False Accept:** **`4/4`** ca chưa đạt ngưỡng đều trả `UNKNOWN` an toàn (**`0/7` false accept**, **`0`** biến đổi sai `raw_ocr`).

---

## 5. Xác minh toàn vẹn SHA-256 READ-ONLY (Mục 6)

Chi tiết đầy đủ tại [sha256_verification.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task07d_final_acceptance/sha256_verification.txt):
- So sánh chéo 3 mốc (`Task 07C AFTER` ↔ `Task 07D BEFORE` ↔ `Task 07D AFTER`) trên **38/38 file** (`app.py`, `source/plate_validator.py`, `tests/test_plate_validator.py`, toàn bộ `source/*.py` tracking & Violation Engine, toàn bộ `13` file test cũ, `templates/index.html`, `data/traffic_evidence.db`, `models/yoloA..D/best.pt`, `requirements.txt`).
- **Kết quả:** **`38/38 UNCHANGED (MATCH 07C & 07D)`**.

---

## 6. Kết luận nghiệm thu cuối: **`PASS`**

| Điều kiện nghiệm thu (Mục 8) | Trạng thái |
|---|---|
| Giải thích đầy đủ nguyên nhân baseline `exit code 1` kèm bằng chứng log & tái hiện | **ĐẠT** |
| `190/190` tests (`62` specification cases + `182` regression cũ) chạy độc lập thành công (`exit_code=0`) | **ĐẠT** |
| Cả 4 video production (`cctv_6s_h264`, `giao_thong_nga_tu`, `Download`, `test_traffic`) kiểm tra thực tế trên DB tạm | **ĐẠT** (`4/4`) |
| Không có false accept hoặc biến đổi sai raw OCR (3 chỉ số OCR tách bạch trung thực) | **ĐẠT** (`0/7` false accept) |
| Evidence (`3/3` ảnh đọc được) & DB tạm (dedup `0`) hoạt động chính xác | **ĐẠT** |
| Toàn bộ file bảo vệ & source code giữ nguyên SHA-256 | **ĐẠT** (`38/38`) |
