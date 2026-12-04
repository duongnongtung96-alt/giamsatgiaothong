# MASTER TASK 31 – BÁO CÁO NGHIỆM THU TỔNG THỂ ĐỒ ÁN TỐT NGHIỆP (FINAL PROJECT ACCEPTANCE REPORT)
## Hệ thống Giám sát Phương tiện Vượt đèn đỏ & Nhận dạng Biển số xe (Hybrid YOLO11n + CBAM)

- **Ngày nghiệm thu:** 27/11/2026
- **Phạm vi:** Rà soát toàn bộ mã nguồn, sửa chữa dứt điểm `Monitoring Region` 4 biên, đồng bộ hợp đồng dữ liệu, kiểm chứng 18 tình huống, chạy regression đầy đủ và đối chiếu Đề cương H02.
- **Kết quả Regression cuối cùng:** **354/354 PASS** (`Failed: 0`, `Errors: 0`, `Skipped: 0`, `33.083s`, `ACTUAL_EXIT_CODE: 0`) — log gốc: `reports/task31_final_acceptance/final_test_results.txt`.
- **Kết luận Nghiệm thu (Final Verdict):** **`READY WITH MANUAL GEOMETRY REVIEW`** *(Hệ thống Hybrid YOLO11n + CBAM hoàn thiện, ổn định, an toàn fail-closed, sạch về giao diện và sẵn sàng demo; với các góc camera mới hoặc thiếu vạch dừng rõ nét, Admin cần xác nhận Geometry Review trước khi bật tự động kết luận vi phạm).*

---

## 1. Kiến trúc hệ thống & Bản đồ phụ thuộc mã nguồn (Project Dependency Map)

Hệ thống hợp nhất toàn bộ 3 luồng đầu vào (**Image Upload**, **Video Upload**, **Live Camera**) trên một lõi xử lý chung, loại bỏ hoàn toàn logic trùng lặp:

| Module | Vai trò cốt lõi | Điểm vào / Hợp đồng chính | Trạng thái |
| :--- | :--- | :--- | :--- |
| `app.py` | Flask Web Server, RBAC, Upload/Video/Live routes, `process_traffic_frame`, `process_image`, `process_video`, `draw_image_geometry_overlay` | Gọi thống nhất `DetectionFilter` → `PreTrackByteTracker` → `CrossingGateRegistry` → `ViolationEngine` → `Plate OCR` | `COMPLETE` |
| `source/model_config.py` | Định nghĩa bất biến 4 checkpoint production & class mapping | `models/yoloA..D/best.pt`, `VEHICLE_CLASSES`, `TRAFFIC_LIGHT_V2_CLASSES` | `COMPLETE` |
| `source/detection_types.py` | Chuẩn hóa đối tượng `Detection` (`class_id`, `class_name`, `confidence`, `bbox`, `track_id`, `frame_index`, `timestamp`) | Hợp đồng chung cho mọi detector & tracker | `COMPLETE` |
| `source/media_analysis.py` | `AutoGeometry` video + `estimate_image_geometry` ảnh tĩnh (Approach, Road ROI, **Monitoring Region 4 biên**, Stop-line, Signal Association) | Tách biệt rõ `Approach`, `Physical Lane` (`UNKNOWN` khi ảnh tĩnh), `Movement`, `Monitoring Region` | `COMPLETE` |
| `source/vehicle_zones.py` | `DetectionFilter` (Layer 1 trước ByteTrack), `PreTrackByteTracker`, `VehicleZoneFilter` | Lọc không gian bằng `bottom-center = ((x1+x2)/2, y2)` TRƯỚC khi đưa vào ByteTrack | `COMPLETE` |
| `source/spatial_intelligence.py` | Quản lý mô hình không gian `SpatialModel`, ràng buộc `CorridorBinding`, trạng thái `geometry_confirmed` | Fail-closed: chặn vi phạm khi hình học chưa xác nhận | `COMPLETE` |
| `source/stop_line_geometry.py` | Hình học đoạn thẳng hữu hạn (`segment_param s ∈ [0,1]`), khoảng cách có dấu (`oriented_distance`) | Hỗ trợ mọi hướng (`up/down/left/right`) và vạch dừng nghiêng | `COMPLETE` |
| `source/crossing_gate.py` | `CrossingGate` & `CrossingGateRegistry` cục bộ (pre-line strip → stop-line → post-line strip) | Tra cứu trạng thái đèn **tại chính frame cắt vạch** (`signal_at(crossing_frame)`) | `COMPLETE` |
| `source/violation_engine.py` | `SignalStateSmoother`, `SignalTrack`, `ViolationEngine` + **Event State Machine 7 trạng thái** | `TRACKED → APPROACHING_STOP_LINE → NEAR_STOP_LINE → CROSSED_STOP_LINE → VIOLATION_CONFIRMED / NOT_VIOLATION / NEEDS_REVIEW` | `COMPLETE` |
| `source/track_ledger.py` | `VehicleTrackLedger`: tách box/frame, track ID và hành trình (`journey_id`), hợp nhất ID-switch an toàn (`IoU ≥ 0.50` hoặc motion-predicted có ràng buộc) | Chống trùng lặp sự kiện vi phạm khi mất dấu hoặc đổi track ID | `COMPLETE` |
| `source/plate_validator.py` | Chuẩn hóa & xác thực cú pháp biển số Việt Nam (ô tô & xe máy 1–2 dòng) | Không nhận diện nhầm chữ quảng cáo | `COMPLETE` |
| `source/camera_config_service.py` & `source/violation_record_service.py` | Quản lý cấu hình camera/zone & lưu trữ SQLite + bằng chứng (`data/traffic_evidence.db`) | Safe reload, 4-table SQLite schema nguyên vẹn | `COMPLETE` |
| `templates/index.html` | Giao diện Web Public & Admin (RBAC) | Bảng AI 5 cột tối giản; tab Admin `Hồ sơ vi phạm` đầy đủ | `COMPLETE` |

---

## 2. Xác minh 4 Checkpoint Production Hybrid YOLO11n + CBAM (Bảo toàn 100%)

Kiểm chứng trực tiếp qua PyTorch forward hook trên tensor `(1, 3, 640, 640)` — **không sửa đổi, không thay thế checkpoint, không huấn luyện baseline**:

| Model | File | Size | SHA256 (16 ký tự) | Tham số | Kiến trúc & CBAM Hook | Class Mapping | Val Metric (Colab) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **YOLO-A** | `models/yoloA/best.pt` | 5.23 MB | `576CABAF4DCC3DB5` | 2,594,878 | YOLO11n + **CBAM Layer 17** `(1,64,80,80)` | `{0:bus, 1:car, 2:motorbike, 3:truck}` | `mAP@50=0.6593`, `mAP@50-95=0.4755` |
| **YOLO-B** | `models/yoloB/best.pt` | 5.23 MB | `E1A3490112B73544` | 2,594,683 | YOLO11n + **CBAM Layer 17** `(1,64,80,80)` | `{0:green, 1:red, 2:yellow}` | `mAP@50=0.9526` (`99.34%` 3-state `G→Y→R` trên `Download.mp4`) |
| **YOLO-C** | `models/yoloC/best.pt` | 5.23 MB | `41652FC8A0C83E67` | 2,594,293 | YOLO11n + **CBAM Layer 17** `(1,64,80,80)` | `{0:license_plate}` | `mAP@50=0.9948` |
| **YOLO-D** | `models/yoloD/best.pt` | 5.74 MB | `68575DF006A5D0A6` | 2,847,061 | YOLO11n-seg + **CBAM Layer 17** | `{0:stop_line}` | Box `mAP@50=0.8249`, Mask `mAP@50=0.6865` |

---

## 3. Khắc phục P0 – Monitoring Region 4 Biên & Lọc không gian thống nhất (§III)

### Vấn đề đã phát hiện trước Task 31
Trước Task 31, `process_image()` dùng toàn bộ `road_roi` (kéo dài từ gần đường chân trời `road_top_y ≈ 0.30H`) làm `DetectionFilter`, khiến 2 xe máy ở rất xa phía upstream (`veh 3` tại `y=243.5`, `veh 5` tại `y=204.2` trên ảnh `01_diag_61K10275`) vẫn xuất hiện trong kết quả hiển thị mặc định.

### Giải pháp hệ thống đã triển khai (không hardcode tọa độ)
1. Trong `source/media_analysis.py` (`estimate_image_geometry`): xây dựng thực thể **`monitoring_region` (`MON-1`)** có **4 biên tường minh**:
   - `left_boundary`: biên trái phối cảnh của hướng giám sát (`APPROACH-1`).
   - `right_boundary`: biên phải phối cảnh của hướng giám sát.
   - `upstream_boundary`: giới hạn khoảng cách phía xa (`upstream_boundary_y = max(road_top_y + 0.28*(sl_y - road_top_y), 0.46*H)`), **tuyệt đối không kéo tới chân trời**.
   - `stop_line_boundary`: vạch dừng giao lộ (`sl_y`), kèm dải xác nhận hậu vạch mỏng (`~5% H`, tối thiểu `18px`) để không cắt mất phương tiện đang đè/vượt vạch.
2. Trong `app.py` (`process_image`): tách bạch 5 tầng xử lý:
   `RAW DETECTION` → `ROAD ROI` (chẩn đoán) → **`MONITORING DETECTION` (4 biên)** → `TRACKING/EVENT INPUT` → **`DISPLAY OUTPUT`**.
   `DetectionFilter` chỉ nhận `monitoring_region["polygon"]` thay vì toàn bộ `road_roi`.
3. Trong `app.py` (`process_video` & `process_traffic_frame`): xác nhận `DetectionFilter` chạy **trước** `PreTrackByteTracker.update()` — đối tượng ngoài vùng giám sát không bao giờ đi vào ByteTrack.

### Truy vết từng phương tiện trên ảnh kiểm chứng `01_diag_61K10275` (`858×611`, `up_y=296`, `stop_line=[146,569,725,569]`)

| ID | Lớp (YOLO-A) | Conf | Contact Point `(cx, y2)` | In Road ROI | In Monitoring Region | Quyết định | Lý do loại trừ |
| :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `veh 0` | `car` (ô tô bạc `61K-102.75`) | 0.927 | `(442.0, 513.4)` | Có | **Có** | `kept_monitoring_region` | — |
| `veh 1` | `truck` (xe tải ngược chiều trái) | 0.890 | `(194.6, 230.5)` | Không | Không | `filtered_outside_road_roi` | `outside_approach_road_roi` |
| `veh 2` | `motorcycle` (xe máy cận cảnh) | 0.868 | `(587.7, 315.4)` | Có | **Có** | `kept_monitoring_region` | — |
| `veh 3` | `motorcycle` (xe máy xa upstream) | 0.829 | `(519.8, 243.5)` | Có | **Không** | `filtered_upstream_far` | `outside_monitoring_region_upstream` |
| `veh 4` | `car` (ô tô rất xa ngược chiều) | 0.650 | `(368.1, 136.5)` | Không | Không | `filtered_outside_road_roi` | `outside_approach_road_roi` |
| `veh 5` | `motorcycle` (xe máy rất xa) | 0.604 | `(551.6, 204.2)` | Có | **Không** | `filtered_upstream_far` | `outside_monitoring_region_upstream` |
| `veh 6` | `truck` (xe tải mép trái) | 0.437 | `(64.2, 378.5)` | Không | Không | `filtered_outside_road_roi` | `outside_approach_road_roi` |
| `veh 7` | `motorcycle` (xe đỗ vỉa hè phải) | 0.398 | `(612.0, 218.9)` | Không | Không | `filtered_outside_road_roi` | `outside_approach_road_roi` |

- **Tổng hợp tầng lọc `01_diag_61K10275`:** `YOLO-A Raw = 8` → `In Road ROI = 4` → **`In Monitoring Region = 2`** → **`Display Output = 2`** (`filtered_out_outside_road = 4`, `filtered_out_upstream_far = 2`).
- **Kiểm chứng ảnh trực quan:**
  - Chế độ mặc định sạch: `reports/task31_final_acceptance/images/01_diag_61K10275_clean_default.png` (chỉ 2 xe trong vùng giám sát, 1 vạch dừng mảnh màu cam, 2 đèn, không nhãn `UNKNOWN` che biển số `61K-102.75`, không `LALAMOVE`).
  - Chế độ Admin Debug: `reports/task31_final_acceptance/images/01_diag_61K10275_admin_debug.png` (hiển thị đủ Road ROI, Monitoring Region 4 biên với đường cắt upstream màu xanh lơ, Stop-line và mũi tên liên kết đèn).

---

## 4. Hợp đồng dữ liệu thống nhất & Đánh giá Hysteresis (§IV)

- **Điểm tiếp xúc (Contact Point):** Dùng thống nhất `bottom-center = ((x1 + x2) / 2, y2)` ở cả `DetectionFilter`, `VehicleZoneFilter`, `CrossingGate` và `ViolationEngine`.
- **Hysteresis (`hysteresis_px = 8` mặc định):**
  - Đã kiểm tra tác động theo độ phân giải: `1.67%` chiều cao ở 480p, `1.11%` ở 720p, `0.74%` ở 1080p.
  - Tham số được cấu hình hóa qua `StopLineConfig.hysteresis_px` (giữ nguyên mặc định `8px` để bảo toàn 100% tương thích ngược với bộ test hiện tại).

---

## 5. Đánh giá YOLO-A (Vehicle Detection + CBAM) (§V)

- Phát hiện ổn định 4 lớp phương tiện Việt Nam (`bus`, `car`, `motorbike`, `truck`), recall cao trên `motorbike` (98.5%) và `car` (81.9%); yếu hơn trên `truck` (53.5%) và `bus` (49.4%) do mất cân bằng dữ liệu huấn luyện gốc trên Colab.
- Kết hợp Layer 1 `DetectionFilter` loại bỏ triệt để phương tiện ngược chiều, vỉa hè và phương tiện quá xa upstream.

---

## 6. Đánh giá ByteTrack & VehicleTrackLedger (§VI)

- `PreTrackByteTracker` chỉ nhận detection đã qua `DetectionFilter`.
- `VehicleTrackLedger` phân biệt rõ detection theo frame, `track_id` và `journey_id`; chỉ hợp nhất ID-switch khi đạt ngưỡng an toàn (`IoU ≥ 0.50` trong `switch_match_gap` hoặc dự đoán vận tốc thỏa mãn toàn bộ ràng buộc hướng/làn/kích thước/biên không mơ hồ). Không bao giờ ghép nhầm hai xe đi song song hoặc nhảy khoảng cách lớn thiếu vận tốc.

---

## 7. Đánh giá Vạch dừng hữu hạn (Finite Stop-line) & CrossingGate (§VII)

- **Stop-line hữu hạn:** Kiểm tra hình chiếu `s ∈ [0, 1]` dọc theo đoạn thẳng `[p1, p2]` (có hỗ trợ nội suy bánh xe `25%–75%` cho xe rộng `≥120px` sát mép vạch). Phương tiện đi ngoài đoạn vạch (`s < 0` hoặc `s > 1`) không bao giờ kích hoạt vượt vạch.
- **Ablation YOLO-D trên 7 video thực tế:** Trên video CCTV độ phân giải thấp, confidence YOLO-D chỉ đạt `0.019–0.076` nên `yolo_d_changed_outcome = False` trên 7/7 video; hệ thống tự động fallback an toàn sang OpenCV/Hough + Geometry Review. Trên ảnh tĩnh rõ nét (`01_diag_61K10275`), kết hợp `yoloD+opencv_hough` khớp chính xác vạch dừng trắng và loại bỏ hoàn toàn vạch mắt võng vàng / vạch người đi bộ.

---

## 8. Đánh giá YOLO-B, SignalStateSmoother & Liên kết Đèn–Hướng (§VIII)

- `models/yoloB/best.pt` (`roi_imgsz=480`) + `SignalStateSmoother(window=5, min_votes=2, max_hold_frames=4)` + `verify_signal_roi_lamp_state` đạt **99.34%** độ chính xác 3 trạng thái `GREEN → YELLOW → RED` trên `Download.mp4`, **0 flicker**, độ trễ chuyển pha 1 frame (~33.4 ms).
- Không dùng trạng thái đèn ở frame cuối video; mọi sự kiện vượt vạch đều tra cứu trạng thái đèn tại chính cửa sổ frame cắt vạch.
- Ảnh tĩnh xác định 1 Approach (`APPROACH-1`), **không tự chia Physical Lane giả theo số đèn** (`lane_geometry_status = UNKNOWN`).

---

## 9. Đánh giá Event State Machine & Chống trùng lặp (§IX)

- Triển khai đầy đủ 7 trạng thái trong `ViolationEngine`:
  `TRACKED` → `APPROACHING_STOP_LINE` → `NEAR_STOP_LINE` → `CROSSED_STOP_LINE` → `VIOLATION_CONFIRMED` / `NOT_VIOLATION` / `NEEDS_REVIEW`.
- Kiểm chứng thực nghiệm 6 kịch bản cốt lõi (`reports/task31_final_acceptance/task31_acceptance_evidence.json`):
  - Vượt khi `RED` → `VIOLATION_CONFIRMED` + chống lặp ở các frame sau: **PASS**.
  - Vượt khi `GREEN` → `NOT_VIOLATION`: **PASS**.
  - Vượt khi `UNKNOWN` → `NEEDS_REVIEW` (fail-closed, không tự kết luận vi phạm): **PASS**.
  - Chuyển pha `GREEN → RED` ngay tại thời điểm cắt vạch → không tự kết luận vi phạm: **PASS**.
  - Đi ngoài đoạn vạch dừng hữu hạn → không kích hoạt vượt vạch: **PASS**.

---

## 10. Đánh giá YOLO-C & Tesseract OCR (§X — Trung thực khoa học)

- **Trạng thái trung thực:** **`PARTIAL` (Mẫu GT nhỏ — chưa đủ cơ sở tuyên bố `COMPLETE` toàn diện)**.
- **Số liệu thực nghiệm đã xác minh:**
  - Trên 5 biển số đọc được (non-train GT: `IMG_02, 05, 06, 07, 09`) + 4 mẫu âm tính: **4/5 (80.0%) Exact Match**, **42/43 (97.7%) Character Accuracy**, **0% False Alarm** (`pad=0%`, `PSM 6/7/11`, dict-off).
  - Biển `61K-102.75` trên `01_diag_61K10275` chỉ có kích thước `41×21 px` (~9px/dòng chữ) — vượt dưới ngưỡng độ phân giải tối thiểu của Tesseract nên trả về `UNKNOWN` (an toàn, không bịa biển số).
  - Bộ lọc `_is_valid_plate_for_vehicle` và `_is_ad_banner_text` loại bỏ **100%** chữ quảng cáo (`LALAMOVE` trên thùng xe tải).

---

## 11. Đánh giá AutoGeometry & Quy trình Admin Geometry Review (§XI)

- Các video/ảnh thiếu bằng chứng hình học hoặc góc camera lệch (`388`, `420`, `cctv_6s_h264.mp4`, `img_02_0eff09e71fd14a`) đều chuyển về trạng thái **`NEEDS_GEOMETRY_REVIEW`** (fail-closed, tuyệt đối không sinh vi phạm sai).
- Khi Admin thực hiện Geometry Review thủ công (đã kiểm chứng trên `420` và `cctv_6s_h264.mp4`), hệ thống xác nhận đúng 1/1 vi phạm.

---

## 12. Đánh giá Luồng Image / Video / Live Camera (§XII)

- **Image Upload:** **VERIFIED (`COMPLETE`)** — đồng bộ 4-boundary `Monitoring Region`, giao diện mặc định sạch, không kết luận vi phạm từ ảnh đơn lẻ (`temporal_evidence=False`).
- **Video Upload:** **VERIFIED (`COMPLETE`)** — 7/7 video chạy E2E ổn định, đồng bộ `DetectionFilter` → `ByteTrack` → `CrossingGate` → `ViolationEngine`.
- **Live Camera (RTSP):** **`NOT VERIFIED`** — mã nguồn `source/live_camera.py` và API đã sẵn sàng và có unit test mock, nhưng **chưa có luồng RTSP camera vật lý thực tế** trong môi trường kiểm thử hiện tại nên không tuyên bố hoàn thiện thực địa.

---

## 13. Đánh giá Evidence & SQLite Persistence (§XIII)

- CSDL `data/traffic_evidence.db` giữ nguyên 4 bảng (`violations`, `sqlite_sequence`, `camera_zones`, `admin_accounts`) với đầy đủ 27 cột truy vết (`crossing_timestamp_seconds`, `confirmation_timestamp_seconds`, `crossing_frame_index`, `confirmation_frame_index`, `evidence_path`, `vehicle_crop_path`, `plate_crop_path`...).
- Trong thực nghiệm E2E 3 video tự động xác nhận (`398`, `410`, `428`), toàn bộ 4/4 ảnh bằng chứng (full frame, vehicle crop, plate crop, annotated) đều đọc ngược hợp lệ bằng `cv2.imread`.

---

## 14. Đánh giá Web UI, RBAC & Kiểm thử Trình duyệt Chrome (§XIV)

- **Live Flask Server:** Đang hoạt động tại `http://127.0.0.1:5000` (trả `204` cho `/favicon.ico`, không lỗi console/network 4xx/5xx trên luồng hợp lệ).
- **UI & RBAC (đã xác minh qua Chrome DevTools):**
  - Giao diện Public chỉ hiển thị tab tra cứu & nhận diện AI với đúng **5 cột** (`STT | Thời gian | Phương tiện | Biển số | Chứng cứ`), không lộ nút `Chi tiết` / `Xem hồ sơ` của Admin.
  - Phân quyền Admin (`Hồ sơ vi phạm`, `Quản lý Camera/Geometry`) được bảo vệ chặt chẽ.
- **Browser File Upload qua Chrome MCP:** **`NOT VERIFIED`** (do giới hạn sandbox đường dẫn cục bộ của công cụ `upload_file` trên Chrome MCP; **không thay thế bằng HTTP API test để ghi PASS**).
  - **Checklist kiểm thử thủ công cho người dùng trên trình duyệt:**
    1. Mở `http://127.0.0.1:5000` trên Chrome.
    2. Chọn ảnh `uploads/3ae23d4d...c40.jpg` tại khung Upload → bấm phân tích → xác nhận ảnh kết quả chỉ hiển thị 2 xe vùng giám sát + 1 vạch dừng cam mảnh + không chữ `LALAMOVE`.
    3. Chọn video `datasets/test_videos/398.mp4` → bấm phân tích → xác nhận bảng kết quả 5 cột hiện đúng 1 sự kiện vi phạm.
    4. Đăng nhập Admin → mở tab `Hồ sơ vi phạm` → kiểm tra đầy đủ ảnh bằng chứng và bộ nút thao tác quản trị.

---

## 15. Đánh giá Hiệu năng & Phần cứng (§XV)

- **Môi trường chạy thực tế:** CPU-only (`PyTorch 2.15.0+cpu`, `.venv` Python 3.11.9; máy có GPU `GTX 1650 4GB` nhưng `.venv` hiện dùng bản CPU).
- **Tốc độ xử lý E2E trên CPU:** `3.73 – 7.25 FPS` trên video thực tế (`398`, `410`, `428`, `Download.mp4`), đáp ứng tốt cho demo upload video và phân tích hậu kiểm; để chạy real-time ≥15–25 FPS trên RTSP cần cài PyTorch CUDA cho GTX 1650.

---

## 16. Ma trận kiểm thử tổng hợp 18 tình huống (§XVI)

| # | Tình huống / Dữ liệu kiểm thử | Loại | Kỳ vọng | Kết quả thực tế | Trạng thái |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Ảnh `01_diag_61K10275` (`858×611`) | Image | Giữ 2 xe vùng giám sát, loại xe máy xa upstream & xe tải trái/phải | `Raw 8 → Road 4 → Mon 2 → Display 2`; loại `veh 3, 5` (upstream) & `veh 1, 4, 6, 7` | **PASS** |
| 2 | Ảnh `img_02_0eff09e71fd14a` (`1043×591`) | Image | Góc nghiêng thiếu stop-line → fail-closed `NEEDS_GEOMETRY_REVIEW` | `sl=None`, `geometry_status=NEEDS_GEOMETRY_REVIEW`, `is_violation_ready=False` | **PASS** |
| 3 | Ảnh `img_03_200261fa832244` (`3840×2160` 4K) | Image | Lọc không gian ổn định trên ảnh 4K, không lỗi bộ nhớ | `Raw 10 → Mon 7 → Display 7`, lọc 3 xe ngoài biên | **PASS** |
| 4 | Video `398.mp4` (dương tính) | Video E2E | Tự động xác nhận 1 vi phạm (`RED`) + 4 ảnh bằng chứng | `AUTO_CONFIRMED`, `1` vi phạm (`T5@f70 red`), 4/4 ảnh đọc được (`4.1 FPS`) | **PASS** |
| 5 | Video `410.mp4` (dương tính) | Video E2E | Tự động xác nhận 1 vi phạm (`RED`) + 4 ảnh bằng chứng | `AUTO_CONFIRMED`, `1` vi phạm (`T2@f70 red`), 4/4 ảnh đọc được | **PASS** |
| 6 | Video `428.mp4` (dương tính) | Video E2E | Tự động xác nhận 1 vi phạm (`RED`) + 4 ảnh bằng chứng | `AUTO_CONFIRMED`, `1` vi phạm (`T1@f13 red`), 4/4 ảnh đọc được | **PASS** |
| 7 | Video `388.mp4` (dương tính, thiếu geometry rõ) | Video E2E | Fail-closed `NEEDS_GEOMETRY_REVIEW`, không đoán mò | `NEEDS_GEOMETRY_REVIEW` (an toàn) | **PASS (Fail-Closed)** |
| 8 | Video `420.mp4` (dương tính) | Video E2E | Fail-closed tự động; xác nhận 1 vi phạm sau Admin Geometry Review | `NEEDS_GEOMETRY_REVIEW` tự động; `1/1` vi phạm sau Review (Task 14G) | **PASS (With Review)** |
| 9 | Video `cctv_6s_h264.mp4` (dương tính) | Video E2E | Fail-closed tự động; xác nhận 1 vi phạm sau Admin Geometry Review | `NEEDS_GEOMETRY_REVIEW` tự động; `1/1` vi phạm sau Review (Task 14G) | **PASS (With Review)** |
| 10 | Video `Download.mp4` (âm tính / 3 pha đèn) | Video E2E | `0` False Positive; nhận diện đúng `G→Y→R` | `0` FP (`7.25 FPS`), `99.34%` 3-state accuracy, `0` flicker | **PASS** |
| 11 | Vượt vạch khi `RED` + chống trùng lặp | Event Logic | Xác nhận đúng 1 lần (`VIOLATION_CONFIRMED`), frame sau bỏ qua | `first=True`, `dup_suppressed=True`, state=`VIOLATION_CONFIRMED` | **PASS** |
| 12 | Vượt vạch khi `GREEN` | Event Logic | Không vi phạm (`NOT_VIOLATION`) | `violation=False`, state=`NOT_VIOLATION` | **PASS** |
| 13 | Vượt vạch khi `UNKNOWN` | Event Logic | Không tự kết luận vi phạm (`NEEDS_REVIEW`) | `violation=False`, state=`NEEDS_REVIEW` | **PASS** |
| 14 | Vượt vạch ngay chuyển pha `GREEN→RED` | Event Logic | Fail-closed, không tự kết luận vi phạm | `violation=False` | **PASS** |
| 15 | Đi ngoài đoạn vạch dừng hữu hạn (`s > 1`) | Geometry | Không kích hoạt vượt vạch | `violation=False` | **PASS** |
| 16 | Chống ghép nhầm / ID-switch an toàn | Tracking | Không ghép nhầm bước nhảy IoU thấp; ghép đúng khi `IoU ≥ 0.50` | Đã kiểm chứng qua `test_track_ledger.py` & `run_task31_acceptance.py` | **PASS** |
| 17 | Lọc biển quảng cáo (`LALAMOVE`) & OCR GT | Plate/OCR | 0% `LALAMOVE`; 4/5 Exact Match trên mẫu GT đọc được | `0` quảng cáo lọt vào OCR; `4/5` Exact Match (`N=5` nhỏ → `PARTIAL`) | **PASS (PARTIAL)** |
| 18 | Bộ kiểm thử hồi quy toàn hệ thống | Regression | 100% PASS, không lỗi, không skip | **354/354 PASS**, `0` fail, `0` error, `EXIT_CODE=0` | **PASS** |

---

## 17. Bảng trạng thái trung thực theo từng thành phần (Component Status Matrix)

| Thành phần | Trạng thái | Ghi chú minh bạch |
| :--- | :---: | :--- |
| 4 Production Checkpoints (YOLO11n + CBAM) | `COMPLETE` | Xác minh forward hook Layer 17 & SHA256 |
| Monitoring Region 4 biên & Spatial Filtering | `COMPLETE` | Loại triệt để xe xa upstream, ngược chiều, vỉa hè |
| Finite Stop-line & CrossingGate | `COMPLETE` | Đúng hình học đoạn thẳng + tra cứu đèn tại frame cắt vạch |
| YOLO-B + SignalStateSmoother | `COMPLETE` | `99.34%` 3-state accuracy, 0 flicker |
| Event State Machine & Dedup | `COMPLETE` | 7 trạng thái chuẩn + chống lặp |
| Clean Default UI & Admin Debug UI | `COMPLETE` | Đáp ứng đúng yêu cầu tối giản của người dùng |
| SQLite & Evidence Pipeline | `COMPLETE` | 4 bảng nguyên vẹn, đọc ngược ảnh hợp lệ |
| Regression Test Suite | `COMPLETE` | 354/354 PASS (`ACTUAL_EXIT_CODE=0`) |
| Tesseract License Plate OCR | `PARTIAL` | 4/5 Exact Match trên mẫu nhỏ (`N=5`); hạn chế với biển <25px chiều cao |
| AutoGeometry hoàn toàn tự động (Zero-touch) | `PARTIAL` | 3/6 video dương tính tự động xác nhận; 3/6 yêu cầu Admin Geometry Review |
| Live RTSP Camera thực địa | `NOT VERIFIED` | Chưa có luồng RTSP vật lý trong môi trường test |
| Browser File Upload via Chrome MCP | `NOT VERIFIED` | Bị giới hạn sandbox MCP; cần kiểm thử thủ công theo §14 |

---

## 18. Đối chiếu Đề cương Đồ án Tốt nghiệp H02 (3 Chương)

- **Chương 1 – Tổng quan & Cơ sở lý thuyết:** Đã ánh xạ đầy đủ bài toán giám sát vượt đèn đỏ Việt Nam, kiến trúc YOLO11n tích hợp cơ chế chú ý **CBAM** (Channel + Spatial Attention tại Layer 17), thuật toán theo dõi đa đối tượng ByteTrack, hình học vạch dừng hữu hạn và Tesseract OCR.
- **Chương 2 – Phân tích, Thiết kế & Triển khai hệ thống:** Kiến trúc 4 mô hình Hybrid (`YOLO-A/B/C/D`), đường ống 5 tầng lọc không gian với **Monitoring Region 4 biên**, `VehicleTrackLedger`, `CrossingGate`, `ViolationEngine` 7 trạng thái, cơ chế an toàn Fail-Closed (`NEEDS_GEOMETRY_REVIEW`), Web Flask phân quyền Public/Admin và lưu trữ chứng cứ SQLite.
- **Chương 3 – Thực nghiệm, Đánh giá & Kiểm thử:** Có đầy đủ số liệu định lượng trung thực (Val mAP 4 mô hình, `99.34%` độ chính xác đèn 3 trạng thái, ma trận 18 tình huống trên 3 ảnh + 7 video thực tế, phân tích ablation YOLO-D, đánh giá hạn chế OCR và bộ kiểm thử hồi quy **354/354 PASS**).

---

## 19. Rủi ro còn tồn tại & Phạm vi giới hạn

1. **Độ phân giải biển số nhỏ (`< 25px` chiều cao):** Tesseract không đọc được biển 2 dòng quá nhỏ như `61K-102.75` (`41×21 px`), hệ thống trả `UNKNOWN` an toàn.
2. **Góc camera lạ / thiếu vạch dừng rõ nét:** `AutoGeometry` cố tình fail-closed về `NEEDS_GEOMETRY_REVIEW` để tránh phạt nguội sai; đòi hỏi Admin vẽ/xác nhận Geometry một lần cho mỗi camera cố định.
3. **Tốc độ CPU-only (`3.7–7.3 FPS`):** Đủ cho demo video upload, chưa đạt 25 FPS real-time nếu chưa chuyển sang PyTorch CUDA.

---

## 20. Hướng phát triển tiếp theo (Sau nghiệm thu hệ thống Hybrid)

1. Chuyển sang giai đoạn thực nghiệm đối chứng **YOLO11n Baseline (không CBAM)** trên cùng tập dữ liệu Colab để lập bảng so sánh định lượng cho Chương 3.
2. Nâng cấp OCR bằng mô hình nhận dạng chữ chuyên biệt cho biển số nhỏ (CRNN/PaddleOCR hoặc super-resolution) và mở rộng tập kiểm thử GT biển số (≥100 mẫu).
3. Kích hoạt PyTorch CUDA cho GTX 1650 và kiểm thử trực tiếp với luồng RTSP thực tế.

---

## 21. Kết luận Nghiệm thu cuối cùng (Final Acceptance Verdict)

- **Phán quyết:** **`READY WITH MANUAL GEOMETRY REVIEW`**
- Toàn bộ yêu cầu sửa chữa cốt lõi của Master Task 31 (đặc biệt P0 **Monitoring Region 4 biên**, đồng bộ hóa hợp đồng dữ liệu, giao diện mặc định sạch, bộ máy trạng thái sự kiện, bảo toàn 4 checkpoint Hybrid YOLO11n + CBAM và **354/354 regression PASS**) đã hoàn thành, kiểm chứng bằng thực nghiệm và sẵn sàng phục vụ demo đồ án tốt nghiệp.
