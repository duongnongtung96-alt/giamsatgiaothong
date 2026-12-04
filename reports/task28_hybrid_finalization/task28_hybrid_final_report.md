# TASK 28 — HYBRID AI TRAFFIC SURVEILLANCE SYSTEM FINALIZATION REPORT

**Ngày hoàn thiện:** 2026-11-27  
**Phạm vi:** Hoàn thiện sản phẩm hệ thống hybrid **YOLO11n + CBAM** (giữ nguyên toàn bộ production checkpoints hybrid, chưa triển khai YOLO11n Baseline).

---

## KẾT LUẬN CUỐI CÙNG

> # **`HYBRID SYSTEM: COMPLETE FOR DEMO`**

Hệ thống hybrid **YOLO11n + CBAM** đã được kiểm chứng toàn diện từ computational graph, từng model riêng lẻ, 8 kịch bản vi phạm bắt buộc, đồng bộ 3 trạng thái đèn (`GREEN → YELLOW → RED`), luồng upload E2E trực tiếp qua Flask server (`1280×720`, 4/4 ảnh bằng chứng đọc lại hợp lệ trên đĩa), kiểm soát phân quyền backend/frontend và kiểm thử trực tiếp trên Chrome (`http://192.168.1.16:5000`).

---

## 1. Current Architecture
Pipeline đa tầng khép kín chạy trên **Flask + SQLite + OpenCV + ByteTrack + Tesseract OCR**:
`YOLO-A (Vehicle + CBAM)` → `DetectionFilter / PreTrackByteTracker` → `YOLO-B (Signal V2 + CBAM)` → `SignalStateSmoother / Verified Signal ROI` → `AutoGeometry (YOLO-D + OpenCV/Hough)` → `Enforcement Corridor` → `CrossingGate` → `ViolationEngine` → *(on-demand khi xác nhận vi phạm)* `YOLO-C (Plate + CBAM)` → `Tesseract OCR + VN Validator` → `Evidence (4 ảnh + video)` → `SQLite DB & Web UI`.

## 2. Model Integration (4/4 Checkpoints Production — Đã xác minh Forward Hook)
- **YOLO-A (`models/yoloA/best.pt`, `2,594,878` params, CBAM Layer 17 `(1,64,80,80)`):** `COMPLETE` — `{0: bus, 1: car, 2: motorbike, 3: truck}`, Val `mAP@50 = 0.6593` (`motorbike 98.5%`, `car 81.9%`).
- **YOLO-B V2 (`models/yoloB/best.pt`, `2,594,683` params, CBAM Layer 17):** `COMPLETE` — `{0: green, 1: red, 2: yellow}`, Val `mAP@50 = 0.9526`, `roi_imgsz = 480`, confirmed ROI lamp verification, 3-state accuracy **`99.34%`**, `0` flicker trên `Download.mp4`.
- **YOLO-C (`models/yoloC/best.pt`, `2,594,293` params, CBAM Layer 17):** `COMPLETE` — `{0: license_plate}`, Val `mAP@50 = 0.9948`, chạy **on-demand duy nhất cho xe đã xác nhận vi phạm** (không chạy lặp mọi frame).
- **YOLO-D (`models/yoloD/best.pt`, `2,847,061` params, YOLO11n-Seg + CBAM Layer 17):** `PARTIAL` — `{0: stop_line}`, Box `mAP@50 = 0.8249` / Mask `mAP@50-95 = 0.2783`; chạy trong `AutoGeometry` qua cổng kiểm duyệt hình học và tự động fallback OpenCV/Hough khi confidence thấp (ablation 7/7 video xác nhận OpenCV/Hough đang là nguồn quyết định chính).

## 3. Pipeline Synchronization
- Đồng bộ `frame_index`, `source_timestamp_seconds`, `track_id`, tọa độ bbox gốc/resized, trạng thái đèn tại chính frame crossing (`crossing_signal_state`), và overlay video tiếng Việt 3 màu (`Đèn đỏ` / `Đèn vàng` / `Đèn xanh`) theo từng frame, không rò rỉ `latest_state` toàn cục.

## 4. AutoGeometry Status (`COMPLETE` với cơ chế an toàn `NEEDS_GEOMETRY_REVIEW`)
- `3/6` video dương tính (`398, 410, 428`) đạt **`AUTO_CONFIRMED`** (1 vi phạm thật/video, đủ chứng cứ).
- `3/6` video dương tính (`388, 420, cctv_6s_h264.mp4`) chủ động dừng an toàn ở **`NEEDS_GEOMETRY_REVIEW`** do clip ngắn 4–6s thiếu quỹ đạo độc lập hoặc có 3–4 cụm đèn cạnh tranh; khi xác nhận vùng qua `Camera giao thông` (`MANUALLY_CONFIRMED`), hệ thống bắt đúng vi phạm.
- Video âm tính `Download.mp4`: **`0` False Positive**.

## 5. ViolationEngine Status (`COMPLETE`)
- **8/8 kịch bản vi phạm bắt buộc PASS (`all_8_passed: true`):** đi khi đèn xanh (`0`), dừng trước vạch khi đỏ (`0`), vượt vạch khi đỏ (`1`), vượt xanh rồi chuyển đỏ (`0`), làn đối diện (`0`), ngoài Enforcement Corridor (`0`), đèn `UNKNOWN` (`0`), nhiều xe cùng khung hình chỉ bắt đúng xe vi phạm (`track_id = 1`).
- Không ghi trùng sự kiện, không xác nhận từ 1 frame đơn lẻ, không suy luận trạng thái đèn cũ sau chuyển pha.

## 6. OCR Status (`COMPLETE` trên ảnh rõ; cỡ mẫu GT nhỏ)
- Trên 5 ảnh biển số đọc được độc lập ngoài tập train + 4 ảnh mờ/âm tính (`pad=0%`, `PSM 6/7/11`, `load_system_dawg=0`, `load_freq_dawg=0`): **4/5 (`80.0%`) Plate Exact Match**, **42/43 (`97.7%`) Character Accuracy**, **0/5 & 0/4 (`0.0%`) False Acceptance**.
- Trên CCTV độ phân giải thấp (`398, 410, 428`, biển `< 30px` hoặc `TẬP LÁI`), trả `UNKNOWN` an toàn, không đoán sai.

## 7. Evidence & Database Status (`COMPLETE`)
- **SQLite (`data/traffic_evidence.db`):** 4 bảng đầy đủ (`violations`, `camera_zones`, `admin_accounts`, `sqlite_sequence`).
- **Xác minh trực tiếp qua HTTP `POST /api/upload` trên video `398` (job `e85d6de19fb84caea3a2583085d449dd`) + đọc lại bằng `cv2.imread`:**
  - `original_frame_000070_track_5.jpg`: `192,735 bytes` → `(720, 1280, 3)` **OK**
  - `PUBLIC-UPLOAD_journey_3_frame_70_0edd7674.jpg` (annotated): `213,328 bytes` → `(720, 1280, 3)` **OK**
  - `PUBLIC-UPLOAD_journey_3_frame_70_0edd7674_vehicle.jpg`: `19,673 bytes` → `(222, 285, 3)` **OK**
  - `PUBLIC-UPLOAD_journey_3_frame_70_0edd7674_plate.jpg`: `1,752 bytes` → `(38, 75, 3)` **OK**
  - Video đầu ra `...1795532625398..._result.mp4`: `635,384 bytes`, `1280×720`, **`146/146` frames hợp lệ**.

## 8. UI / Admin & Live Chrome Acceptance (`COMPLETE` cho RBAC/Public/API; `PARTIAL` cho file picker trong Chrome MCP)
- **Kiểm thử trực tiếp trên Chrome (`http://192.168.1.16:5000`):**
  - **RBAC `/admin#nhan-dien-ai` (chưa đăng nhập):** `302` redirect sang `/?admin_login=required#nhan-dien-ai`, ẩn toàn bộ điều khiển Admin, tự mở modal `"Xác thực cán bộ nghiệp vụ"` (**PASS**).
  - **Backend RBAC:** `GET /api/admin/violations` → `403`, `GET /api/camera-zones/CAM-01` → `403`, `GET /api/jobs/<other_session_job>` → `403`, `GET /api/admin/violations/INVALID_ID` → `404 application/json` (**PASS**).
  - **Giao diện công khai (`/`):** không có debug text (`Pipeline:`, `AutoGeometry`, `Journey ?`) hay raw JSON; bảng kết quả tab `Nhận diện AI` đúng **5 cột** (`STT | Thời gian | Phương tiện | Biển số | Chứng cứ`); tab `Tra cứu` trả `200` sạch; **0 lỗi JS runtime, 0 lỗi HTTP 500**.
  - *Ghi chú giới hạn công cụ Chrome MCP:* lệnh `upload_file` của Chrome DevTools MCP bị chặn quyền đọc đường dẫn ngoài workspace roots của MCP, nên luồng upload tệp thực tế đã được kiểm chứng trực tiếp qua HTTP `POST /api/upload` vào chính Flask server đang chạy.

## 9. Performance (Thực đo trên CPU)
- **Môi trường Production (`.venv`):** Python `3.11.9`, PyTorch `2.15.0+cpu`, Ultralytics `8.4.208`, OpenCV `5.0.0`, Intel 8-core CPU, 16.96 GB RAM *(máy có GPU rời GTX 1650 4 GB nhưng giữ `.venv` CPU-only ổn định, không sửa dependency)*.
- **Load cả 4 model:** `0.255s`.
- **Standalone inference latency (`640×640`, CPU):** YOLO-A `47.6–96.9 ms`, YOLO-B `46.3–54.4 ms`, YOLO-C `44.0–52.8 ms` (on-demand), YOLO-D `58.6–75.5 ms`.
- **Pipeline processing FPS (full video CPU, không phải realtime FPS):** `2.44 – 5.23 FPS` trên 7 video thực tế.

## 10. E2E & Regression Summary
- **Regression toàn hệ thống (`scripts/run_regression.py`):** **`346/346 PASS`**, `Failed: 0`, `Errors: 0`, `ACTUAL_EXIT_CODE: 0`.

## 11. Remaining Limitations (Ghi nhận trung thực)
1. Dataset ảnh huấn luyện (`train/val/test`) nằm trên Google Colab/Drive, không lưu cục bộ.
2. YOLO-A có mất cân bằng lớp `bus/truck` vs `car/motorbike` (`mAP@50 = 0.6593`).
3. YOLO-D chưa vượt được OpenCV/Hough trên CCTV thật (`0/7` video đổi kết quả), giữ ở vai trò hỗ trợ có fallback.
4. Cỡ mẫu OCR có Ground Truth thủ công nhỏ (`N = 5` biển đọc được + `4` ảnh âm tính).
5. Tốc độ CPU-only đạt `2.44–5.23 FPS` (xử lý offline/upload tốt, chưa phải 30 FPS realtime).

## 12. Instructions to Run the Application (Demo Ready)
```powershell
cd "d:\ADMIN\Documents\Nhận dạng biển số xe vi phạm vượt đèn đỏ"
.\.venv\Scripts\python.exe app.py
```
- Truy cập giao diện công khai: `http://127.0.0.1:5000` (hoặc LAN `http://192.168.1.16:5000`) — *(hiện server Flask đang chạy sẵn trên cổng `5000`)*.
- Truy cập trang cán bộ quản trị: `http://127.0.0.1:5000/admin` (đăng nhập bằng tài khoản `admin_local`).
- Chạy kiểm thử hồi quy: `.\.venv\Scripts\python.exe scripts\run_regression.py`.

## 13. Demo Readiness
**SẴN SÀNG DEMO NGAY (`COMPLETE FOR DEMO`)** với video dương tính chuẩn `datasets/test_videos/1795532625398_...mp4`, `410`, `428` (tự động bắt vi phạm + xuất đủ 4 ảnh bằng chứng + bảng 5 cột sạch), video âm tính `Download.mp4` (`0` báo sai + minh họa 3 trạng thái `Đèn xanh → Đèn vàng → Đèn đỏ`), và phân quyền Admin/Customer hoàn chỉnh.
