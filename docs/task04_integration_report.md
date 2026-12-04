# BÁO CÁO NGHIỆM THU TÍCH HỢP TASK 04 – INTEGRATION REGRESSION GATE (P0-1 + P0-2)

- **Ngày kiểm chứng:** 2026-11-23
- **Phạm vi:** Nghiệm thu tích hợp P0-2 (Unified ROI + Bounding Box Evaluation + `direction_pending`) và P0-1 (Safe Track Re-association through Short Detection Gaps).
- **Dữ liệu máy đọc được:** [`docs/task04_integration_report.json`](task04_integration_report.json)
- **Kết luận cuối:** **`PASS`**

---

## 1. Tổng quan thay đổi source code

### 1.1 Diff thực tế của cụm Task 02 + Task 03 trước khi kiểm toán Task 04
- `source/vehicle_zones.py`: `+302 / -61` dòng so với `.codex_backups/20261123_task02_p02_before/source/vehicle_zones.py` (thống nhất `evaluate_bbox_in_roi()`, Sutherland–Hodgman clipping, `edge_grace_frames=3`, `corridor_index`, `inherit_track()`).
- `source/violation_engine.py`: `+72 / -4` dòng so với `.codex_backups/20261123_task02_p02_before/source/violation_engine.py` (tách `signal_state` thật khỏi `direction_allowed`, `signal_timeline`, `_signal_consistent_across_gap()`, metadata nội suy).
- `source/track_ledger.py`: `+439 / -54` dòng so với `.codex_backups/20261123_task03_p01_before/source/track_ledger.py` (re-association 2 tầng, motion prediction hiệu chỉnh phối cảnh, global unambiguity guard).
- `app.py`: `+76 / -11` dòng so với `.codex_backups/20261123_task02_p02_before/app.py` (đấu nối `observe_signal`, `corridor_by_track`/`direction_by_track`, `inherit_track`, `crossing_interpolated` metadata).

### 1.2 Ba lỗi tích hợp phát hiện và sửa tối thiểu trong Task 04
Qua đọc trực tiếp source code và tái hiện bằng kịch bản độc lập (không chỉ tin vào kết quả riêng lẻ của Task 02/03), Task 04 phát hiện **3 điểm lệch ở đường nối P0-1 + P0-2** và đã sửa với phạm vi nhỏ nhất:

1. **`INT-1` (P0-1 + P0-2 seam — `source/vehicle_zones.py` `+5/-1` dòng, `app.py` `+22/-0` dòng):**
   - **Bằng chứng & nguyên nhân:** Trên frame xảy ra re-association (`old_tid -> new_tid`), `app.py` gọi `vehicle_zone_filter.update()` hai lần (trước ledger và sau `inherit_track()`):
     - `_infer_direction()` chèn trùng điểm `(frame_index, bx, by)` vào deque `_points[tid]` (tái hiện: `[19, 24, 45, 45]`).
     - `lane_filter_counts` không được cập nhật lại sau `inherit_track()`, khiến frame 45 trên `cctv_6s_h264.mp4` báo sai `"direction_pending": 1` dù trạng thái thực đã là `"allowed_direction"`.
     - Nếu sau `inherit_track()` trạng thái chuyển thành `opposite_direction`/`cross_traffic` (`display_eligible=False`), `app.py` vẫn giữ track trong `eligible_entries` (vẽ lên overlay và ghi `track_crop_buffer`).
   - **Khắc phục:** Làm `_infer_direction()` idempotent khi cập nhật lại cùng `frame_index`; cập nhật `lane_filter_counts` và loại bỏ track có `display_eligible=False` khỏi `eligible_entries` (kèm `violation_engine.forget_track`) ngay sau `inherit_track()`.
2. **`INT-2` (P0-2 `direction_pending` + `ViolationEngine` seam — `source/violation_engine.py` `+15/-6` dòng):**
   - **Bằng chứng & nguyên nhân:** Khi xe vượt qua ngưỡng hysteresis `distance >= margin` ngay lúc `direction_status == "direction_pending"` (`direction_allowed=False`), `crossing_consumed` bị gán `True` sớm ở frame vượt vạch. Khi frame kế tiếp xác nhận `allowed_direction`, vi phạm hợp lệ bị nuốt mất vĩnh viễn (tái hiện: kết quả `(False, False, False)` dù `crossing_signal="red"`).
   - **Khắc phục:** Trì hoãn `crossing_consumed` **chỉ khi** `direction_status == "direction_pending"` và `not direction_allowed`, đồng thời giữ nguyên `crossing_signal` và `crossing_timestamp` đã đóng băng tại thời điểm vượt vạch. Nếu vượt lúc đèn xanh rồi đèn chuyển đỏ khi xác nhận hướng → vẫn trả `False` (không lọt vi phạm hồi tố).
3. **`INT-3` (Nhất quán live camera — `app.py` `+1/-1` dòng):**
   - **Khắc phục:** Đổi `VehicleTrackLedger()` thành `VehicleTrackLedger(fps=25.0)` ở nhánh live camera để khớp với `PreTrackByteTracker(frame_rate=25.0)`.

> **Không thay đổi:** `source/track_ledger.py`, checkpoint YOLO-A/B/C/D, training, DB schema, `data/traffic_evidence.db`, OCR, UI, RBAC, AutoGeometry.

---

## 2. Kết quả kiểm tra tương thích P0-1 / P0-2

| Nhóm kiểm tra | Hạng mục xác minh | Kết quả |
|---|---|---|
| **A. ROI & Bbox** | `DetectionFilter` (Layer 1) và `VehicleZoneFilter` (Layer 2) dùng chung 100% `evaluate_bbox_in_roi()` và cùng tiêu chí xếp hạng `(bottom_center_in, overlap_ratio)`. | **PASS** |
| **A. ROI & Bbox** | Center, bottom-center, exact polygon-bbox overlap (Sutherland–Hodgman + Shoelace) nhất quán; bbox sát biên (`y2=575` vs ROI `y=571`, `overlap=0.9686`) không bị loại sai. | **PASS** |
| **A. ROI & Bbox** | `edge_grace_frames=3` giữ lịch sử khi dao động biên ngắn hạn nhưng `display_eligible=False` + `continue` chặn hoàn toàn `ViolationEngine` khi xe ngoài ROI (không thể tạo vi phạm ngoài ROI). Sau >3 frame ngoài ROI, cả Layer 2 và `ViolationEngine` cùng `forget`. | **PASS** |
| **B. Direction** | `direction_pending` luôn truyền `signal_state` thật vào `ViolationEngine` (không ghi đè `unknown`); khi chuyển sang `allowed_direction` (kể cả sau khi vượt vạch 1 frame nhờ sửa `INT-2`), lịch sử tín hiệu được bảo toàn. | **PASS** |
| **B. Direction** | Khi hướng sai (`opposite_direction`/`cross_traffic`), cả nhánh thường và nhánh sau `inherit_track()` (`INT-1`) đều khóa violation, gọi `forget_track()` và loại khỏi overlay chuẩn. | **PASS** |
| **C. Re-association** | Nối đúng `vehicle_journey_id` qua gap ngắn (`1..5f` và `8f`/`13f` tại `16 fps`), giữ nguyên corridor & direction, chặn xe song song/ngược chiều/cắt ngang/mơ hồ (`ambiguity_margin=0.12`). | **PASS** |
| **C. Re-association** | Không sinh bbox giả, không khôi phục lịch sử đã bị `forget`, không tạo crossing từ detection không tồn tại. | **PASS** |
| **D. Violation Engine** | Bảo toàn trạng thái `before_line` qua gap re-association; `signal_timeline` kiểm tra toàn bộ `[prev_frame, curr_frame]` và chặn nếu `unknown` hoặc đổi màu đèn trong gap. | **PASS** |
| **D. Violation Engine** | Chống trùng tuyệt đối sau crossing (`recorded_journeys` + `crossing_consumed`); lưu đầy đủ và tách bạch `crossing_interpolated`, `crossing_gap_frames`, `crossing_timestamp_basis`. | **PASS** |

---

## 3. Kết quả Full Project Regression

- **Lệnh chạy chính thức:**
  ```powershell
  .venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
  ```
- **Tổng số test phát hiện:** `178` (`177` test hiện hữu + `1` test tích hợp P0-1/P0-2 mới thêm trong `tests/test_vehicle_tracking.py`)
- **Kết quả:** **178 PASS / 0 FAIL / 0 ERROR / 0 SKIP**
- **Exit code:** `0`
- **Thời gian chạy:** `10.452s`
- **Lỗi mới do Task 02/03/04:** `0` | **Lỗi tồn tại từ trước:** `0`

| Module test | Số test | Trạng thái |
|---|---:|---|
| `test_admin_features` | 15 | PASS |
| `test_app_basic` | 4 | PASS |
| `test_camera_config` | 9 | PASS |
| `test_evidence_persistence` | 3 | PASS |
| `test_media_analysis_context` | 26 | PASS |
| `test_phase4b_pipeline` | 16 | PASS |
| `test_pipeline_components` | 16 | PASS |
| `test_stop_line_geometry` | 5 | PASS |
| `test_temporal_evidence` | 14 | PASS |
| `test_three_model_runtime` | 27 | PASS |
| `test_vehicle_tracking` | 23 | PASS |
| `test_video_delivery` | 11 | PASS |
| `test_violation_logic` | 9 | PASS |
| **Tổng cộng** | **178** | **178/178 PASS** |

> *Ghi chú phạm vi chưa chạy bởi `unittest discover`:* 5 script CLI độc lập trong `tests/integration_three_models/` (`prepare_yolo_b_phase3.py`, `run_full_pipeline_video.py`, `run_three_models.py`, `run_yolo_b_profile.py`, `verify_web_video.py`) không phải `unittest` test case nên không nằm trong `discover`; kiểm chứng E2E trên 4 video thật được thực thi đầy đủ ở Mục 4 bên dưới.

---

## 4. Kết quả E2E tích hợp từng video

Chạy trên DB tạm cô lập (`task04_temp_evidence.db`) và thư mục output tạm trong `scratch/task04_integration/` (tổng thời gian `182.21s`):

| Video | Frame | Geometry state | `unique_track_ids` | `estimated_unique_vehicles` | `id_switch_merges` | Violation events | DB tạm persisted | Kết quả |
|---|---:|---|---:|---:|---:|---:|---:|---|
| `cctv_6s_h264.mp4` | 96 (`16 fps`) | `ADMIN_CONFIRMED`, vạch dừng thực `y=470` | 3 | 1 | 2 | **1** | **1** (`run2 dedup = 0`) | **PASS** |
| `giao_thong_nga_tu.mp4` | 52 | `ADMIN_CONFIRMED` (negative case) | 2 | 2 | 0 | 0 | 0 | **PASS** |
| `Download.mp4` | 150 | `NEEDS_CONFIRMATION` (`is_violation_ready=False`, 3 corridors; **multi-signal NOT VERIFIED**) | 46 | 39 | 2 | 0 | 0 | **PASS** (0 FP) |
| `test_traffic.mp4` | 30 | `NEEDS_CONFIRMATION` (`is_violation_ready=False`, 4K negative) | — | — | — | 0 | 0 | **PASS** |

- **Xác minh `signal_timeline` trên `cctv_6s_h264.mp4` xuyên suốt gap vượt vạch (`f=32..45`):** `14/14` frame đều là `"red"` (không có `unknown`, không đổi màu).

---

## 5. Bảng frame-level của video `cctv_6s_h264.mp4` (`y = 470`)

*(Trong vòng lặp chẩn đoán frame-level, ByteTrack gán `tid=1 → 2 → 7`; trong `process_video()`, `PreTrackByteTracker` gán `tid=1 → 2 → 5` cùng bbox `[488,262,528,355]`, cùng `journey_id = 1`, đúng `2` lần re-association.)*

| Frame | Track ID | Journey ID | Bbox `[x1,y1,x2,y2]` | ROI (`overlap`, `bot`, `ctr`) | Direction status (`lfc`) | Signal | Re-assoc | Crossing / Engine state | `zone_point_frames` |
|---:|---:|---:|---|---|---|---|---|---|---|
| 19 | 1 | 1 | `[469,482,538,576]` | `IN` (`0.9481`, `F`, `T`) | `direction_pending` (`1`) | `red` | `—` | `False` / `approaching` | `[19]` |
| 20 | 1 | 1 | `[468,475,537,576]` | `IN` (`0.9527`, `F`, `T`) | `direction_pending` (`1`) | `red` | `—` | `False` / `before_line` | `[19,20]` |
| 21 | 1 | 1 | `[467,454,534,576]` | `IN` (`0.9603`, `F`, `T`) | `direction_pending` (`1`) | `red` | `—` | `False` / `before_line` | `[19..21]` |
| 22 | 1 | 1 | `[466,439,535,576]` | `IN` (`0.9634`, `F`, `T`) | `direction_pending` (`1`) | `red` | `—` | `False` / `before_line` | `[19..22]` |
| 23 | 1 | 1 | `[467,433,535,576]` | `IN` (`0.9681`, `F`, `T`) | `direction_pending` (`1`) | `red` | `—` | `False` / `before_line` | `[19..23]` |
| 24 | 1 | 1 | `[467,433,535,575]` | `IN` (`0.9686`, `F`, `T`) | `direction_pending` (`1`) | `red` | `—` | `False` / `before_line` | `[19..24]` |
| 25–31 | `—` | `—` | `None` | `NO_DET` | `—` | `red` (7/7) | `—` | `False` | `[]` |
| **32** | **2** | **1** | `[479,341,525,478]` | `IN` (`1.0000`, `T`, `T`) | **`allowed_direction`** (`1`) | `red` | **`1→2 (j=1)`** | `False` / `before_line` | **`[19..24,32]`** (không trùng!) |
| 33–39 | `—` | `—` | `None` | `NO_DET` | `—` | `red` (7/7) | `—` | `False` | `[]` |
| **40** | **6** | **2** | `[111,99,130,131]` | `IN` (`0.1849`, `T`, `F`) | `direction_pending` (`1`) | `red` | `—` (tách!) | `False` / `after_line` | `[40]` |
| 41–44 | `—` | `—` | `None` | `NO_DET` | `—` | `red` (4/4) | `—` | `False` | `[]` |
| **45** | **7** (`5`) | **1** | `[489,262,528,355]` | `IN` (`1.0000`, `T`, `T`) | **`allowed_direction`** (`1`) | `red` | **`2→7 (j=1)`** | **`True` / `event_created`** | **`[19..24,32,45]`** (không trùng!) |
| 46–48 | `—` | `—` | `None` | `NO_DET` | `—` | `red` (3/3) | `—` | `False` | `[]` |
| 49 | 7 | 1 | `[490,239,524,321]` | `IN` (`1.0000`, `T`, `T`) | `allowed_direction` (`1`) | `red` | `—` | `False` / `after_line` | `[20..24,32,45,49]` |
| 50 | 7 | 1 | `[489,234,524,312]` | `IN` (`1.0000`, `T`, `T`) | `allowed_direction` (`1`) | `red` | `—` | `False` / `after_line` | `[21..24,32,45,49,50]` |
| 51 | 7 | 1 | `[489,233,523,313]` | `IN` (`1.0000`, `T`, `T`) | `allowed_direction` (`1`) | `red` | `—` | `False` / `after_line` | `[22..24,32,45,49,50,51]` |

> Kiểm chứng trực tiếp sửa lỗi `INT-1`: Tại `f=32` và `f=45`, `lane_filter_counts` đã khớp hoàn toàn là `{"allowed_direction": 1}` và `zone_point_frames` không còn lặp frame (`[19..24, 32, 45]`).

---

## 6. Số violation event và false positive

- **Violation event hợp lệ:** `1` (xe máy vượt đèn đỏ tại vạch dừng `y = 470` trên `cctv_6s_h264.mp4`).
- **False positive:** **`0`** trên cả 4 video thật và `178/178` unit/integration tests.
- **Ghép nhầm track:** **`0`** (xe máy nền xa `tid=6` ở `f=40` bị tách sạch sang `journey_id=2`).

---

## 7. Kết quả Evidence Persistence (DB tạm)

- **CSDL tạm:** `task04_temp_evidence.db` (`temp_db_total_rows = 1`, `session_id = "task04-cctv-y470"`).
- **Chống trùng khi chạy lại cùng session:** Run 1 lưu `1` dòng, Run 2 lưu `0` dòng (`dedup_ok = true`, tổng dòng DB giữ nguyên `1`).
- **Xác minh 3 file chứng cứ thực tế trên đĩa (`cv2.imdecode` thành công cả 3):**
  - Ảnh toàn cảnh (`evidence_path`): tồn tại, đọc được, `143,423 bytes`, kích thước `768×576×3` (`H=576, W=768`).
  - Ảnh crop phương tiện (`vehicle_crop_path`, chọn từ `best_crop_frame_index = 24`, `score = 2.2052`): tồn tại, đọc được, `5,358 bytes`, kích thước `68×142×3` (`H=142, W=68`).
  - Ảnh crop biển số (`plate_crop_path`, `plate_confidence = 0.2678`): tồn tại, đọc được, `717 bytes`, kích thước `10×9×3` (`H=9, W=10`).
- **Metadata bản ghi DB (`id = 1`):**
  - `track_id = 5`, `vehicle_journey_id = 1`, `vehicle_type = "motorcycle"`, `light_state = "red"`, `stop_line_coords = [140, 470, 660, 470]`
  - `crossing_frame_index = 45`, `confirmation_frame_index = 45`, `crossing_timestamp_seconds = 2.0518`
  - `crossing_interpolated = true`, `crossing_gap_frames = 13`, `crossing_timestamp_basis = "interpolated_across_gap"`
- **Trạng thái OCR (đánh giá trung thực):** **`NOT PASS`** (`plate = "UNKNOWN"`, `raw_ocr = "7"`, `ocr_reason = "invalid_vn_plate_format"` do crop biển số chỉ `10×9 px` ở nguồn `768×576`).

---

## 8. Danh sách lỗi tồn tại và giới hạn chưa xác minh

1. **OCR biển số độ phân giải thấp (`NOT PASS` — ngoài phạm vi Task 04):** Biển số trên `cctv_6s_h264.mp4` chỉ `10×9 px` → hệ thống từ chối trung thực về `UNKNOWN`, chưa đọc được ký tự hợp lệ; cần xử lý ở hạng mục tối ưu OCR tiếp theo.
2. **Thời điểm vượt vạch mang tính nội suy qua gap:** Trên `cctv_6s_h264.mp4`, thời điểm vượt vạch `2.0518s` là nội suy tuyến tính qua gap bóng cây `13 frame` (`crossing_interpolated = true`), không phải quan sát trực tiếp ngay trên vạch.
3. **Multi-corridor → multi-signal trên `Download.mp4` (`NOT VERIFIED`):** Video giữ nguyên `NEEDS_CONFIRMATION` (`is_violation_ready=False`); chỉ xác minh không tạo vi phạm giả (`0` FP), chưa xác minh vi phạm nhiều pha đèn độc lập.
4. **Cảnh báo OpenH264 trên Windows host:** Thiếu `openh264-2.5.0-win64.dll` nên `VideoWriter` tự fallback từ `avc1` sang `mp4v` (không ảnh hưởng kết quả xử lý).

---

## 9. Backup và SHA-256

- **Thư mục backup trước sửa Task 04:** `.codex_backups/20261123_task04_integration_before/` (100% khớp SHA-256 trước sửa).

### File đã sửa trong Task 04

| File | SHA-256 Trước (khớp backup) | SHA-256 Sau |
|---|---|---|
| `source/vehicle_zones.py` | `8B3C01CAC256185087C9160EFA9614A0FC6B6E802B18A437BB123D3F86D6A576` | `AE57F0BA1D95D238C488FB561FB80DC037C7D39772793AA30CB511C84BDCC43A` |
| `source/violation_engine.py` | `6AA76AFDCA44B7C9938BF510AB716A6D8EDF016FC089ADDACBA04DE92DE1D3C3` | `A3341FBA046DB034B74C61E583C17BBB3582D19E2C478933479AF12AB7B8327D` |
| `app.py` | `163AD0BAC10E9C21A2F89CB43CC375966CFD7F63126928F436DC4BE9B66FB585` | `9ABBE15570B8E64D20BED091B697CF3AF0E16B08E5B99AB56ABBFB6EF434BB45` |
| `tests/test_vehicle_tracking.py` | `77A42B77184DDAA8AA0DD23012BC1BA5C5289F3F24BED03D050927371047836F` | `0EADF0E6531855EA2F4540FA1E18CADCD1103C07BD067CA29B4FA4626C48F555` |

### File bảo vệ (`protected_unchanged = true`)

| File bảo vệ | SHA-256 Trước = Sau | Trạng thái |
|---|---|---|
| `data/traffic_evidence.db` | `FF6956BB55D5ED62B9E0C586E0020D0FE0792F66C13ABE989D7AF780D607CEF7` | **KHÔNG ĐỔI** |
| `models/yoloA/best.pt` | `576CABAF4DCC3DB58B2A675999BCE6552C31D5B14FE2ECC407186B03639E9CC7` | **KHÔNG ĐỔI** |
| `models/yoloB/best.pt` | `E1A3490112B73544AAAD8D0960C1C7D46185338B0A1FCAEED24D6CAA3A44C2F0` | **KHÔNG ĐỔI** |
| `models/yoloC/best.pt` | `41652FC8A0C83E675DF6F29F60E3F63746FB841C0BBA65F72BFCFD6045E9077D` | **KHÔNG ĐỔI** |
| `models/yoloD/best.pt` | `68575DF006A5D0A60693BD22418727D80735664545ECAFCFBA955F24E95AA066` | **KHÔNG ĐỔI** |
| `source/track_ledger.py` | `75DBEA1AFD9105B8EAF3F84677F1BE5F3908441D3CC262153D4B7ECF8367D35B` | **KHÔNG ĐỔI** |

---

## 10. Kết luận: **`PASS`**

- Tích hợp **P0-1 + P0-2 đạt chuẩn nghiệm thu** sau khi phát hiện và xử lý triệt để 3 điểm lệch tích hợp (`INT-1`, `INT-2`, `INT-3`).
- **Full regression:** `178/178` test PASS (`0` lỗi mới, `0` lỗi cũ, `exit_code = 0`).
- **E2E tích hợp trên 4 video thật + Evidence Persistence:** Đầy đủ bằng chứng frame-level, `1` vi phạm hợp lệ trên `cctv_6s_h264.mp4` (`y=470`), `0` false positive, `0` ghép nhầm, đầy đủ 3 ảnh chứng cứ giải mã hợp lệ trên DB tạm, chống trùng session đạt, và 6/6 file bảo vệ giữ nguyên SHA-256.
- Sẵn sàng chuyển sang giai đoạn tiếp theo (OCR và các hạng mục P1 còn lại) sau khi có chỉ thị của chủ đồ án.
