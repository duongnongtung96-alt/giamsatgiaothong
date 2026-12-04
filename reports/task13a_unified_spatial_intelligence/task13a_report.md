# TASK 13A — UNIFIED SPATIAL INTELLIGENCE & SELECTIVE DETECTION PIPELINE

**Ngày thực hiện:** 2026-11-23  
**Phạm vi:** Xây dựng lớp trí tuệ không gian thống nhất (`source/spatial_intelligence.py`), cải thiện lọc phối cảnh/hình dạng chọn lọc (`source/vehicle_zones.py`), tích hợp `UnifiedSpatialModel` và `CorridorEnforcementBinding` vào `source/media_analysis.py` và `app.py`, bổ sung bộ kiểm thử chuyên biệt (`tests/test_task13a_spatial_intelligence.py`) và đánh giá đầy đủ trên 4 video thực tế (đầu/giữa/cuối video) cùng overlay 12 lớp.  
**Trạng thái nghiệm thu:** **PASS (về kiến trúc, tích hợp, cô lập, không false positive, regression 263/263 PASS) / PARTIAL (độ chính xác phân loại từng xe & theo dõi khi che khuất trên 4 video thật ở mức `NOT VERIFIED` do chưa có nhãn ground truth thủ công cho từng ID xe)**.

---

## 1. Kiến trúc Spatial Intelligence thống nhất đã xây dựng

Chi tiết sơ đồ luồng thực tế và bảng trách nhiệm từng module xem tại `architecture_before_after.md`.

### A. Mô hình không gian 4 lớp (`source/spatial_intelligence.py`)
Mọi nguồn video upload (`build_spatial_model_from_upload_context`) và Live Camera Admin (`build_spatial_model_from_camera_zone`) đều sinh một đối tượng `UnifiedSpatialModel` thống nhất với 4 lớp `SpatialRegion` tách biệt (có đủ `geometry`, `source`, `status`, `confidence`, `confirmation_state`, `applicable_source_id`, `associated_corridor_id`, `timestamp`, `config_version`):
1. **`Road ROI` (`road_roi`):** vùng mặt đường tổng thể.
2. **`Enforcement Corridors` (`enforcement_corridors`):** danh sách các hành lang giao thông theo từng luồng/hướng riêng (ví dụ `Download.mp4`: giữ tách biệt `corridor_up_01` [primary] và `corridor_left_01` [crossing]).
3. **`Detection Support Region` (`detection_support_region`):** vùng mở rộng hơn hành lang để giữ xe đang tiến vào biên hoặc xe ở xa cần theo dõi.
4. **`Confirmed Enforcement Region` (`confirmed_enforcement_region`):** chỉ tồn tại khi `AUTO_CONFIRMED` hoặc `ADMIN_CONFIRMED` — luôn là `None` khi chưa xác nhận.

### B. Liên kết quan hệ đối tượng (`CorridorEnforcementBinding`)
Mỗi corridor được liên kết tường minh với `allowed_direction`, `signal_cluster_id`, `stop_line_id` và trạng thái liên kết riêng (`linked` / `partial_overlap` / `ambiguous` / `unlinked_*`):
- Tuyệt đối không dùng đèn hoặc vạch dừng của corridor A cho corridor B (kiểm chứng ở `test_07`).
- `enforcement_ready` chỉ bằng `True` khi corridor đã được xác nhận, hướng hợp lệ, đèn liên kết sạch (không mơ hồ) và vạch dừng liên kết sạch (không phải crosswalk hay candidate).
- Trong `app.py`, `ViolationEngine` chỉ kích hoạt khi cả `GeometryDecision.is_violation_ready` **và** `spatial_model.has_enforcement_ready_corridor` đều đạt `True`.

### C. Nhận diện xe có chọn lọc & phối cảnh (`assess_vehicle_spatial_context`, `DetectionFilter`)
- Đánh giá đa đặc trưng (không dựa vào confidence YOLO đơn lẻ): `bbox`, `box_area_ratio`, `aspect_ratio`, `contact_point (cx, y2)`, tỷ lệ nằm trong `road_roi` / `corridor` / `support_region`, kích thước tương đối theo độ sâu phối cảnh (`expected_min_h(by_norm)`), hướng chuỗi quỹ đạo và lịch sử track.
- Phân loại rõ 10 nhóm đối tượng: `corridor_aligned`, `corridor_edge_valid`, `distant_valid`, `corridor_pending`, `occluded_grace`, `opposing_lane`, `cross_traffic`, `off_road_or_sidewalk`, `noise_box`, `unstable_detection`.
- Trong `source/vehicle_zones.py`: bổ sung chặn nhiễu tỷ lệ cực đoan (`extreme_aspect_noise`, `aspect > 7.5` hoặc `< 0.12`), đồng thời bảo toàn xe máy nhỏ hợp lệ ở xa **bên trong** hành lang đã xác nhận (`rel_h >= 0.030`, `rel_area >= 0.0010`).
- **Quy tắc an toàn giữ xe hợp lệ:** khi chưa có `Confirmed Enforcement Region`, toàn bộ phương tiện hợp lệ vẫn được giữ cho theo dõi (`keep_for_tracking = True`, `0` xe bị loại do ROI chưa xác nhận) nhưng `eligible_for_violation = False`.

### D. YOLO-C / OCR
- Kiểm chứng trực tiếp ở `test_09` và trên 4 video thực tế: `YOLO-C` và `Tesseract OCR` chạy **`0` lần** đối với xe ngược chiều, xe chạy ngang, xe ngoài hành lang hoặc video chưa đủ điều kiện xác nhận.

---

## 2. Kết quả đánh giá trên 4 video thực tế (Đầu + Giữa + Cuối video, Temporary DB)

Nguồn chi tiết: `vehicle_filter_results.csv`, `corridor_association_results.csv`, `signal_association_results.csv`, `stopline_association_results.csv`, `violation_readiness_results.csv`, `four_video_comparison.csv`, `performance_results.csv`.

| Video | Đoạn đánh giá (Frames) | Decision State | Corridors / Enforcement Ready | Raw → Sau Filter | Unique Tracks (Corridor / Opp / Cross / Off-road) | Violations / OCR Calls | ROI+Spatial Overhead (ms/frame) | Tổng ms/frame (FPS) |
|---|---|---|---|---:|---|---:|---:|---:|
| `cctv_6s_h264.mp4` | Đầu+Giữa+Cuối (48) | `NEEDS_CONFIRMATION` | `0 / 0` | `167 → 167` | `5` (`0 / 0 / 0 / 4`) | `0 / 0` | **0.36 ms** | 127.01 ms (7.87) |
| `giao_thong_nga_tu.mp4` | Đầu+Giữa+Cuối (51) | `NEEDS_CONFIRMATION` | `0 / 0` | `599 → 566` | `19` (`2 / 0 / 0 / 16`) | `0 / 0` | **1.09 ms** | 127.12 ms (7.87) |
| `Download.mp4` | Đầu+Giữa+Cuối (60) | `NEEDS_CONFIRMATION` | `2 / 0` (`up_01`, `left_01`) | `868 → 868` | `22` (`21 / 0 / 1 / 0`) | `0 / 0` | **4.23 ms** | 144.58 ms (6.92) |
| `test_traffic.mp4` | Đầu+Giữa+Cuối (25) | `NEEDS_CONFIRMATION` | `0 / 0` | `290 → 290` | `18` (`18 / 0 / 0 / 0`) | `0 / 0` | **1.42 ms** | 161.64 ms (6.19) |

### Quan sát trực quan trên 4 ảnh đối chiếu 12 lớp (`overlay_before_after/*_compare_*.png`)
- **`Download_compare_f235.png`:** Thể hiện rõ 4 lớp (`ROAD ROI`, `DETECTION SUPPORT`, `corridor_up_01`, `corridor_left_01`, `confirmed_region=NONE`), xe SUV/xe máy đúng luồng xanh lá kèm contact dot `(cx, y2)`, xe nhỏ ở xa giữ trạng thái `distant_valid`, xe dừng đèn đỏ ở `corridor_pending` (vàng), xe cắt ngang ở `cross_traffic` (cam), vạch dừng `stopline_01 [candidate]` tím, crosswalk bị loại và `viol_eligible=0`.
- **`giao_thong_nga_tu_compare_f27.png` & `cctv_6s_h264_compare_f50.png`:** Phân tách trực quan rõ xe trên mặt đường chính (`corridor_pending`, vàng) khỏi xe đỗ vỉa hè/bên kia đường (`off_road_or_sidewalk`, xám mờ), giữ nguyên đèn `signal_01 [validated] unlinked_no_corridor` và vạch dừng Hough `candidate`.
- **`d051f8f921b449a6b3e71aa4265c828c_test_traffic_compare_f259.png`:** Đám đông 4K giữ ở `corridor_pending` (không loại xe bừa bãi, không tạo corridor/signal/stop-line giả), `viol_eligible=0`.

---

## 3. Bảng nghiệm thu theo nhóm đối tượng (Mục 10 H1)

Đầy đủ chi tiết tại `object_association_matrix.csv`:
- **PASS (10/11 nhóm):** Xe đúng hành lang, xe đối diện, xe chạy ngang, xe ngoài mặt đường, xe nhỏ ở xa hợp lệ, xe sát biên, detection nhiễu, đèn sai hướng, crosswalk, stop-line candidate — được chứng minh bằng unit/integration seam tests + bằng chứng thực tế trên 4 video.
- **PARTIAL / NOT VERIFIED (1/11 nhóm + Ground Truth):**
  - *Xe bị che khuất:* Đã kiểm chứng logic `occluded_grace` và `edge_grace_frames=3` qua test tự động (`test_06` PASS), nhưng trên 4 video thực tế **chưa có nhãn ground truth từng ID xe bị che khuất** nên ghi nhận trung thực là **PARTIAL / NOT VERIFIED** cho độ chính xác định lượng.
  - *Ground truth phân loại xe & Violation False Negatives trên 4 video thực tế:* **NOT VERIFIED** do bộ 4 video chưa có file ground truth gán nhãn từng phương tiện/từng sự kiện vi phạm (không tự tạo ground truth giả).

---

## 4. Kết quả kiểm thử hồi quy, hiệu năng & SHA-256

- **Full Regression Suite:** **263/263 PASS** (`253` baseline sau Task 12C + `10` test mới trong `tests/test_task13a_spatial_intelligence.py`, `TEST_EXIT=0`, `37.946s`). Log đầy đủ tại `test_results.txt`.
- **Hiệu năng (`performance_results.csv`):** Chi phí xử lý `ROI + DetectionFilter + UnifiedSpatialModel + đánh giá chọn lọc` chỉ tốn **`0.36 – 4.23 ms/frame`** (`< 3%` tổng thời gian frame, phần lớn nằm ở YOLO-A `58.5–81.5 ms` và YOLO-B `62.3–76.6 ms`).
- **SHA-256 Verification (`sha256_verification.txt`):**
  - `43/43` tệp được bảo vệ (checkpoints YOLO-A/B/C/D, production DB `data/traffic_evidence.db`, OCR/Validator, Task 10A/11A, UI `templates/index.html`, toàn bộ tests baseline) **MATCH 100%**.
  - `3/3` tệp được phép sửa: `app.py`, `source/media_analysis.py`, `source/vehicle_zones.py` (backup tại `.codex_backups/task13a_before/` khớp 100%).
  - `2` tệp mới được thêm: `source/spatial_intelligence.py`, `tests/test_task13a_spatial_intelligence.py`.
  - `0` sai lệch ngoài phạm vi.

---

## 5. Danh mục 14 Deliverables tại `reports/task13a_unified_spatial_intelligence/`

1. `task13a_report.md`
2. `architecture_before_after.md`
3. `object_association_matrix.csv`
4. `vehicle_filter_results.csv`
5. `corridor_association_results.csv`
6. `signal_association_results.csv`
7. `stopline_association_results.csv`
8. `violation_readiness_results.csv`
9. `four_video_comparison.csv`
10. `overlay_before_after/` (8 ảnh PNG: 4 ảnh so sánh BEFORE/AFTER + 4 ảnh 12-layer Spatial Intelligence)
11. `performance_results.csv`
12. `test_results.txt`
13. `sha256_verification.txt`
14. `rollback_instructions.md`
