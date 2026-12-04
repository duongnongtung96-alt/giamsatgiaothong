# BÁO CÁO NGHIỆM THU TASK 06C – INVESTIGATE & FIX OCR CROP/PADDING REGRESSION

- **Ngày hoàn thành:** 2026-11-23
- **Phạm vi sửa:** Hẹp, chỉ xử lý 3 hàm crop/preprocessing (`estimate_plate_from_crop`, `_resize_plate_single_stage`, `_trim_dark_plate_border`) trong `app.py` + 1 unit test mới trong `tests/test_phase4b_pipeline.py`. Không đổi YOLO-A/B/C/D, DB production, validator, ngưỡng confidence (`0.55`/`0.70`), Tiny Crop Gate, tracking hay Violation Engine.
- **Kết luận cuối:** **`PASS`**

---

## 1. Nguyên nhân gốc (bằng chứng từ Giai đoạn A & B)

Truy vết từng bước và kiểm tra ảnh trung gian (`intermediate_before/` + `stage_a_before_trace.csv`) kết hợp thử nghiệm tách biến độc lập Giai đoạn B (`Opt0..Opt5`) chứng minh **3 nguyên nhân tương tác gây lỗi `5→9` trên `S035`/`S034` và tụt confidence trên `S014`**:

1. **`_trim_dark_plate_border()` quá hung hăng (quét không liên tục tới `18% Y / 14% X` + bóc thêm `2 px`):**
   - Trên **`S037`** (`intermediate_before/S037_resolver_new_pad/03_after_trim.png`): **cắt mất nửa nét trái chữ số `'5'`** (`51A → 31A`), buộc OCR phải chạy tới 14 lệnh mới được nhánh untrimmed cứu.
   - Trên **`S014`** (`intermediate_before/S014_resolver_new_pad/03_after_trim.png`): gọt mất `35%` chiều cao (`83×57 → 61×37`), sát vào viền chữ làm tụt confidence từ `0.805` xuống `0.29`.
   - Trên **`S034`** (`intermediate_before/S034_resolver_new_pad/07_var4.png`): để lại góc đen khung biển dưới số `'5'`, khiến biến thể Otsu + `PSM 11` đọc nhầm `'5' → '9'` (`20B1-267.39`, `conf=0.745`, kích hoạt `early_exit`).
2. **Mức trần chiều cao `_resize_plate_single_stage()` quá lớn cho biển 1 dòng (`max_h = 180`):**
   - Trên **`S035`** (`772×268` → `resized = 604×180`, chiều cao ký tự ~`130 px` vượt quá vùng tối ưu `50–85 px` của Tesseract 5 LSTM): dưới `PSM 6`, các biến thể `v0/v1/v2` (`636×212`) đọc nhầm số `'5'` thứ hai thành `'9'` (`20A-159.46`, `conf=0.70–0.73`, kích hoạt `early_exit`).
3. **Padding `estimate_plate_from_crop()` bị thu hẹp lệch pha ở Task 06A (`min(10, 4%/6%)` thay vì `8%/15%`):**
   - Thử nghiệm cô lập Giai đoạn B chứng minh khi đổi `_trim_dark_plate_border()` sang **quét viền đen ngoài liên tục an toàn** (`safe_contiguous_trim`), giữ cân bằng chiều cao theo bố cục 1 dòng/2 dòng (`max_h=112` cho 1 dòng, `max_h=240` cho 2 dòng) và khôi phục padding nhất quán `8%/15%` ở `estimate_plate_from_crop()`, số ca đọc sai **`WRONG_MISREADS` giảm từ `2 → 0` trên mọi chế độ padding**!

---

## 2. File & hàm thay đổi (tối thiểu)

1. **`app.py`:**
   - `estimate_plate_from_crop()` (`app.py:1359-1362`): Khôi phục padding chuẩn `pad_x = max(2, int((x2-x1)*0.08))`, `pad_y = max(2, int((y2-y1)*0.15))`.
   - `_resize_plate_single_stage()` (`app.py:1646-1668`): Đặt trần chiều cao đối xứng theo chiều cao ký tự tối ưu của Tesseract 5 LSTM: 1 dòng `target_h=80, max_h=112`; 2 dòng `target_h=128, max_h=240`; `max_w=560`.
   - `_trim_dark_plate_border()` (`app.py:1671-1701`): Chỉ cắt **dải đen liên tục từ mép ngoài** (`while` dừng ngay khi gặp dòng/cột sáng đầu tiên, trần cứng `<= 12% Y / <= 7% X`, tỷ lệ pixel tối `>= 0.75`, bỏ bước bóc mù `+2px`, giữ tối thiểu `>= 75% H` và `>= 84% W`). Kiểm tra trực quan `intermediate_after/S037/02_after_safe_trim.png` và `intermediate_after/S014/02_after_safe_trim.png` xác nhận **0 cắt mất nét ký tự**.
   - **Tác động các hàm khác:** `resolve_violation_plate_from_crops()`, `ocr_plate_details()`, `process_traffic_frame()`, `process_video()`, `POST /api/plate-ocr-test` **không bị sửa chữ ký hay luồng gọi**, giữ nguyên validator, ngưỡng confidence (`0.55`/`0.70`) và Tiny Crop Gate.
2. **`tests/test_phase4b_pipeline.py`:**
   - Thêm `test_20_task06c_safe_contiguous_trim_and_symmetric_resize` (không sửa test cũ).

---

## 3. Backup và SHA-256

Backup đầy đủ trước sửa tại `.codex_backups/20261123_task06c_before/` (100% khớp SHA-256). Chi tiết tại `sha256_verification.txt`:

- **File đã sửa (2 file):**
  - `app.py`: `43F6A66BD466DC94D60FED1516806E00FD4286ECA28949BA9E83C18A9DA9B6FC` → `CA8AD0DFCD0AB07E1E16A9EAEFB7BC0E52352544D4D47C5C86911A00035DAD93`
  - `tests/test_phase4b_pipeline.py`: `8201F1BFC3ABCEA85359057B9C068D6C2C30A6BF3366E9B969E2282A24DEB6BA` → `A75A693936DDCA21B1B73405EA84E783E5769CF9395D4AC06E5851621517A3A1`
- **9/9 file bảo vệ (`data/traffic_evidence.db`, `models/yoloA..D/best.pt`, `source/track_ledger.py`, `source/vehicle_zones.py`, `source/violation_engine.py`, `source/model_config.py`):** **`protected_unchanged = True`**.

---

## 4. Kết quả Trước / Sau trên các mẫu trọng điểm (qua đúng Production Resolver)

Chi tiết tại `sample_comparison.csv` và `preprocessing_trace.csv`:

| Sample | Kỳ vọng (D1) | Trước sửa (`resolve_violation_plate_from_crops`) | Sau sửa (`resolve_violation_plate_from_crops`) | Qua `POST /api/plate-ocr-test` | Kết quả D1 |
|---|---|---|---|---|---|
| **`S035`** | `20A-155.46` hoặc `UNKNOWN`, **cấm `20A-159.46`** | `772×268` → **`20A-159.46`** (`conf=0.70`, **SAI!**) | `822×322` → **`UNKNOWN`** (`raw='20A-155.46'`, hết đọc sai `5→9`!) | **`HTTP 200: 20A-155.46`** (`conf=0.79`) | **PASS** |
| **`S034`** | `20B1-267.35` hoặc `UNKNOWN`, **cấm `20B1-267.39`** | `313×248` → **`20B1-267.39`** (`conf=0.745`, **SAI!**) | `339×296` → **`20B1-267.35`** (`conf=0.597`, **ĐÚNG 100%!**) | — | **PASS** |
| **`S014`** | Ưu tiên `59X3-080.50`, nếu chưa đủ tin cậy phải `UNKNOWN` | `83×57` → `UNKNOWN` (`conf=0.29`) | `89×65` → **`UNKNOWN`** (`raw='59-X3 08050'`, `conf=0.465`, tăng từ `0.29→0.465`, an toàn) | — | **PASS** |
| **`S037`** | Tiếp tục đọc đúng `51A-175.56` | `170×61` → `51A-175.56` (`conf=0.89`, `14` calls) | `182×71` → **`51A-175.56`** (`conf=0.71`, **`1` call**, `177.3 ms` — nhanh hơn `14×`!) | **`HTTP 200: 51A-175.56`** (`conf=0.91`) | **PASS** |
| **`S036`** | Tiếp tục `UNKNOWN` theo validator hiện tại | `UNKNOWN` (`invalid_vn_plate_format`) | **`UNKNOWN`** (`invalid_vn_plate_format`) | — | **PASS** |
| **`S001`** | Tiny Crop Gate chặn, `0` Tesseract calls | `10×9` → `UNKNOWN` (`0` calls) | `10×9` → **`UNKNOWN`** (`plate_crop_too_small`, **`0` calls**, `0.0 ms`) | — | **PASS** |
| **`S002`** *(bổ sung)* | `59K2-894.26` | — | `53×48` → **`59K2-894.26`** (`conf=0.815`, `6` calls) | — | **PASS** |

---

## 5. Kết quả Full Regression (D2)

- **Lệnh chạy:** `.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v`
- **Log đầy đủ:** `reports/task06c_ocr_crop_fix/regression_results.txt`
- **Kết quả:** **`Ran 182 tests in 10.541s — OK`** (`182` PASS / `0` FAIL / `0` ERROR / `0` SKIP, exit code `0`).

---

## 6. Kết quả Production Integration & 4-Video E2E (D3)

Chi tiết tại `production_e2e_results.csv` (chạy trên DB tạm cô lập `task06c_temp_evidence.db`, không chạm DB production):

| Video | Frame | Tracks | YOLO-C calls | Plate crops | Tiny gate blocked | Tesseract calls | Violations | DB tạm rows | Dedup run 2 | Kết quả |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `cctv_6s_h264.mp4` (`y=470`) | 96 | 3 | 4 | 1 | **1** | **0** | **1** | **1** | **0** | **PASS** (`plate="UNKNOWN"`, `plate_crop_too_small`, đủ 3 ảnh đọc được `768×576`, `68×142`, `10×9`, đúng `track_id=5`, `journey_id=1`) |
| `giao_thong_nga_tu.mp4` | 52 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | **PASS** (Violation-Only OCR) |
| `Download.mp4` (150f) | 150 | 46 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | **PASS** |
| `test_traffic.mp4` (30f) | 30 | 13 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | **PASS** |

- **`process_traffic_frame(analysis_mode=True, run_ocr=True)` trên `giao_thong_nga_tu.mp4` `f=10`:** Đọc đúng **`59K2-894.26`**.
- **`POST /api/plate-ocr-test` (test client an toàn, thư mục upload tạm):** `S035 → HTTP 200: 20A-155.46 (conf=0.79)`, `S037 → HTTP 200: 51A-175.56 (conf=0.91)`.
- **Whitelist thực tế quan sát trong live Tesseract calls:** `ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-.` (100% khớp).

---

## 7. Các giới hạn chưa giải quyết (Follow-up cho Task 07)

1. **`S035` qua `resolve_violation_plate_from_crops()` trả `UNKNOWN` (an toàn, không sai):** Do padding `15%` trên ảnh toàn cảnh chứa chữ nền `"obs)"` ở phía trên biển vàng, cần bộ định vị/cắt nội biển thông minh hơn hoặc bước tách viền cho ảnh ngoại lệ (đã xác nhận qua `/api/plate-ocr-test` không pad thì đạt `20A-155.46` `conf=0.79`).
2. **`S014` qua resolver đạt `raw='59-X3 08050'` nhưng `conf=0.465 < 0.55`:** Tách 2 dòng theo horizontal projection profile ở Task 07 sẽ cải thiện độ tin cậy cho biển xe máy 2 dòng nghiêng.
3. **`S036` (`20-AK 025.57`):** Chưa mở rộng validator seri 2 chữ cái & biển 4 số cũ (thuộc Task 07).
4. **Cảnh báo OpenH264 trên Windows host:** OpenCV fallback từ `avc1` sang `mp4v` do thiếu `openh264-2.5.0-win64.dll`.

---

## 8. Bảng tổng hợp kết luận từng hạng mục

| Hạng mục | Phân loại |
|---|---|
| Giai đoạn A – Tái hiện & xác định nguyên nhân gốc bằng ảnh trung gian | **`PASS`** |
| Giai đoạn B – Thử nghiệm tách biến có kiểm soát (`WRONG=0`) | **`PASS`** |
| Giai đoạn C – Sửa tối thiểu + Backup + SHA-256 (`9/9` file bảo vệ không đổi) | **`PASS`** |
| D1 – 6 mẫu trọng điểm qua `resolve_violation_plate_from_crops()` (`0` ca đọc sai `5→9`) | **`PASS`** |
| D2 – Full Regression Suite (`182/182` PASS, exit code `0`) | **`PASS`** |
| D3 – Production Integration (`process_video` 4 video + `analysis_mode` + `/api/plate-ocr-test`) | **`PASS`** |
| D4 – Bảo vệ dữ liệu & phạm vi (`protected_unchanged=True`, 0 thay đổi ngoài phạm vi) | **`PASS`** |
| **KẾT LUẬN TỔNG THỂ TASK 06C** | **`PASS`** |

> Hoàn tất Task 06C. Đang dừng tại đây và chờ chỉ thị triển khai Task 07 của chủ đồ án.
