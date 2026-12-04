# TASK 31D – FINAL IMAGE & VIDEO ACCEPTANCE CLOSURE REPORT
## Hệ thống Giám sát Phương tiện Vượt đèn đỏ & Nhận dạng Biển số xe (Hybrid YOLO11n + CBAM)

- **Ngày hoàn thiện nghiệm thu:** 27/11/2026
- **Bảo toàn nguyên vẹn:** 4 checkpoint production (`models/yoloA..D/best.pt`), schema SQLite 4 bảng, dữ liệu production (`data/traffic_evidence.db`) không bị thay đổi; chưa huấn luyện baseline.
- **Kết luận cuối cùng:**
  - **`IMAGE MODE: PARTIAL`** *(Giao diện sạch, Monitoring Region 4 biên và phân loại 4 trạng thái hoạt động chuẩn trên ảnh giao lộ; còn hạn chế với ảnh cận cảnh phi giao lộ, OCR biển nhỏ và Chrome local file upload `NOT VERIFIED` do sandbox MCP).*
  - **`VIDEO MODE: COMPLETE`** *(Đồng nhất 1 `crossing_timestamp` duy nhất `diff = 0.00000000`, đủ truy vết 3 frame `before/crossing/after`, hoàn thiện `evidence_completeness`, 3/3 video `AUTO_CONFIRMED` giữ đúng 1 vi phạm, 3/3 video fail-closed giữ `NEEDS_CONFIRMATION`, `Download.mp4` 0 FP).*
  - **`FINAL DEMO: READY WITH LIMITATIONS`**

---

## I. Hoàn thiện Video Evidence & Điều tra Video `410`

- **Kiểm tra YOLO-C trực tiếp trên Video `410` (Track 2, 12 frame liên tiếp `f=65..76`, gồm trước crossing `65..69`, crossing `70`, sau crossing `71..76`):**
  - Ngay cả khi hạ ngưỡng xuống `conf >= 0.10`, `models/yoloC/best.pt` trả về `0` phát hiện (`[]`) trên toàn bộ 12 crop đuôi xe (`180×188` – `193×187 px`) của xe sedan trắng `"TẬP LÁI"` do biển số trắng nhỏ/chói sát tấm bảng xanh `"TẬP LÁI"`.
  - **Quyết định trung thực:** Không tạo plate crop giả, giữ `plate = "UNKNOWN"`, `plate_crop_path = None`.
- **Trạng thái `evidence_completeness` riêng từng thành phần trong `raw_metadata` (không phá vỡ schema SQLite):**
  - `398`: `original_frame=True`, `annotated_frame=True`, `vehicle_crop=True`, `plate_crop=True` (`plate_crop_reason=None`).
  - `410`: `original_frame=True`, `annotated_frame=True`, `vehicle_crop=True`, `plate_crop=False` (`plate_crop_reason="yolo_c_no_plate_detected_across_track_window"`).
  - `428`: `original_frame=True`, `annotated_frame=True`, `vehicle_crop=True`, `plate_crop=True` (`plate_crop_reason=None`).

---

## II. Thống nhất Crossing Timestamp & Truy vết đầy đủ 3 Frame (`before / crossing / after`)

- **Nguồn timestamp chuẩn duy nhất:** Nội suy tuyến tính giữa 2 frame kề nhau (`prev_ts + (-prev_sd / (cur_sd - prev_sd)) * (cur_ts - prev_ts)`) trong cả `source/crossing_gate.py` và `source/violation_engine.py`, lưu nhất quán vào DB (`crossing_timestamp_seconds`) và `raw_metadata`. Tuyệt đối không lấy thời điểm xác nhận sau hysteresis (`f=73` trên `410`) thay cho thời điểm cắt vạch vật lý (`f=70`).
- **Kết quả kiểm chứng trên `398`, `410`, `428` (`reports/task31d_closure/task31d_closure_evidence.json`):**

| Video | Track | CrossingGate TS (s) | DB / ViolationEngine TS (s) | Sai lệch `|diff|` | Before Frame (`cp`, `sd`) | Crossing Frame (`cp`, `sd`) | After Frame (`cp`, `sd`) | Finite `s` | Stop-line Endpoints |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- | :--- | :---: | :--- |
| **`398`** | `5` | `2.50498478` | `2.50498478` | **`0.00000000`** | `f69`: `(476.6, 679.3)`, `-4.34` | `f70`: `(484.4, 665.4)`, `+9.65` | `f71`: `(484.4, 665.3)`, **`+9.70`** | `0.391` | `[273, 675, 813, 675]` |
| **`410`** | `2` | `2.43678059` | `2.43678059` | **`0.00000000`** | `f69`: `(756.2, 645.7)`, `-3.69` | `f70`: `(754.2, 637.5)`, `+4.54` | `f71`: `(754.2, 637.5)`, **`+4.47`** | `0.291` | `[632, 642, 1052, 642]` |
| **`428`** | `1` | `0.44647334` | `0.44647334` | **`0.00000000`** | `f12`: `(793.8, 683.6)`, `-3.59` | `f13`: `(797.3, 655.8)`, `+24.25` | `f14`: `(797.3, 655.7)`, **`+24.26`** | `0.517` | `[452, 680, 1120, 680]` |

---

## III. IMAGE ACCEPTANCE MATRIX

| Case / Ảnh | Expected | Actual | Evidence | Status | Remaining Limitation |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `01_diag_61K10275` (`858×611`) | Giữ 2 xe vùng giám sát, loại xe xa upstream & ngược chiều; clean overlay; không `VIOLATION_CONFIRMED` | `8 RAW → 4 Road → 2 Mon → 2 Display`; `status=UNDETERMINED` (2 đèn xanh+đỏ đồng thời), `temporal_evidence=False`, `0` `LALAMOVE` | `reports/task31d_closure/images/01_diag_61K10275_clean.png` | **PASS** | Biển `61K-102.75` (`41×21 px`) quá nhỏ cho Tesseract → `UNKNOWN` |
| `02_moto_20B1` (`721×833`, biển `20-B1 267.35`) | Nhận diện xe máy cận cảnh; không vẽ vạch dừng giả đè biển số; không `VIOLATION_CONFIRMED` | **TRƯỚC SỬA:** Vẽ vạch dừng giả `[0,515,569,515]` cắt ngang biển, `Display=0`, `plates=[]`. **SAU SỬA (`CLOSEUP_VEHICLE_PHOTO`):** `sl=None`, `1 RAW → 1 Display`, `status=NEEDS_GEOMETRY_REVIEW` | `reports/task31d_closure/images_after_fix/02_moto_20B1_after.png` | **PASS (FIXED)** | Tesseract trả `UNKNOWN` do góc nghiêng/gạch nền quanh biển |
| `03_moto_20AK` (`727×825`, biển `20-AK 025.57`) | Nhận diện xe máy cận cảnh & đọc đúng biển `20AK-025.57`; không vẽ vạch dừng giả | **TRƯỚC SỬA:** Vẽ vạch dừng giả `[199,512,476,512]` đè lên biển, `Display=0`, `plates=[]`. **SAU SỬA (`CLOSEUP_VEHICLE_PHOTO`):** `sl=None`, `1 RAW → 1 Display`, **`plates=['20AK-025.57']` (EXACT MATCH)** | `reports/task31d_closure/images_after_fix/03_moto_20AK_after.png` | **PASS (FIXED)** | Không có — đã sửa triệt để nguyên nhân gốc |
| `04_side_angle` (`1043×591`) | Góc nghiêng thiếu stop-line → fail-closed `NEEDS_GEOMETRY_REVIEW` | `sl=None`, `status=NEEDS_GEOMETRY_REVIEW`, `temporal_evidence=False` | `reports/task31d_closure/images/04_side_angle_clean.png` | **PASS** | Cần Admin Geometry Review cho góc camera lệch |
| `05_4k_intersection` (`3840×2160`) | Lọc không gian ổn định trên ảnh 4K; không `VIOLATION_CONFIRMED` | `10 RAW → 7 Road → 7 Mon → 7 Display`, `status=UNDETERMINED` | `reports/task31d_closure/images/05_4k_intersection_clean.png` | **PASS** | Biển số nhỏ từ góc cao CCTV trả `UNKNOWN` |
| `06_traffic_extra` (`791×492`) | Lọc xe ngoài vùng giám sát; không `VIOLATION_CONFIRMED` | `9 RAW → 2 Road → 2 Mon → 2 Display`, `status=UNDETERMINED` | `reports/task31d_closure/images/06_traffic_extra_clean.png` | **PASS** | Không có đèn rõ trên ảnh → `UNDETERMINED` |
| Chrome Local Image Upload | Upload ảnh trực tiếp trên trình duyệt Chrome | Công cụ MCP bị giới hạn sandbox đường dẫn cục bộ | Không dùng HTTP API thay thế | **NOT VERIFIED** | Cần người dùng chọn file trực tiếp trên `http://127.0.0.1:5000` |

---

## IV. VIDEO ACCEPTANCE MATRIX

| Case / Video | Expected | Actual | Evidence | Status | Remaining Limitation |
| :--- | :--- | :--- | :--- | :---: | :--- |
| **`398`** | `AUTO_CONFIRMED`, 1 vi phạm (`T5@f70 red`), 4/4 ảnh, unified TS, 3-frame trace | `viol=1`, `gate_ts=db_ts=2.50498s (diff=0)`, `f69→f70→f71`, `4/4` ảnh + DB `id=1`, `0` dup | `task31d_closure_evidence.json` + `task31c/398/*` | **PASS** | Biển số mờ CCTV → `UNKNOWN`; CPU `3.66 FPS` (không realtime) |
| **`410`** | `AUTO_CONFIRMED`, 1 vi phạm (`T2@f70 red`), unified TS, 3-frame trace, giải trình plate crop | `viol=1`, `gate_ts=db_ts=2.43678s (diff=0)`, `f69→f70→f71`, `3/4` ảnh + `plate_crop_reason` rõ ràng, DB `id=2`, `0` dup | `task31d_closure_evidence.json` + `task31c/410/*` | **PASS** | YOLO-C không bắt được biển trên 12 frame `f65..76` → `UNKNOWN` |
| **`428`** | `AUTO_CONFIRMED`, 1 vi phạm (`T1@f13 red`), 4/4 ảnh, unified TS, 3-frame trace | `viol=1`, `gate_ts=db_ts=0.44647s (diff=0)`, `f12→f13→f14`, `4/4` ảnh + DB `id=3`, `0` dup | `task31d_closure_evidence.json` + `task31c/428/*` | **PASS** | Biển số mờ CCTV → `UNKNOWN`; CPU `3.20 FPS` |
| **`388`** | Fail-closed `NEEDS_CONFIRMATION`, `0` vi phạm | `NEEDS_CONFIRMATION`, `0` vi phạm (Task 31B) | `task31b_release_verification.json` | **PASS** | Cần Admin Geometry Review |
| **`420`** | Fail-closed `NEEDS_CONFIRMATION`, `0` vi phạm tự động | `NEEDS_CONFIRMATION`, `0` vi phạm (Task 31B; `1/1` sau Admin Review) | `task31b_release_verification.json` | **PASS** | Cần Admin Geometry Review |
| **`cctv_6s_h264.mp4`** | Fail-closed `NEEDS_CONFIRMATION`, `0` vi phạm tự động | `NEEDS_CONFIRMATION`, `0` vi phạm (Task 31B; `1/1` sau Admin Review) | `task31b_release_verification.json` | **PASS** | Cần Admin Geometry Review |
| **`Download.mp4`** | `0` False Positive, `0` crossing giả | `0` crossing candidates, `0` vi phạm, `0` DB rows (Task 31B/31C) | `task31b_release_verification.json` | **PASS** | CPU `4.94 FPS` |
| Chrome Local Video Upload & Admin Login | Upload `398` và duyệt hồ sơ Admin trên Chrome | Customer UI/5-cột/RBAC PASS; file upload & Admin login cần thao tác thủ công | Không dùng HTTP API thay thế | **NOT VERIFIED** | Cần người dùng chạy trực tiếp trên Chrome (`http://127.0.0.1:5000`) |

---

## V. Kết luận cuối cùng

- **`IMAGE MODE`: `PARTIAL`**
- **`VIDEO MODE`: `COMPLETE`**
- **`FINAL DEMO`: `READY WITH LIMITATIONS`** *(Sẵn sàng demo hoàn chỉnh với lưu ý minh bạch: Admin xác nhận Geometry Review cho camera góc mới, hạn chế OCR với biển quá nhỏ `<25px`, tốc độ CPU `3.2–6.3 FPS` là hậu kiểm không phải realtime, và kiểm thử chọn file cục bộ trực tiếp trên Chrome bởi người dùng).*
