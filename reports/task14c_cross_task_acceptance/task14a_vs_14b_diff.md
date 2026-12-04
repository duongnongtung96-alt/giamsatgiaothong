# TASK 14C — CROSS-TASK CODE DIFF & INTEGRATION AUDIT (TASK 14A vs TASK 14B vs TASK 14C)

## 1. Mục tiêu đối chiếu

Kiểm toán toàn bộ các thay đổi mã nguồn xuyên suốt **Task 14A** (AutoGeometry 4 vùng & tích hợp enforcement), **Task 14B** (Visual Violation Annotation, Evidence Persistence & UI), và **Task 14C** (Cross-Task Integration Audit) nhằm bảo đảm:
- Không tồn tại logic trùng lặp hoặc xung đột giữa các task.
- Không có pipeline song song hoặc đường lưu bằng chứng cạnh tranh.
- Không có hồi quy giữa nhánh **Video Upload** (`process_video`) và nhánh **Live Camera** (`_live_camera_processor`).
- Không xâm phạm checkpoint YOLO-A/B/C/D, production DB (`data/traffic_evidence.db`), DB schema, OCR/Validator, hoặc Task 10A/11A.

## 2. Bảng tổng hợp thay đổi mã nguồn theo từng Task

| File | Task 14A (`.codex_backups/task14a_before/` → 14A) | Task 14B (`.codex_backups/task14b_before/` → 14B) | Task 14C (`.codex_backups/task14c_before/` → 14C) | Trạng thái tích hợp |
| :--- | :--- | :--- | :--- | :--- |
| `source/spatial_intelligence.py` | `+433 / -6` dòng (4 vùng `CorridorZoneGeometry`, `build_corridor_zones`, `point_in_post_line_violation_region`, `corridor_id` & `stop_line_id` binding) | Không thay đổi (`0 / 0`, SHA-256 MATCH) | Không thay đổi (`0 / 0`, SHA-256 MATCH) | Ổn định, giữ nguyên từ 14A |
| `source/media_analysis.py` | `+108 / -1` dòng (5 lớp `surface_line_class`, stop-line nằm trong `stop_line_search_region`, metadata `corridor_zones`) | Không thay đổi (`0 / 0`, SHA-256 MATCH) | Không thay đổi (`0 / 0`, SHA-256 MATCH) | Ổn định, giữ nguyên từ 14A |
| `source/violation_engine.py` | `+26 / -2` dòng (Zone 3 polygon gate `post_line_violation_region` trong `ViolationEngine.update()`) | Không thay đổi (`0 / 0`, SHA-256 MATCH) | Không thay đổi (`0 / 0`, SHA-256 MATCH) | Ổn định, giữ nguyên từ 14A |
| `app.py` | `+266 / -21` dòng (tích hợp 4 vùng vào `process_traffic_frame`, `draw_confirmed_violation_annotation`, aspect-balanced padding `detect_signals_on_confirmed_roi`, làm mới spatial context sau `inherit_track`) | `+46 / -28` dòng (chuẩn hóa nhãn `Vượt đèn đỏ`, `Loại: Car/Motorcycle/Bus/Truck`, contact point dot, inset `OCR: ...`, truyền `stop_line_id`/`signal_cluster_id` trong `process_video`) | `+21 / -1` dòng (**Bản vá đồng bộ Live Camera**: `_live_camera_processor` lưu `original_frame_*.jpg` và truyền đầy đủ `corridor_id`, `stop_line_id`, `signal_cluster_id`, `original_frame_path`, `post_line_violation_region`, `plate_bbox`) | **ĐÃ KHẮC PHỤC LỖI TÍCH HỢP** |
| `source/violation_record_service.py` | Không thay đổi (`0 / 0`) | `+45 / -0` dòng (xác minh OpenCV `original_frame_path`, bóc tách `corridor_id`, `stop_line_id`, `signal_cluster_id`, `violation_video_path`, `ocr_confidence` từ JSON metadata — 0 đổi schema DB) | Không thay đổi (`0 / 0`, SHA-256 MATCH) | Ổn định, tương thích ngược hoàn toàn |
| `templates/index.html` | Không thay đổi (`0 / 0`) | `+69 / -9` dòng (cột ảnh `.evidence-thumb`, hành vi `Vượt đèn đỏ`, modal `#violationDetailBody` hiển thị đủ 4 ảnh thật + video + metadata, fix `evidenceUrl()` cho `.mp4`) | Không thay đổi (`0 / 0`, SHA-256 MATCH) | Ổn định |
| `tests/test_task14a_autogeometry_closure.py` | Tạo mới (`13` test cases) | Không thay đổi | Không thay đổi | PASS (`13/13`) |
| `tests/test_task14b_visual_evidence_ui.py` | Chưa có | Tạo mới (`2` test cases) | `+58 / -0` dòng (bổ sung `test_live_camera_processor_evidence_parity`) | PASS (`3/3`) |
| `data/traffic_evidence.db` & `models/**/*.pt` | Không thay đổi | Không thay đổi | Không thay đổi | **100% nguyên vẹn (SHA-256 MATCH)** |

## 3. Kiểm tra trùng lặp logic & pipeline song song

1. **Hàm vẽ khung vi phạm (`draw_confirmed_violation_annotation`):**
   - Toàn bộ dự án chỉ có **01 định nghĩa duy nhất** tại `app.py` và **01 điểm gọi thực thi** trong `process_traffic_frame()` (sau khi `ViolationEngine` xác nhận sự kiện và thực hiện crop/OCR theo nhu cầu).
   - Không còn nhánh vẽ vi phạm cũ chạy song song gây chồng nhãn.
2. **Cơ chế lưu trữ bằng chứng (`ViolationRecordService`):**
   - Cả hai nhánh thực thi thực tế (`process_video()` và `_live_camera_processor()`) đều gọi thống nhất `VIOLATION_RECORD_SERVICE.stage_evidence_bundle(...)` + `record_violation(..., staged_bundle=staged)`.
   - Không có đường ghi DB trực tiếp hoặc thư mục lưu ảnh cạnh tranh.
3. **Quan hệ Spatial Intelligence ↔ ViolationEngine:**
   - Cả Upload (`build_spatial_model_from_media_context`) và Live Camera (`build_spatial_model_from_camera_zone`) đều dùng chung một `UnifiedSpatialModel` và một hàm `process_traffic_frame(...)`.
   - `ViolationEngine.update()` áp dụng cùng một cổng kiểm tra Zone 3 (`post_line_violation_region`) khi corridor có cung cấp đa giác này.

## 4. Lỗi tích hợp thực tế phát hiện trong Task 14C và bản vá đã áp dụng

### Sai lệch phát hiện trước khi vá (`app.py`, hàm `_live_camera_processor`, dòng 3212–3270)
Trong Task 14B, nhánh `process_video()` (Upload) đã được bổ sung lưu `original_frame_*.jpg` và gắn đầy đủ `original_frame_path`, `corridor_id`, `stop_line_id`, `signal_cluster_id`, `post_line_violation_region`, `plate_bbox` vào `raw_metadata`. Tuy nhiên, nhánh `_live_camera_processor()` (Live Camera) **bị bỏ sót**:
- Không lưu `original_frame_{index:06d}_track_{tid}.jpg`, khiến ô *"Ảnh toàn cảnh gốc (Original Frame)"* trong modal Admin bị thiếu đối với sự kiện từ Live Camera.
- Gán cứng `"corridor_id": None` thay vì lấy `event.get("corridor_id")`.
- Thiếu `stop_line_id`, `signal_cluster_id`, `post_line_violation_region`, `plate_bbox`, `plate_confidence`, `crossing_interpolated`, `crossing_gap_frames`, `crossing_timestamp_basis`.

### Bản vá phẫu thuật trong Task 14C (`app.py`, `+21 / -1` dòng)
- Sao lưu trước sửa tại `.codex_backups/task14c_before/app.py`.
- Lưu ảnh gốc `original_frame_{index:06d}_track_{tid}.jpg` ngay cùng thư mục với `staged.evidence_rel`.
- Truyền đầy đủ `original_frame_path`, `corridor_id`, `stop_line_id`, `signal_cluster_id`, `post_line_violation_region`, `plate_bbox`, `plate_confidence` và các cờ crossing vào `raw_metadata` của `record_violation()`.
- Xác minh bằng test mới `test_live_camera_processor_evidence_parity` và toàn bộ **295/295 unit & integration tests PASS** (`24.325s`).

## 5. Vấn đề nhỏ còn tồn tại sau đối chiếu diff
- Trường `plate_bbox` hiện vẫn trả về `null` ở cả 4 bản ghi video thật do sự kiện từ `process_traffic_frame` chỉ đính kèm ảnh `plate_crop` và `plate_confidence` chứ chưa đẩy tọa độ `[x1, y1, x2, y2]` của biển số vào dict `event`. Ảnh `plate_crop.jpg` thực tế vẫn được lưu, giải mã và hiển thị đầy đủ; tuy nhiên việc ghi `plate_bbox` tọa độ pixel cần lưu ý là chưa được điền trong runtime thật (đã ghi nhận tại `unresolved_issues.md`).
