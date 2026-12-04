# OCR_AUTHENTICITY_VALIDATION — TASK 34 PHASE 1

**Mục tiêu:** Xác minh độc lập chuỗi nhận dạng biển số `YOLO-C + Temporal Median + Tesseract OCR` trên video demo chính thức `datasets/test_videos/Clip-12H-019.21-Vuot.mp4` có thực sự thực thi từ ảnh gốc hay không, và kiểm chứng chống giả mạo bằng bản sao đổi tên trung tính + che vùng biển số.

---

## 1. Xác minh 10 tiêu chí thực thi thật (Run A — `neutral_original_clip.mp4`)

Tạo bản sao byte-for-byte của `datasets/test_videos/Clip-12H-019.21-Vuot.mp4` với **tên tệp hoàn toàn trung tính không chứa chuỗi biển số**: `neutral_original_clip.mp4` (`SHA-256: 312e6de6cad85535ed0cd8126e9d8f275fea27f16f9ee3274df394aca06b5575`), chạy với **Job ID mới** (`task34-run_original-1795930603`) và **SQLite DB mới hoàn toàn tách biệt** (`run_original.db`).

| # | Tiêu chí xác minh | Bằng chứng đo thực tế (Runtime Instrumentation) | Kết quả |
|---|---|---|---|
| 1 | `YOLO-C` nạp từ checkpoint thật | `models/yoloC/best.pt`, `SHA-256: 41652fc8a0c83e675df6f29f60e3f63746fb841c0bba65f72bfcfd6045e9077d` | **PASS** |
| 2 | `YOLO-C` có lời gọi `predict()` thực tế | **`18` lời gọi `predict()` thực sự** trên 18 crop ô tô (`input_shape` từ `250×235×3` đến `277×263×3`) | **PASS** |
| 3 | Bbox biển số sinh từ model output | **`24` raw boxes** (`cls=0`, `conf=0.7495–0.7819`), ví dụ `[75.4, 206.0, 150.9, 237.2]` trên crop `254×239` | **PASS** |
| 4 | Crop biển số trích từ frame gốc | Best frame `f145`, `plate_bbox_in_vehicle_crop = [75, 205, 150, 237]`, kích thước `87×40 px` | **PASS** |
| 5 | Có đường dẫn & SHA-256 crop thực tế | `CAM-01_journey_2_frame_182_c8fe8b78_plate.jpg` (`2,668 bytes`, `SHA-256: ac7ed8a21303407ed199c3e9af527d7835a67fa9f23bb010279965e352e3f0e9`) | **PASS** |
| 6 | Temporal median dùng crop cùng `Track ID` | `Track ID = 2`, `evaluated_plate_crops = 8`, `multi_frame_agreement = 5`, `ocr_reason = multiframe_temporal_median_ocr` | **PASS** |
| 7 | `Tesseract` thực sự được gọi | **`174` lời gọi `pytesseract.image_to_data` thực tế** (gồm bước single-frame và temporal median) | **PASS** |
| 8 | Ghi nhận Raw OCR output | `raw_ocr = "12H-019 21"` (`deskew_angle = 3.58°`, `ocr_elapsed_ms = 2953.23 ms`) | **PASS** |
| 9 | Normalization & Validation chạy sau OCR | `raw_ocr: "12H-019 21"` → `normalized_ocr: "12H-019.21"`, `validation_status: format_valid`, `plate_reason_code: valid_current_car_5digit`, `province_code: "12"`, `ocr_confidence: 0.825` | **PASS** |
| 10 | Lưu vào SQLite từ đúng Job ID | `run_original.db` bảng `violations` ghi `1` dòng mới: `id=1`, `session_id=task34-run_original-1795930603`, `plate="12H-019.21"`, `evidence_integrity_status="verified"` | **PASS** |

---

## 2. Kiểm tra chống giả mạo OCR (Run B — Video đổi tên trung tính & che biển số)

- Tạo bản sao kiểm thử `neutral_occluded_clip.mp4` (`SHA-256: a8092da54ee3a77b0823c8ffeb75b6bc365aa0464adc79dfd3e3df8107b55993`, không chạm vào video gốc).
- Che vật lý toàn bộ vùng biển số sau của ô tô xanh trên `166` khung hình (`f100..f300`) bằng hình chữ nhật xám đậm (`occluded_sample_f160.jpg` đã kiểm tra trực quan).
- Chạy đối chứng có kiểm soát (`run_occluded_controlled`, Job ID mới `task34-occluded-ctrl-1795930986`, SQLite DB mới `run_occluded_controlled.db`, dùng cùng geometry `AUTO_CONFIRMED` để đảm bảo `ViolationEngine` và `YOLO-C` bắt buộc phải thực thi trên chiếc xe đã che biển).

### Bảng đối chiếu trực tiếp Run A (Gốc) vs Run B (Che biển số)

| Hạng mục | Run A — `neutral_original_clip.mp4` (Biển nguyên vẹn) | Run B — `neutral_occluded_clip.mp4` (Đã che biển số) |
|---|---|---|
| Tên tệp có chứa `12H-019.21`? | **KHÔNG** | **KHÔNG** |
| Input SHA-256 | `312e6de6cad85535...` | `a8092da54ee3a77b...` |
| Job ID & SQLite DB | `task34-run_original-1795930603` / `run_original.db` | `task34-occluded-ctrl-1795930986` / `run_occluded_controlled.db` |
| Vi phạm xác nhận | `1` (`car`, `crossing_frame=180`) | `1` (`car`, `crossing_frame=182`) |
| Số lần gọi `YOLO-C.predict()` | **`18`** (`24` boxes) | **`18`** (`14` boxes) |
| Số lần gọi `Tesseract` | **`174`** | **`0`** (bị cổng chất lượng crop loại vì không có ký tự biển số) |
| `raw_ocr` | `"12H-019 21"` | **`"UNKNOWN"`** |
| `plate` cuối cùng | **`"12H-019.21"`** (`conf = 0.825`) | **`"UNKNOWN"`** (`conf = 0.0`) |
| Bản ghi SQLite | `plate = "12H-019.21"` | **`plate = "UNKNOWN"`** |
| Tái sử dụng cache / evidence cũ? | **KHÔNG** | **KHÔNG** (`0` rò rỉ `12H-019.21`) |

*(Ghi chú bổ sung: Khi chạy AutoGeometry không override trên bản `mp4v` nén lại `neutral_occluded_clip.mp4`, hệ thống fail-closed sang `NEEDS_CONFIRMATION`, `viol=0`, `plate=[]` — cũng hoàn toàn không trả `12H-019.21`.)*

---

## 3. Kết luận Phase 1

- **VERDICT: `PASS — OCR 100% AUTHENTIC`**
- Không có bất kỳ dấu hiệu hardcode, đọc từ tên file, đọc từ ground truth hay tái sử dụng cache/database cũ nào. Khi che vùng biển số trên ảnh nguồn, kết quả lập tức chuyển từ `12H-019.21` (`conf=0.825`) sang `UNKNOWN` (`conf=0.0`).
- **Tệp dữ liệu kiểm chứng:**
  - `reports/task34_reliability/phase1_ocr/phase1_ocr_authenticity.json`
  - `reports/task34_reliability/phase1_ocr/phase1_controlled_occluded.json`
  - `reports/task34_reliability/phase1_ocr/occluded_sample_f160.jpg`
