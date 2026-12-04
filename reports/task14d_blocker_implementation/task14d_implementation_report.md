# TASK 14D — IMPLEMENTATION CLOSURE REPORT
## FIXING PRODUCT BLOCKERS: AUTOGEOMETRY, VIOLATION DETECTION, PLATE CROP/OCR & WEB UI

- **Ngày hoàn tất:** `2026-11-24`
- **Phương châm triển khai:** `BUILD FIRST → VERIFY AFTER` (sửa trực tiếp nguyên nhân gốc trong mã nguồn, nối vào runtime thực tế, kiểm chứng trên đủ **7 video CCTV thật** trong `datasets/test_videos/`).
- **Backup & khôi phục:** `.codex_backups/task14d_before/` (`4/4` tệp sửa khớp SHA-256 baseline).

---

## 1. TỔNG QUAN SỰ KHÁC BIỆT TRƯỚC VÀ SAU TASK 14D (BEFORE → AFTER)

| Hạng mục chức năng | Trước Task 14D (sau 14A/14B/14C) | Sau Task 14D (đã kiểm chứng trên 7 video thật) | Đánh giá |
| :--- | :--- | :--- | :---: |
| **Geometry artifacts (JSON + overlay MP4 + evidence frames)** | Chỉ có **2/7 video** (`cctv_6s_h264`, `Download.mp4`) | **7/7 video** đều có đủ `*_geometry.json`, `*_geometry_overlay.mp4` và **8 ảnh evidence/video** (`56` ảnh tổng) | **`PASS`** |
| **Phát hiện đèn tín hiệu AutoGeometry (gồm đèn treo ngang)** | 3/7 video bị **`unknown (0.000)`** (`Download.mp4`, `388`, `410`) do YOLO-B không bắt đèn ngang / ảnh pillarbox | **7/7 video phát hiện đúng cụm đèn thật (`0.966–0.999`)**: `Download.mp4` (`0.000 → 0.979`), `388` (`0.000 → 0.994`), `410` (`0.000 → validated 0.992`) | **`PASS`** |
| **Tự xác nhận thành phần AutoGeometry** | 2/7 video có signal `validated`, 1/7 có lane/dir `validated` | `410` đạt `signal_roi=validated (0.992)`, `Download.mp4` giữ `lane=validated (0.979)` + `dir=up (validated)` + `signal=estimated (0.979)`; `420`/`428` lên `lane=candidate`; 7/7 vẫn fail-closed `NEEDS_CONFIRMATION` khi thiếu stop-line/corridor đủ điều kiện (không ép `AUTO_CONFIRMED`) | **`PARTIAL`** |
| **Phát hiện vi phạm vượt đèn đỏ trên 6 video dương tính** | **4/6 video** (`388` Lexus trắng và `398` Kia Carnival trắng bị bỏ sót `0` sự kiện) | **6/6 video dương tính đều phát hiện đúng xe vượt đèn đỏ (`388: 0→1`, `398: 0→1`, `410: 1`, `420: 1`, `428: 1`, `cctv_6s: 1`)**, **0 vi phạm giả** trên xe đỗ, xe ngược chiều, xe cắt ngang và `Download.mp4` (`0/0`) | **`PASS`** |
| **Loại bỏ crop nhầm biển phụ (`TẬP LÁI` trên `410`)** | YOLO-C crop nhầm biển phụ xanh `TẬP LÁI` (`65x40 px`) hiển thị ngay trên ảnh vi phạm | **Đã loại bỏ hoàn toàn `TẬP LÁI`** (phân tích HSV lõi không padding phát hiện `60.4%` sắc xanh-lục lam tại cản dưới → chặn hoàn toàn, không hiển thị inset `TẬP LÁI`) | **`PASS`** |
| **Plate Crop, Best-Frame & Multi-Frame OCR** | `TrackCropBuffer=5`, OCR 2 crop, `plate_bbox=null`, chưa chia 2 dòng, `0/4` biển đọc được | Nâng `TrackCropBuffer=8`, đánh giá tới 6 vehicle crops / 4 plate crops, thêm 2-line horizontal split + bỏ phiếu đa khung hình, ghi đủ `plate_bbox` (5/5 bản ghi có biển thật); **trung thực:** trên 6 video CCTV mờ nén tầm xa vẫn trả `UNKNOWN` (`0/6` tự động chốt biển) vì độ phân giải vật lý crop chỉ `49–75 px` mờ nhòe | **`PARTIAL`** |
| **Evidence Persistence & Reload** | 4/4 gói bằng chứng thật hoạt động tốt | **6/6 gói bằng chứng thật** (`healthy=True`, phục hồi 100% sau reload SQLite, `23/23` ảnh JPEG thật trả HTTP `200` và giải mã OpenCV sạch) | **`PASS`** |
| **Web UI & Admin/RBAC** | SSR/HTTP/RBAC đạt trên 4 gói; Chrome sống `NOT VERIFIED` | SSR/HTTP/RBAC đạt trên **6 gói thật (`23/23` ảnh `200 OK`)**, Guest bị chặn (`302` `/admin`, `403` mọi API Admin & `/results/...`); **tương tác Chrome sống vẫn `NOT VERIFIED`** do host chưa bật Chrome remote debugging (`ENOENT DevToolsActivePort`) — đã tạo hướng dẫn kiểm tra thủ công 5 bước | **`PARTIAL`** (UI) / **`PASS`** (RBAC) |
| **Bảo toàn kiến trúc & Regression** | `295/295 PASS` | **`299/299 PASS`** (`21.148s`), `24/24` tệp bảo vệ nguyên vẹn SHA-256 (toàn bộ 13 checkpoint YOLO, `data/traffic_evidence.db`, `plate_validator.py`, `violation_record_service.py`, `templates/index.html`) | **`PASS`** |

---

## 2. NGUYÊN NHÂN GỐC & GIẢI PHÁP ĐÃ XÂY DỰNG CHO TỪNG BLOCKER

### 2.1. Blocker A — AutoGeometry & 7-Video Artifacts (`source/media_analysis.py`, `app.py`)
- **Nguyên nhân gốc đã truy vết:**
  1. `estimate_upload_context()` chỉ chạy YOLO-B ở độ phân giải toàn khung `imgsz=640`, khiến cụm đèn giao thông tầm xa trên video `1280x720` có viền đen pillarbox (`126–146 px`) và đặc biệt **đèn treo ngang (horizontal gantry)** trên `Download.mp4`, `388`, `410` bị YOLO-B (huấn luyện trên đèn dọc) bỏ sót hoàn toàn (`0.000`).
  2. `write_geometry_artifacts()` chưa có cơ chế bảo đảm tối thiểu 3 ảnh evidence đại diện khi `context.evidence_frames` rỗng, và chưa chạy cho 5 video Đắk Lắk.
  3. **Lỗi tích hợp nghiêm trọng phát hiện thêm ở `confirm_media_context()` (`source/media_analysis.py:3964`):** Khi Admin xác nhận `lane_roi` + `stop_line`, hàm này đã xóa `target_corridors=()` nhưng lại **giữ nguyên `corridor_directions=context.corridor_directions`** từ AutoGeometry chưa xác nhận, khiến `build_spatial_model_from_upload_context()` dùng nhầm hành lang ứng viên cũ thay vì `lane_roi` Admin vừa xác nhận (đây chính là lý do `1795532625428` bị mất sự kiện khi AutoGeometry mới sinh ra candidate corridor!).
- **Giải pháp đã triển khai:**
  - Xây dựng `_detect_active_content_bbox(frame)` tự cắt viền đen pillarbox (chỉ áp dụng khi viền đen `>= 12 px`).
  - Xây dựng `_detect_signals_multiscale_and_horizontal()` chạy thêm pha crop nửa trên độ phân giải cao (`imgsz=960`) và pha **xoay 90° theo chiều kim đồng hồ** (biến đèn treo ngang thành đèn dọc cho YOLO-B nhận diện với độ tin cậy `0.71–0.84` rồi ánh xạ tọa độ ngược chính xác về khung gốc, chỉ giữ box thực sự nằm ngang `w > 1.15*h`, `conf >= 0.45`, gom bằng `class_aware_nms`), bảo toàn tương thích 100% với mock unit tests.
  - Bổ sung xoay 90° tương tự vào `app.py:detect_signals_on_confirmed_roi()` cho ROI đèn ngang.
  - Sửa `write_geometry_artifacts()` luôn xuất đủ `*_geometry.json` (kèm `component_summary` & `decision_summary`), `*_geometry_overlay.mp4`, và tối thiểu 3 ảnh `geometry_evidence_frame_*.jpg`.
  - Sửa `confirm_media_context()` đặt `corridor_directions=()` khi Admin đã xác nhận hình học.

### 2.2. Blocker B — ViolationEngine Missed Detections (`source/vehicle_zones.py`, `source/violation_engine.py`, `app.py`)
- **Nguyên nhân gốc đã truy vết trên từng video bị bỏ sót:**
  1. **`1795532625388` (Lexus trắng vượt đèn đỏ ở frame 16):**
     - Ở đúng frame `f=15..16` (lúc xe vượt `y=628`), YOLO-B trong ROI cột đèn dọc trả đồng thời `green_light (0.28)` và `red_light (0.27)` do phản xạ/bộ đếm số dưới đèn đỏ → `detect_signal_state()` thấy 2 màu cùng `>= 0.25` nên trả `unknown` suốt 3 frame (`f=15..17`), làm mất trạng thái `RED` đúng lúc xe cắt vạch!
     - Đồng thời ở `f=5..8`, xe tiến chéo lên-phải theo phối cảnh (`dy=-25, dx=+28`) bị `VehicleZoneFilter._infer_direction()` gắn nhầm `cross_traffic` và gọi `forget_track(1)`.
  2. **`1795532625398` (Kia Carnival trắng vượt đèn đỏ ở frame 76):**
     - Xe MPV khổ rộng (`bw = 262–284 px`) đi hơi lệch trái sát mép trái của `lane_roi` (`x=490`) và đầu trái vạch dừng (`x1=500`). Nửa thân phải (`x=490..623`) đã nằm trọn trong làn và bánh phải lăn qua vạch dừng dưới đèn ĐỎ liên tục (`145/146` frame), nhưng tâm đáy `cx=488` chỉ nằm ngoài mép trái `12 px` (`projection = -0.024`) nên bị `evaluate_bbox_in_roi()` loại cho tới tận `f=79` (khi xe đã qua vạch `11 px`) và bị `ViolationEngine` chặn ở ngưỡng cứng `projection >= 0`.
- **Giải pháp đã triển khai (không đánh đổi false positive):**
  - `app.py:detect_signals_on_confirmed_roi()`: khi detector thật phát ra cặp tín hiệu cạnh tranh yếu (`max_conf < 0.45`, chênh `<= 0.08`) trên cùng 1 frame ROI đã xác nhận, kiểm tra tỷ lệ pixel đèn sáng thực tế theo không gian màu HSV trong từng box để chọn đúng bóng đang phát sáng (tỷ lệ sáng `>= 4%` và gấp `>= 2x` màu còn lại); không bao giờ tự suy diễn khi không có bóng sáng.
  - `source/vehicle_zones.py:VehicleZoneFilter._infer_direction()`: khi đã biết `allowed_direction` (`up`/`down`), xe tiến rõ rệt theo hướng cho phép (`|dy| >= min_dy`) chỉ bị xếp `cross_traffic` khi thành phần vuông góc trội mạnh (`|dx| >= 1.75 * |dy|`), tránh xóa nhầm xe tiến chéo theo phối cảnh trong khi vẫn loại 100% xe cắt ngang thật (`420`).
  - `source/vehicle_zones.py:evaluate_bbox_in_roi()`: chấp nhận xe khổ lớn (`bw >= 180 px`, `overlap >= 32%`) có một điểm tiếp xúc bánh xe trong (`25%` hoặc `75%` chiều rộng đáy) nằm chặt trong polygon làn — bảo toàn tuyệt đối việc từ chối xe làn kế cận (`bw=150, overlap=30%` vẫn bị từ chối trong `test_vehicle_tracking.py`).
  - `source/violation_engine.py:ViolationEngine.evaluate()`: cho phép xe khổ rộng (`bw >= 120 px`) có `crossing_projection` trong biên hẹp `[-0.05, 1.05]` nếu điểm bánh xe trong (`25%`/`75%`) chiếu chặt lên đoạn `[0, 1]` của vạch dừng và vẫn vượt qua cổng Zone 3 `post_line_violation_region`.

### 2.3. Blocker C — Plate Crop, Auxiliary Sign Rejection & Multi-Frame OCR (`app.py`)
- **Nguyên nhân gốc đã truy vết:**
  1. `detect_plate_crop_with_bbox()` trước đây chỉ chọn 1 box `conf` cao nhất của YOLO-C và bỏ qua kiểm tra biển phụ màu xanh-lục lam (`TẬP LÁI` trên `1795532625410` có `conf=0.43`, `rel_y=0.83`, và lõi chưa padding có tới **`60.4%` pixel xanh-lục lam `H ∈ [80, 138], S >= 60`**!).
  2. `TrackCropBuffer` chỉ giữ `5` crop, `resolve_violation_plate_from_crops` chỉ thử `2` plate crop, chưa có bỏ phiếu đồng thuận đa khung hình, chưa chia 2 dòng cho biển vuông Việt Nam (`h/w > 0.45`), và `plate_bbox` không được ghi khi best crop đến từ frame trước frame xác nhận.
- **Giải pháp đã triển khai:**
  - Xây dựng `_is_auxiliary_blue_placard()` đánh giá trên **lõi không padding** của box YOLO-C (`H ∈ [80, 138], S >= 60, V >= 40, ratio >= 0.30, conf < 0.65, rel_y >= 0.76`) để loại bỏ chính xác biển phụ `TẬP LÁI` mà không ảnh hưởng biển trắng/vàng hay biển công vụ độ tin cậy cao.
  - Xây dựng `_locate_white_plate_above_placard()` dùng black-hat tìm cụm nét chữ tối trên nền sáng ngay phía trên cản sau khi một biển phụ bị loại (chỉ chấp nhận khi thỏa đầy đủ kích thước, độ tương phản và tỷ lệ trắng — nếu vùng cốp trên frame đó quá mờ/nhòe thì chấp nhận trả `None` thay vì hiển thị crop rác).
  - Nâng `TrackCropBuffer(max_crops_per_track=8)` và `resolve_violation_plate_from_crops(max_vehicle_crops=6, max_ocr_plate_crops=4)` kèm bỏ phiếu đa khung hình theo từng `track_id`/`journey_id`, bổ sung biến thể unsharp nhẹ cho crop nhỏ và **chia 2 dòng ngang (`PSM 7` dòng trên + dòng dưới)** cho biển vuông qua đúng `validate_vietnamese_plate()`, đồng thời lưu đầy đủ `plate_bbox` vào metadata (mà chỉ vẽ box vàng trên khung hiện tại khi `best_crop_frame == frame_index`).
- **Kết quả trung thực trên dữ liệu CCTV thật:**
  - **Đã diệt sạch lỗi crop nhầm `TẬP LÁI` trên `1795532625410`** (kiểm tra trực quan `annotated_frame.jpg`: không còn hiển thị inset xanh `TẬP LÁI`).
  - **5/5 bản ghi còn lại** (`388`: `63x23`, `398`: `75x38`, `420`: `67x28`, `428`: `49x36`, `cctv_6s`: `10x9`) đều crop đúng vùng biển số thật và ghi đủ tọa độ `plate_bbox`.
  - **Giới hạn chưa giải quyết được bằng Tesseract (nêu rõ trung thực):** Trên cả 6 video CCTV thực địa, OCR vẫn trả **`UNKNOWN`** (`0/6` tự động chốt biển). Nguyên nhân vật lý đã kiểm chứng trực quan: video 720p pillarbox tầm xa nén H.264 làm kích thước biển số thật chỉ còn rộng `49–75 px`, các nét số bị nhòe dính vào nhau đến mức Tesseract cổ điển chỉ nhận ra một vài ký tự rời (`TST`, `3328`, `3`, `AL`) và bị `plate_validator` từ chối an toàn để không bịa biển số sai. Để đọc tự động biển số CCTV mờ `<75 px` cần mô hình OCR học sâu chuyên biệt (như PaddleOCR/PARSeq/CRNN) ở giai đoạn sau khóa luận.

### 2.4. Blocker D — Web UI & RBAC
- Đã kiểm chứng toàn bộ luồng Flask SSR, phân quyền RBAC Guest/Admin và phục vụ **23/23 ảnh JPEG thật (`HTTP 200`, giải mã OpenCV sạch)** từ **6/6 hồ sơ vi phạm thật** của Task 14D (`reports/task14d_blocker_implementation/ui_http_6bundles.json`).
- **Trung thực trạng thái trình duyệt:** Môi trường tự động không thể kết nối Chrome DevTools (`ENOENT DevToolsActivePort`) nên phần tương tác chuột/render CSS trực tiếp trên Chrome giữ nguyên trạng thái **`NOT VERIFIED`** và đã tạo hướng dẫn kiểm tra thủ công 5 bước ngắn gọn tại `ui_manual_checklist.md`.

---

## 3. DANH SÁCH FILE ĐÃ SỬA & XÁC MINH SHA-256

Chỉ sửa **4 tệp mã nguồn lõi** (cùng 1 tệp test mới `tests/test_task14d_blockers.py`), **0 sửa đổi ngoài dự kiến**, **24/24 tệp bảo vệ nguyên vẹn 100%** (toàn bộ 13 checkpoint `.pt`, `data/traffic_evidence.db`, `source/plate_validator.py`, `source/violation_record_service.py`, `source/camera_config_service.py`, `source/spatial_intelligence.py`, `templates/index.html`):

| File đã sửa | Vai trò trong Task 14D | SHA-256 sau sửa |
| :--- | :--- | :--- |
| `source/media_analysis.py` | Pillarbox active bbox, YOLO-B đa tỷ lệ + xoay 90° bắt đèn ngang, đảm bảo evidence frames trong `write_geometry_artifacts()`, xóa `corridor_directions` cũ trong `confirm_media_context()` | Xem `sha256_verification.txt` |
| `source/vehicle_zones.py` | Chấp nhận xe khổ lớn chạm biên hành lang (`bw >= 180px`, `ov >= 32%`, bánh trong nằm trong làn); bảo vệ xe tiến chéo không bị loại nhầm `cross_traffic` | Xem `sha256_verification.txt` |
| `source/violation_engine.py` | Hỗ trợ xe khổ lớn (`bw >= 120px`) chạm đầu vạch dừng (`projection ∈ [-0.05, 1.05]`) khi bánh xe trong cắt qua đoạn `[0, 1]` | Xem `sha256_verification.txt` |
| `app.py` | Xoay 90° ROI đèn ngang + phân giải xung đột tín hiệu bằng HSV đèn sáng; loại biển phụ `TẬP LÁI` + định vị biển trắng trên cốp sau; nâng `TrackCropBuffer=8`, chia 2 dòng + bỏ phiếu OCR đa khung hình; lưu đầy đủ `plate_bbox` | Xem `sha256_verification.txt` |
| `tests/test_task14d_blockers.py` | 4 kiểm thử mục tiêu cho Blocker A, B, C | Test mới |

- **Focused tests (`test_vehicle_tracking` + `test_task14d_blockers`):** `27/27 PASS`.
- **Final full regression (`unittest discover -s tests -v`):** **`299/299 PASS` (`21.148s`, `FINAL_REGRESSION_EXIT=0`)**.
- **Production DB `data/traffic_evidence.db`:** Bất biến 100% (`c47072a2f0a9994d6aa2807944dc9ed4779773c6cae542e3e32f13a2f906bba7`).

---

## 4. HƯỚNG DẪN ROLLBACK NHANH (NẾU CẦN KHÔI PHỤC VỀ TRƯỚC TASK 14D)

Mọi tệp gốc trước khi sửa Task 14D đã được sao lưu nguyên vẹn tại `.codex_backups/task14d_before/` (đã xác minh `4/4 BACKUP_MATCH=True`):

```powershell
Copy-Item ".codex_backups\task14d_before\app.py" "app.py" -Force
Copy-Item ".codex_backups\task14d_before\media_analysis.py" "source\media_analysis.py" -Force
Copy-Item ".codex_backups\task14d_before\vehicle_zones.py" "source\vehicle_zones.py" -Force
Copy-Item ".codex_backups\task14d_before\violation_engine.py" "source\violation_engine.py" -Force
Remove-Item "tests\test_task14d_blockers.py" -ErrorAction SilentlyContinue
```
