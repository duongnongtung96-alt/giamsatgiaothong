# TASK 13B — SPATIAL FILTERING RUNTIME AUDIT & ENFORCEMENT INTEGRATION

**Ngày thực hiện:** 2026-11-23  
**Câu hỏi trọng tâm đã kiểm toán:** *"Kết quả phân loại spatial của từng Bounding Box có thực sự quyết định việc detection được giữ, tracking, gán corridor và chuyển đến ViolationEngine hay không?"*  
**Trạng thái nghiệm thu:** **PASS (về thực thi Spatial Intelligence trong runtime thật, cô lập `TrackLedger` / `CropBuffer` / `ViolationEngine` / `OCR`, 275/275 tests PASS, 46/46 tệp bảo vệ SHA-256 MATCH) / NOT VERIFIED cho độ chính xác phân loại từng xe theo ground truth trên 4 video thực tế (chưa có file GT gán nhãn thủ công).**

---

## 1. Kết quả kiểm toán trung thực trước khi sửa & thay đổi đã thực hiện

### Phát hiện khi kiểm toán source code sau Task 13A
- Ở Task 13A, `UnifiedSpatialModel` đã được tạo trong `process_video()` nhưng **chưa được truyền vào `process_traffic_frame()`** và `assess_vehicle_spatial_context()` **chưa chạy trong vòng lặp runtime thật** (`process_traffic_frame`, `_live_camera_processor`).
- Do đó trước Task 13B, phân loại `off_road_or_sidewalk` (16 xe máy đỗ vỉa hè trên `giao_thong_nga_tu.mp4`) và `cross_traffic` (`Download.mp4`) mới dừng ở mức chẩn đoán/overlay, chưa trực tiếp chặn các track đó khỏi `TrackLedger` / `TrackCropBuffer`, và Layer 3 (`ViolationEngine`) chưa đối chiếu trực tiếp `CorridorEnforcementBinding` (`signal_roi` & `stop_line`) của từng track.

### Thay đổi thực chất đã triển khai ở Task 13B
1. **`source/spatial_intelligence.py` — Hợp đồng 5 tầng quyết định độc lập (Mục 3 A–E):**
   - Bổ sung trên `VehicleSpatialAssessment`:
     - **Tầng A:** Raw detection từ YOLO-A.
     - **Tầng B (`spatially_eligible`):** loại `noise_box`, `off_road_or_sidewalk`, `unstable_detection`.
     - **Tầng C (`tracking_eligible`):** chỉ giữ `corridor_aligned`, `corridor_edge_valid`, `distant_valid`, `corridor_pending`, `occluded_grace` đi vào `TrackLedger` & `TrackCropBuffer`; chặn thực sự `off_road_or_sidewalk`, `noise_box`, `opposing_lane`, `cross_traffic`.
     - **Tầng D (`enforcement_eligible`):** chỉ bật khi `geometry_confirmed=True`, có `confirmed_enforcement_region`, thuộc corridor `primary`, hướng `same_direction`, và `seen_frames >= 2`.
     - **Tầng E (`violation_eligible`):** chỉ bật khi `enforcement_eligible=True` **và** `CorridorEnforcementBinding` của đúng corridor đó có `enforcement_ready=True`, `signal_association_status=="linked"`, `stop_line_association_status=="linked"`, đồng thời gắn rõ `bound_signal_cluster_id` và `bound_stop_line_id`.
   - Hỗ trợ `lane_roi` dạng hình chữ nhật 4 tọa độ trong `build_spatial_model_from_camera_zone()` (tương thích ngược hoàn toàn với cấu hình Live Camera hiện có).
   - Cập nhật `draw_spatial_intelligence_overlay()` hiển thị trực tiếp cờ runtime `T:Y/N`, `E:Y/N` và bộ đếm 5 tầng (`raw`, `spatial`, `track`, `enf`, `viol_in`) trên thanh HUD.

2. **`app.py` — Thực thi Spatial Intelligence trực tiếp trong `process_traffic_frame()`, `process_video()` và `_live_camera_processor()`:**
   - Thêm tham số `spatial_model: UnifiedSpatialModel | None = None` vào `process_traffic_frame()` và truyền `spatial_model` thật từ cả `process_video()` (upload + camera) và `_live_camera_processor()` (Live Camera Task 10A).
   - Trong mỗi frame của `process_traffic_frame()`:
     - Chạy `assess_vehicle_spatial_context()` trực tiếp trên từng track (sử dụng hướng đa-frame từ `VehicleZoneFilter` hoặc chuỗi quỹ đạo `>= 3` điểm trong `track_history`, không bao giờ suy hướng từ 1 contact point).
     - **Cô lập `TrackLedger` & `TrackCropBuffer`:** track có `tracking_eligible=False` (`off_road_or_sidewalk`, `cross_traffic`, `opposing_lane`, `noise_box`) bị loại khỏi `eligible_tracked_vehicles` trước khi cập nhật `TrackLedger` / `TrackCropBuffer` và bị `violation_engine.forget_track(track_id)`.
     - **Khóa Layer 3 (`ViolationEngine`):** chỉ gọi `ViolationEngine.evaluate()` với `direction_allowed=True` khi `enforcement_eligible=True`, `violation_eligible=True`, `binding.signal_roi == active_signal_roi` và `binding.stop_line_endpoints` khớp corridor; trên frame đầu `corridor_pending` trong corridor đã xác nhận, chỉ cho phép seed vị trí trước vạch với `direction_allowed=False` (`0` vi phạm phát sinh) để bảo toàn chuỗi vượt vạch hợp lệ (`test_10`, `test_evidence_persistence`, `test_phase4b_pipeline`).
     - Xuất đầy đủ số liệu runtime thật trong `frame_metadata["spatial_runtime"]`.

---

## 2. Trả lời trực tiếp 4 câu hỏi trọng tâm theo từng video thực tế (Mục 4)

Toàn bộ số liệu bên dưới được đọc trực tiếp từ `frame_metadata["spatial_runtime"]` khi chạy qua `app.process_traffic_frame()` trên temporary DB (`detection_stage_counts.csv`, `tracking_eligibility_results.csv`, `enforcement_eligibility_results.csv`, `corridor_track_association.csv`, `signal_stopline_binding.csv`, `four_video_comparison.csv`).

| Video | Frames | State | Raw | Spatial Elig | Track Elig -> Ledger | Ledger IDs / Excluded IDs | Enf Elig | Viol Engine Inputs | Violations / OCR / Temp DB |
|---|---:|---|---:|---:|---:|---|---:|---:|---|
| `cctv_6s_h264.mp4` | 48 | `NEEDS_CONFIRMATION` | 167 | 4 | 4 | **1 / 5** (156 off-road bị loại khỏi ledger) | 0 | **0** | `0 / 0 / 0` |
| `giao_thong_nga_tu.mp4` | 51 | `NEEDS_CONFIRMATION` | 599 | 101 | 101 | **2 / 17** (432 off-road + 8 noise bị loại khỏi ledger) | 0 | **0** | `0 / 0 / 0` |
| `Download.mp4` | 60 | `NEEDS_CONFIRMATION` | 868 | 855 | 820 | **22 / 4** (33 cross-traffic + 2 opposing bị loại khỏi ledger) | 0 | **0** | `0 / 0 / 0` |
| `test_traffic.mp4` | 25 | `NEEDS_CONFIRMATION` | 290 | 274 | 274 | **18 / 2** (tất cả 18 track ở `corridor_pending`) | 0 | **0** | `0 / 0 / 0` |

1. **`Download.mp4`:**
   - Các detection `cross_traffic` (`33` detection) và `opposing_lane` (`2` detection, `4` track ID) **thực sự bị loại khỏi `TrackLedger` và `CropBuffer` trong runtime** (`tracking_eligible=False`), không thể đi đến `ViolationEngine` (`viol_in=0`), và không làm ảnh hưởng tới liên kết signal/stop-line (`corridor_left_01` giữ độc lập với `corridor_up_01`).
2. **`giao_thong_nga_tu.mp4`:**
   - **17 track ID** (`432` detection `off_road_or_sidewalk` + `8` `noise_box` là xe máy đỗ vỉa hè/bên kia đường) **không còn chỉ bị tô màu xám**, mà thực sự bị chặn khỏi `TrackLedger` và `TrackCropBuffer` (`T:N E:N`); chỉ đúng **2 track xe máy trên mặt đường chính (`ID:3`, `ID:6`)** được nạp vào `TrackLedger` (`T:Y E:N`), hoàn toàn không thể tạo vehicle evidence vi phạm.
3. **`test_traffic.mp4`:**
   - Không có đối tượng `corridor_aligned` vì cảnh 4K đa hướng đối đầu không hình thành corridor hợp lệ (`corridors=0`, `NEEDS_CONFIRMATION`). Do đó 18 track trên mặt đường giữ ở `corridor_pending` (`T:Y E:N`), chỉ chuyển sang `enforcement_eligible` khi có corridor xác nhận + hướng đồng nhất + signal & stop-line liên kết sạch; hiện tại bị khóa hoàn toàn khỏi `ViolationEngine` (`viol_in=0`).
4. **`cctv_6s_h264.mp4`:**
   - Xe máy trên mặt đường chính (`ID:4`) được giữ ổn định trong `TrackLedger` (`T:Y E:N d=up`), trong khi 5 track xa/ngoài lề đường (`156` detection `off_road_or_sidewalk`) bị loại khỏi `TrackLedger` (`T:N E:N`); `viol_in=0`, `ocr=0`.

---

## 3. Kiểm thử hồi quy & kiểm chứng SHA-256

- **Full Regression Suite (`test_results.txt`):** **275/275 PASS** (`263` baseline + `12` test runtime seam mới trong `tests/test_task13b_spatial_runtime_audit.py`), `TEST_EXIT=0`, `20.010s`.
  - Bao phủ đầy đủ cả 12 kịch bản bắt buộc Mục 7, bao gồm positive control (`test_10`: track hợp lệ trong corridor đã xác nhận vượt đèn đỏ khớp signal/stop-line → kích hoạt đúng `1` vi phạm và đúng `1` lần gọi `YOLO-C/OCR`) và các negative controls (`cross_traffic`, `opposing_lane`, `off_road_or_sidewalk`, `corridor_pending`, sai `signal_roi`, sai `stop_line`, `noise_box` → `0` vi phạm, `0` OCR).
- **SHA-256 Verification (`sha256_verification.txt`):**
  - `46/46` tệp được bảo vệ (checkpoints YOLO-A/B/C/D, production DB `data/traffic_evidence.db`, OCR/Validator, Task 10A/11A, `media_analysis.py`, `vehicle_zones.py`, `stop_line_geometry.py`, `violation_engine.py`, UI `templates/index.html`, toàn bộ tests trước đó) **MATCH 100%**.
  - `2/2` tệp được phép sửa: `app.py`, `source/spatial_intelligence.py` (backup tại `.codex_backups/task13b_before/` khớp 100%).
  - `1` tệp test mới: `tests/test_task13b_spatial_runtime_audit.py`.
  - `0` sai lệch ngoài phạm vi.

---

## 4. Danh mục 13 Deliverables tại `reports/task13b_spatial_runtime_audit/`

1. `task13b_report.md`
2. `runtime_dataflow.md`
3. `detection_stage_counts.csv`
4. `spatial_classification_results.csv`
5. `tracking_eligibility_results.csv`
6. `enforcement_eligibility_results.csv`
7. `corridor_track_association.csv`
8. `signal_stopline_binding.csv`
9. `four_video_comparison.csv`
10. `test_results.txt`
11. `sha256_verification.txt`
12. `rollback_instructions.md`
13. `overlay_before_after/` (8 ảnh PNG: 4 so sánh Task 13A vs Task 13B + 4 ảnh 5-tier runtime thật)
