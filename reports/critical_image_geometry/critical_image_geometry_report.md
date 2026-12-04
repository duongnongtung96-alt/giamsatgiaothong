# CRITICAL TASK — IMAGE-LEVEL DETECTION & ROAD GEOMETRY FIX REPORT

**Ngày hoàn thành:** 2026-11-27  
**Ảnh gốc truy tìm chính xác:** `uploads/3ae23d4d76f24a548661497f2765a4fc_1795691473564_6486644564987969238_6486644564987969238_94a446f7e031dcb1c8336c4dc3c19c40.jpg` (`858×611`, `198,597 bytes`, tải lên lúc `19:24:46`).

---

## 1. Root Cause & Kiểm tra độc lập từng Model

| Hạng mục | Nguyên nhân gốc (Trước sửa) | Module / File | Trạng thái sau sửa |
| :--- | :--- | :--- | :--- |
| **Road ROI, Lane ROI, Enforcement Corridor, Stop-line, Signal-to-Lane** | `process_image()` trong `app.py` chỉ gọi `process_traffic_frame(..., use_tracking=False)` mà **hoàn toàn không tính toán, không trả về API và không vẽ bất kỳ lớp hình học đường nào**, dù YOLO-D thực tế bắt được đúng vạch dừng trắng ở `y=569`. | `source/media_analysis.py`, `app.py` | **COMPLETE** — Đã bổ sung `estimate_image_geometry()` + `draw_image_geometry_overlay()` + trả trường `geometry` trong API JSON. |
| **YOLO-A (Phương tiện)** | Phát hiện 9 phương tiện (`car 0.927`, `truck 0.890`, `4 motorcycle`, `car 0.650`, `2 truck`). Không có lỗi crash. | `models/yoloA/best.pt` | **COMPLETE** |
| **YOLO-B (Đèn giao thông)** | Phát hiện chính xác cả 2 cụm đèn: trái `green_light` (`0.807`, rẽ trái), phải `red_light` (`0.725`, đi thẳng). | `models/yoloB/best.pt` | **COMPLETE** |
| **YOLO-D + OpenCV/Hough (Stop-line)** | YOLO-D phát hiện đúng vạch dừng trắng dưới cùng (`[146, 559, 725, 573]`, `conf=0.183`) + có 1 vùng yếu trên vạch mắt võng vàng box junction. | `source/media_analysis.py` | **COMPLETE** — Kết hợp `yoloD+opencv_hough` (`white_paint_ratio=0.946`, `endpoints=[146, 569, 725, 569]`, `CANDIDATE`), lọc bỏ vạch mắt võng vàng (`H ∈ [14..38]`, `|angle| > 12°`) và vạch đi bộ. |
| **YOLO-C + Tesseract OCR (`61K-102.75`)** | Trên ảnh toàn cảnh `858×611`, vùng biển số 2 dòng `61K / 102-75` chỉ có kích thước **`41×21 px`** (full-image) / **`52×24 px`** (vehicle crop, ~9 px/dòng chữ). Ngay cả khi upscale 4× + CLAHE + Otsu + tách 2 dòng `PSM 7`, Tesseract chỉ đọc được phần dòng dưới (`102-757`), không đọc được dòng trên `61K`. | `models/yoloC/best.pt`, `app.py` | **VERIFIED (HONEST `UNKNOWN`)** — Không đủ độ phân giải vật lý (~9px/dòng) để đọc chắc chắn; giữ nguyên `UNKNOWN` an toàn theo nguyên tắc không đoán ký tự. *(Lưu ý: `LALAMOVE` trên thân xe tải bị YOLO-C bắt nhầm nhưng đã bị validator loại về `UNKNOWN` do `invalid_vn_plate_format`.)* |

---

## 2. File đã sửa & Bằng chứng trực quan
- [source/media_analysis.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/source/media_analysis.py#L4271-L4510): Thêm `estimate_image_geometry()` (tính `road_roi [ESTIMATED]`, `lanes [ESTIMATED]`, `enforcement_corridor [CANDIDATE]`, `stop_line [CANDIDATE]` hợp nhất `yoloD+opencv_hough` có lọc box junction vàng & crosswalk, `signal_associations [ESTIMATED]`, luôn trả `geometry_status = "NEEDS_GEOMETRY_REVIEW"` & `is_violation_ready = False` trên ảnh tĩnh).
- [app.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py#L4128-L4215): Thêm `draw_image_geometry_overlay()` và tích hợp vào `process_image()` (trả `geometry` đồng bộ trong API và vẽ đầy đủ lên ảnh đầu ra).
- [tests/test_critical_image_geometry.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/tests/test_critical_image_geometry.py): Unit test xác minh bắt đúng vạch dừng trắng và loại bỏ vạch mắt võng vàng.
- **Ảnh trước sửa:** `results/web_outputs/3ae23d4d76f24a548661497f2765a4fc_...c40_result.png` (trống hoàn toàn các lớp hình học).
- **Ảnh sau sửa:** [after_image_geometry_overlay.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/critical_image_geometry/after_image_geometry_overlay.png) & JSON API [after_geometry_api.json](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/critical_image_geometry/after_geometry_api.json).

---

## 3. Kiểm thử không hồi quy (Video & Full Suite)
- Không chỉnh sửa bất kỳ nhánh xử lý video nào (`process_video`, `estimate_upload_context`, `ViolationEngine`, `SignalStateSmoother`, production `.pt` giữ nguyên 100%).
- **Focused Test (`test_critical_image_geometry.py`):** `1/1 PASS` (`0.011s`).
- **Full Regression (`scripts/run_regression.py`):** **`347/347 PASS`**, `Failed: 0`, `Errors: 0`, `Skipped: 0`, `22.217s`, **`ACTUAL_EXIT_CODE: 0`** ([final_test_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/critical_image_geometry/final_test_results.txt)).
