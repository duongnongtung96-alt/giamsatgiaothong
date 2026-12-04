# TASK 12C — AUTOGEOMETRY DECISION GATE & PIPELINE INTEGRATION

**Ngày thực hiện:** 2026-11-23  
**Phạm vi:** Rà soát toàn bộ điểm nối tích hợp AutoGeometry (Task 12A + 12B) với `app.py`, xây dựng hợp đồng quyết định thống nhất (`GeometryDecision` / `evaluate_geometry_decision`), khắc phục lỗi lọc detection ngoài ý muốn trên video upload chưa xác nhận, siết chặt cổng `signal_roi_confirmed` cho cả Upload và Live Camera, bổ sung 15 kiểm thử tích hợp tại các seam thực tế và đánh giá end-to-end trên 4 video thực tế bằng temporary DB.  
**Trạng thái nghiệm thu:** **PASS** (100% tiêu chí nghiệm thu Mục 12 đạt; `253/253` tests PASS; `43/43` tệp bảo vệ giữ nguyên SHA-256).

---

## 1. Các lỗi tích hợp thực tế đã phát hiện và khắc phục

### A. Hợp đồng quyết định hình học duy nhất (`GeometryDecision` / `evaluate_geometry_decision` trong `source/media_analysis.py`)
- Trước đây điều kiện kiểm tra xác nhận phân tán giữa `MediaAnalysisContext.decision_state`, `is_violation_ready` và nhiều nhánh trong `app.py`, đồng thời thiếu kiểm tra xung đột hướng (`direction_vector` bị thiếu/ngược hướng trên AutoGeometry, xung đột corridor đối đầu, stop-line song song hướng đi, tín hiệu đèn mơ hồ).
- Đã hợp nhất thành `GeometryDecision` + `evaluate_geometry_decision(context)`:
  - Tách bạch hoàn toàn trạng thái từng component (`component_statuses`) khỏi trạng thái xác nhận tổng thể (`decision_state`: `AUTO_CONFIRMED`, `ADMIN_CONFIRMED`, `NEEDS_CONFIRMATION`, `INSUFFICIENT_DATA`) và nguồn xác nhận (`confirmation_source`).
  - Xuất từng cờ cổng độc lập: `geometry_confirmed`, `signal_roi_confirmed`, `detection_roi_enforced`, `lane_roi_enforced`, `stop_line_ready`, `direction_ready`, `is_violation_ready`, kèm `blocking_reasons`.
  - Mọi xung đột (`missing_direction_vector`, `direction_vector_conflict`, `direction_conflict`, `stop_line_parallel_or_degenerate`, `ambiguous_signal_clusters`, `ambiguous_signal_corridor_association`, `stop_line_ambiguous_or_crosswalk`) đều ép hệ thống fail-closed về `NEEDS_CONFIRMATION` và `is_violation_ready = False`.

### B. Lỗi nghiêm trọng tại Vehicle Detection ROI trên Public Analysis (`app.py`, dòng ~3169–3199)
- **Phát hiện thực tế:** Dù `vehicle_detection_roi` và `lane_roi` đã được đặt về `None` khi upload chưa xác nhận (`NEEDS_CONFIRMATION`), `app.py` vẫn truyền `road_y_min_ratio = media_context.road_y_min_ratio` (ước lượng sơ bộ từ 24 frame) và `enable_perspective_filter = True` vào `DetectionFilter`. Vì `corridor_rois = ()`, mọi phương tiện hợp lệ ở nửa trên khung hình (`y2 < road_y_min_ratio` hoặc `by_norm < 0.45`) bị loại sạch trước ByteTrack với nhãn `above_road_surface` và `far_background_perspective`!
- **Đo đạc thực tế trên 4 video trước khi sửa:**
  - `cctv_6s_h264.mp4`: mất **288/314** detection hợp lệ (**91.7%** bị loại!).
  - `giao_thong_nga_tu.mp4`: mất **499/611** detection hợp lệ (**81.7%** bị loại!).
  - `Download.mp4`: mất **360/980** detection hợp lệ (**36.7%** bị loại!).
  - `test_traffic.mp4`: mất **2/374** detection.
- **Khắc phục:** Khi upload chưa được xác nhận (`not (geometry_confirmed and gate.detection_roi_enforced and gate.lane_roi_enforced)`), đặt rõ `road_y_min_ratio = None` và `enable_perspective_filter = False` trong `DetectionFilter` (chỉ giữ khử hộp lỗi/trùng lặp NMS), đồng thời giữ `StopLineConfig.enabled = False`. **Kết quả: `0` phương tiện hợp lệ bị loại nhầm trên cả 4 video (khôi phục 1,131+ detection ròng)**, còn khi đã `AUTO_CONFIRMED` / `ADMIN_CONFIRMED` hoặc Live Camera đã cấu hình bởi Admin thì toàn bộ bộ lọc ROI + phối cảnh vẫn giữ nguyên hiệu lực.

### C. Cổng `signal_roi_confirmed` cho Upload và Live Camera (`app.py`, dòng ~3125–3175)
- **Upload:** lấy trực tiếp từ `gate.signal_roi_confirmed`. Dù `signal_roi` ở mức component đạt `validated` (`cctv_6s_h264.mp4`: `0.968`, `giao_thong_nga_tu.mp4`: `0.989`), khi tổng thể vẫn là `NEEDS_CONFIRMATION`, `signal_roi_confirmed` vẫn bằng `False` và `runtime signal_roi` truyền vào pipeline là `None` (không đẩy vào ViolationEngine).
- **Live Camera (`source_mode == "camera"`):** khắc phục lỗ hổng cũ chỉ kiểm tra `zone.get("signal_roi")`; nay yêu cầu đầy đủ cấu hình Admin (`stop_line.enabled`, `signal_roi`, `lane_roi`, `allowed_direction` hợp lệ) mới đặt `signal_roi_confirmed = True`. Cấu hình camera thiếu/bán phần fail-closed hoàn toàn, trong khi camera Admin đầy đủ và snapshot nguyên tử của Task 10A giữ nguyên 100%.

### D. Cô lập Upload ↔ Live Camera & Cổng ViolationEngine
- Upload chạy hoàn toàn độc lập với bảng `camera_zones`, không đọc và không ghi đè snapshot của `LiveCameraRuntimeManager`.
- Live Camera không chịu ảnh hưởng của `UPLOAD_JOB_CONTEXTS` hay `MediaAnalysisContext`.
- `ViolationEngine` không bao giờ nhận `StopLineConfig.enabled = True` khi hình học còn ở `candidate` / `estimated` / `unknown` / `NEEDS_CONFIRMATION`, và luôn trả `0` vi phạm khi thiếu trạng thái đèn (`signal_state == "unknown"`).

---

## 2. Kết quả kiểm thử end-to-end trên 4 video thực tế (Temporary SQLite DB)

Nguồn chi tiết: `geometry_decision_matrix.csv`, `signal_roi_gate_results.csv`, `vehicle_detection_roi_results.csv`, `violation_readiness_results.csv`, `four_video_comparison.csv`. Không ghi bất kỳ bản ghi nào vào production DB `data/traffic_evidence.db`.

| Video | Frames kiểm tra | Decision State | Signal (Component / Gate) | Lane & Direction (Task 12A) | Stop-Line (Task 12B) | Raw Detections | Bị loại do ROI chưa xác nhận (Trước → Sau) | `is_violation_ready` | Violations / Temp DB Rows |
|---|---:|---|---|---|---|---:|---|---|---|
| `cctv_6s_h264.mp4` | 96 (full) | `NEEDS_CONFIRMATION` | `validated (0.968)` / `sig_conf=False` | `unknown` / `candidate` | `candidate (0.662)` | 314 | **288 → 0** (+288 khôi phục) | `False` | `0 / 0` |
| `giao_thong_nga_tu.mp4` | 52 (full) | `NEEDS_CONFIRMATION` | `validated (0.989)` / `sig_conf=False` | `unknown` / `candidate` | `candidate (0.680)` | 611 | **499 → 0** (+482 ròng) | `False` | `0 / 0` |
| `Download.mp4` | 60 (clip thực) | `NEEDS_CONFIRMATION` | `unknown (0.0)` / `sig_conf=False` | **`validated (0.981)` / `up validated (0.955)`** | `candidate (0.385)` | 980 | **360 → 0** (+359 ròng) | `False` | `0 / 0` |
| `test_traffic.mp4` | 30 (4K thực) | `NEEDS_CONFIRMATION` | `unknown (0.0)` / `sig_conf=False` | `unknown` / `candidate` | `unknown (0.0)` | 374 | **2 → 0** (+2 khôi phục) | `False` | `0 / 0` |

> **Lưu ý về overlay trực quan:** Task 12C chỉ cải thiện cổng quyết định backend và bộ lọc runtime (`DetectionFilter`, `signal_roi_confirmed`, `ViolationEngine` gate), không thay đổi thuật toán vẽ hình học của Task 12A/12B nên overlay hình học trước/sau giữ nguyên như đã nghiệm thu ở `reports/task12b_signal_stopline/overlay_before_after/`.

---

## 3. Kết quả kiểm thử hồi quy & kiểm chứng SHA-256

- **Tổng kiểm thử:** **253/253 PASS** (`238` baseline sau Task 12B + `15` test tích hợp & seam mới trong `tests/test_task12c_geometry_integration.py`), exit code `0`, thời gian chạy `41.323s`. Log đầy đủ tại `test_results.txt`.
- **Kiểm chứng toàn vẹn SHA-256 (`sha256_verification.txt`):**
  - `43/43` tệp được bảo vệ (checkpoints YOLO-A/B/C/D, production DB `data/traffic_evidence.db`, OCR/Validator, Task 10A/11A, `stop_line_geometry.py`, `vehicle_zones.py`, `violation_engine.py`, UI `templates/index.html`, toàn bộ tests trước đó) **MATCH 100%**.
  - `2/2` tệp được phép sửa: `app.py` và `source/media_analysis.py` (backup tại `.codex_backups/task12c_before/` trùng khớp 100% SHA-256 trước khi sửa).
  - `1` tệp test mới: `tests/test_task12c_geometry_integration.py`.
  - `0` sai lệch ngoài phạm vi.

---

## 4. Đánh giá tiêu chí nghiệm thu (Mục 12)

| Tiêu chí | Kết quả | Bằng chứng |
|---|---|---|
| Decision state nhất quán | **PASS** | `GeometryDecision` là nguồn sự thật duy nhất trong `media_analysis.py` và `app.py`; test 01–07, 10–11 PASS |
| Signal ROI không vượt confirmation gate sai | **PASS** | `cctv`/`giao_thong` có `signal_roi=validated` nhưng `signal_roi_confirmed=False`; camera bán phần bị chặn; test 03–05, 15 PASS |
| ROI chưa xác nhận không loại detection ngoài ý muốn | **PASS** | Khôi phục **1,131+** detection bị loại nhầm trên 4 video (`1,149` drops → `0` drops); test 08–09 PASS |
| ViolationEngine không tạo vi phạm từ candidate/unknown | **PASS** | `0` vi phạm & `0` dòng DB trên 4 video chưa xác nhận; test 06–07, 12, 15 PASS |
| Upload và Live Camera cô lập hoàn toàn | **PASS** | Test 13–14 trên SQLite DB thật + `LiveCameraRuntimeManager` PASS |
| Full regression & integration tests | **PASS** | **253/253 PASS** (`TEST_EXIT=0`) |
| 4 video đánh giá thực tế trên temp DB | **PASS** | Đủ 5 bảng CSV đối chiếu, không chạm `data/traffic_evidence.db` |
| SHA-256 không sai lệch ngoài phạm vi | **PASS** | `43/43` protected MATCH, `2/2` allowed modified, `backups_ok=True` |

---

## 5. Danh mục Deliverables tại `reports/task12c_geometry_integration/`

1. `task12c_report.md`
2. `change_log.md`
3. `geometry_decision_matrix.csv`
4. `signal_roi_gate_results.csv`
5. `vehicle_detection_roi_results.csv`
6. `violation_readiness_results.csv`
7. `four_video_comparison.csv`
8. `test_results.txt`
9. `sha256_verification.txt`
10. `rollback_instructions.md`
