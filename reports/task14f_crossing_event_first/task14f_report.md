# TASK 14F — TARGET ROAD ENFORCEMENT & CROSSING-EVENT-FIRST ARCHITECTURE

**Báo cáo triển khai & nghiệm thu 7 video thực tế**

---

## 1. Tóm tắt quá trình triển khai (Trước khi gián đoạn vs Sau khi tiếp tục)

### 1.1. Phần đã triển khai trước khi gián đoạn
- Tạo bản sao lưu `.codex_backups/task14f_before/` và hash baseline `hashes_before.json`.
- Khởi tạo 3 module cốt lõi: `source/crossing_gate.py`, `source/event_classifier.py`, `source/stop_line_background.py`.
- Bắt đầu tích hợp `CrossingGateRegistry` và `verify_vehicle_class_on_crops()` / `decide_event_vehicle()` vào `app.py`, ẩn dòng debug pipeline công khai trong `templates/index.html`, và tạo 16 unit tests trong `tests/test_task14f_crossing_gate.py`.

### 1.2. Phần hoàn thiện và sửa lỗi trực tiếp sau khi tiếp tục
1. **Xử lý sạch các lỗi Problems (tĩnh/runtime):**
   - `app.py`: khởi tạo tường minh các biến sự kiện (`vx1_i, vy1_i, plate_text, confidence, plate_crop, ocr_details, best_vehicle_crop, crop_meta, _verification, _decision`) để loại bỏ toàn bộ cảnh báo `possibly unbound` giữa 2 nhánh `if should_violate:`.
   - `source/event_classifier.py`: xóa import thừa `Callable` và sửa `max(votes, key=votes.get)` thành `max(votes, key=lambda k: votes[k])`.
   - `source/stop_line_background.py`: dọn biến thừa `_x, _y, _area` và lỗi khoảng trắng cú pháp.
2. **Nối hoàn chỉnh `source/stop_line_background.py` vào runtime (`source/media_analysis.py`):**
   - Gọi trực tiếp `estimate_stop_line_candidates(median_gray, min_y_ratio=max(0.30, road_y_min))` bên trong `estimate_upload_context()` ngay sau khi tạo `median_gray`, đưa các ứng viên vạch sơn nền qua cùng cổng kiểm định `_evaluate_stop_line_candidate()` (đảm bảo loại crosswalk/lề đường, không bỏ qua kiểm tra hình học).
3. **Sửa 4 lỗi thực tế phát hiện khi chạy luồng `/api/upload` và 7 video:**
   - **HUD đèn `UNKNOWN` trên `398` dù box đèn đỏ đã phát hiện:** mở rộng điều kiện `display_signal_state` cho `not signal_roi_confirmed` với `conf >= 0.30` khi các đèn phát hiện đồng thuận một màu -> ảnh `398_after_upload_api_f78.jpg` hiển thị nhất quán **`Đèn: RED`** trong khi `ViolationEngine` vẫn giữ fail-closed.
   - **Thiếu `geometry_review` trong `/api/jobs/<id>` công khai:** bổ sung whitelist `geometry_review` vào `_public_job_payload()` trong `app.py`.
   - **Hụt xe rộng bám mép hành lang trên `398`:** bổ sung hỗ trợ `bbox` tiếp xúc bánh xe (25% / 75% chiều rộng xe tại `y2`) trong `CrossingGate.in_zone()` và tăng `post_depth = max(90.0, 0.22 * axis_extent)` cho xe vượt nhanh -> `398` đạt `gate_cands=1, viol=1, PASS` với **91.3% detections được lọc ngoài gate**.
   - **Hụt xe máy đổi ByteTrack ID (`1 -> 2 -> 5`) qua vạch dừng trên `cctv_6s_h264.mp4` (`gap = 13` frame):** bổ sung `CrossingGate.inherit_track(old_tid, new_tid)` nối vào `track_ledger.last_reassociations` trong `app.py` và nâng `max_gap_frames = 20` khớp cửa sổ 1 giây của `ViolationEngine` -> `cctv_6s_h264.mp4` đạt `gate_cands=1, viol=1, VERIFIED_MOTOR_VEHICLE (plate_evidence=True), PASS` với **95.9% detections được lọc ngoài gate**.

---

## 2. Xác minh luồng `/api/upload` thực tế trên `1795532625398`

Chạy qua đúng Flask `POST /api/upload` -> `GET /api/jobs/<job_id>` (lưu tại `upload_api_398_summary.json`):
- `status`: `"done"`, sinh đầy đủ `result_url` video đầu ra.
- `geometry_review`: `{"decision_state": "NEEDS_CONFIRMATION", "enforcement_active": false, "needs_confirmation": true}`.
- `violation_events_count`: `0` (bảng UI công khai chỉ hiện `"Không phát hiện phương tiện vượt đèn đỏ."`, không liệt kê xe thường, không hiển thị dòng debug `Pipeline/OCR/Frame`).
- Kiểm tra trực quan `398_after_upload_api_f78.jpg`:
  - **Đã loại bỏ hoàn toàn** khung xanh Road ROI rộng và vạch nét đứt trên video công khai.
  - **Đã loại bỏ hoàn toàn** biển hiệu xanh vỉa hè trái (`Ô tô`) và 2 xe máy phía xa.
  - Góc trái trên hiển thị **`Đèn: RED`** khớp hoàn toàn với 2 box `Đèn đỏ` YOLO-B phát hiện.

---

## 3. Kết quả kiểm chứng trên 7 video thực tế

### 3.1. Local Crossing Gate & Lọc phạm vi (`crossing_gate_results.csv`)

| Video | Road Topology | BG Stop-line Cands | Kept / Raw (Lọc %) | Crossing Frame | `prev_sd -> cur_sd` (px) | Gate Class | Suppressed / Excluded | Violations |
|---|---|---|---|---|---|---|---|---|
| `1795532625388...mp4` | `two_way` | `0` | `236 / 896` (**`73.7%`**) | `16` | `-5.63 -> +20.99` | `crossing_red` | `0 / 0` | **`1`** |
| `1795532625398...mp4` | `multi_approach` | `0` | `85 / 975` (**`91.3%`**) | `76` | `-5.13 -> +5.57` | `crossing_red` | `0 / 0` | **`1`** |
| `1795532625410...mp4` | `one_way` | `0` | `133 / 665` (**`80.0%`**) | `70` | `-0.69 -> +7.54` | `crossing_red` | `0 / 0` | **`1`** |
| `1795532625420...mp4` | `multi_approach` | `0` | `259 / 1145` (**`77.4%`**) | `33` | `-0.15 -> +0.21` | `crossing_red` | `0 / 0` | **`1`** |
| `1795532625428...mp4` | `two_way` | `0` | `104 / 543` (**`80.8%`**) | `13` | `-8.59 -> +19.25` | `crossing_red` | `0 / 0` | **`1`** |
| `cctv_6s_h264.mp4` | `multi_approach` | `0` | `13 / 319` (**`95.9%`**) | `45` | `-2.82 -> +119.94` | `crossing_red` | `0 / 0` | **`1`** |
| `Download.mp4` | `multi_approach` | `2` | Unconfirmed (`no_confirmed_gate`) | `N/A` | `N/A` | `no_confirmed_gate` | `0 / 0` | **`0`** |

### 3.2. Liên kết Signal tại thời điểm Crossing (`signal_crossing_association.csv`)

- **6/6 video dương tính** đều có `corridor_id = corridor_up_01`, `signal_at_crossing = "red"`, và `signal_window = ["red", "red", "red"]` truy xuất **tại đúng `crossing_frame_index`** (không lấy frame cuối).
- Thời điểm crossing chính xác: `388: 0.555s`, `398: 2.728s`, `410: 2.424s`, `420: 1.203s`, `428: 0.453s`, `cctv_6s_h264: 2.019s`.

### 3.3. Phân loại phương tiện tại sự kiện, OCR & Bằng chứng (`vehicle_classification_results.csv`, `evidence_results.csv`)

| Video | Track ID | Loại xe xác nhận | Trạng thái bảo vệ cơ giới | Plate Evidence (YOLO-C) | OCR Plate | Vehicle Crop | Plate Crop | Annotated | Original | Trạng thái |
|---|---|---|---|---|---|---|---|---|---|---|
| `1795532625388...mp4` | `1` | `car` | `VERIFIED_MOTOR_VEHICLE` | `True` | `UNKNOWN` | `True` | `True` | `True` | `True` | **PASS** |
| `1795532625398...mp4` | `2` | `car` | `VERIFIED_MOTOR_VEHICLE` | `True` | `UNKNOWN` | `True` | `True` | `True` | `True` | **PASS** |
| `1795532625410...mp4` | `2` | `car` | `VERIFIED_MOTOR_VEHICLE` | `False` *(từ chối `TẬP LÁI`)* | `UNKNOWN` | `True` | `False` | `True` | `True` | **PASS** |
| `1795532625420...mp4` | `2` | `car` | `VERIFIED_MOTOR_VEHICLE` | `True` | `UNKNOWN` | `True` | `True` | `True` | `True` | **PASS** |
| `1795532625428...mp4` | `1` | `car` | `VERIFIED_MOTOR_VEHICLE` | `True` | `UNKNOWN` | `True` | `True` | `True` | `True` | **PASS** |
| `cctv_6s_h264.mp4` | `5` | `motorcycle` | `VERIFIED_MOTOR_VEHICLE` | `True` | `UNKNOWN` | `True` | `True` | `True` | `True` | **PASS** |
| `Download.mp4` | `N/A` | `NONE` | `NO_EVENT` | `False` | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` | **PASS** |

> **Kiểm chứng ảnh trực quan (`before_after_screenshots/`):**
> - `398_before_unconfirmed_f78.jpg` vs `398_after_upload_api_f78.jpg`: sạch khung xanh rộng, sạch biển hiệu vỉa hè/xe xa, HUD sửa đúng `Đèn: RED`.
> - `1795532625398_21_after_confirmed_f82.jpg` và `cctv_6s_h264_after_confirmed_f45.jpg`: đường liền màu đỏ `Vạch dừng`, vùng đỏ trong suốt `Vùng vi phạm`, khung đỏ `Vượt đèn đỏ`, loại xe màu vàng, inset biển số phóng to, xe đối diện và xe ở xa hoàn toàn không bị đóng khung.

---

## 4. Trả lời 8 câu hỏi bắt buộc (Section XV)

1. **Vì sao vùng xanh hiện tại quá rộng?**
   - Do trước đây ở chế độ upload chưa xác nhận, `app.py` vẽ trực tiếp đa giác `road_roi` bao toàn mặt đường lên video đầu ra công khai; nay đã tách biệt vai trò: `road_roi` chỉ là ranh giới mặt đường nội bộ (chỉ vẽ khi bật `show_debug_overlay=True`), còn vùng thực thi thật sự là **Local Crossing Gate** cục bộ quanh vạch dừng (lọc bỏ `73.7%–95.9%` detections ngoài gate).
2. **Đã tách đúng đường 1 chiều / 2 chiều chưa?**
   - Đã tách: `classify_road_topology()` phân loại `one_way` (`410`), `two_way` (`388, 428`), `multi_approach` (`398, 420, cctv_6s_h264, Download`), không ép buộc khi thiếu dữ liệu; mỗi approach có `CorridorEnforcementBinding` và `CrossingGate` độc lập.
3. **Đã loại xe bên cạnh và đối diện chưa?**
   - Đã loại: trong chế độ confirmed có Crossing Gate, xe đi ngược chiều bên trái (`398`), xe phía xa/đối diện và xe đỗ vỉa hè (`cctv_6s_h264`, `388`) bị chặn ngay trước `TrackLedger` và `ViolationEngine` (`73.7%–95.9%` bị loại).
4. **Stop-line thực tế nằm ở đâu?**
   - Mỗi approach dùng đúng đoạn 2 đầu mút vạch dừng thật trên làn đang xét (`388: [230,628,975,628]`, `398: [500,660,995,660]`, `410: [610,645,1030,645]`, `420: [525,655,1010,655]`, `428: [615,675,1025,675]`, `cctv_6s: [270,475,635,475]`), không dùng crosswalk, không vẽ ngang toàn frame.
5. **Crossing Gate hoạt động ra sao?**
   - Duy trì 3 dải cục bộ quanh đoạn vạch dừng (pre-line strip, stop-line segment, post-line strip), dùng khoảng cách có dấu `signed_distance` và tham số đoạn `segment_param` (hỗ trợ mọi hướng và vạch nghiêng, không dùng global Y); yêu cầu `first_side=="pre"`, `pre_count>=2`, vector chuyển động đúng `allowed_direction`, và kế thừa lịch sử qua `inherit_track()` khi `TrackLedger` hợp nhất ID switch.
6. **Đèn đỏ có được xác định đúng tại timestamp crossing không?**
   - Có. `CrossingGate.observe_signal(frame_index, signal_state)` ghi lịch sử đèn từng frame và `signal_at(crossing_frame_index)` truy xuất đúng cửa sổ `[crossing_frame - 2 .. crossing_frame]` (`["red", "red", "red"]` trên cả 6/6 video dương tính; nếu có `green` trong cửa sổ trước crossing thì tuyệt đối không tính vượt đèn đỏ).
7. **Có phát hiện được phương tiện thật sự vượt đèn đỏ trên luồng upload không?**
   - Trên luồng upload **có xác nhận hình học approach**: phát hiện chính xác **6/6** video dương tính và **0** false positives trên `Download.mp4`.
   - Trên luồng upload **công khai tự động hoàn toàn chưa xác nhận (`NEEDS_CONFIRMATION`)**: hệ thống giữ trung thực fail-closed (`0` vi phạm giả, thông báo `geometry_review.needs_confirmation=true`), vì YOLO-D + Hough + `background_paint` chưa đủ độ tin cậy tự động chốt stop-line toàn cục trên 6 video có vạch mờ/bị xe che (giới hạn dữ liệu thực tế, không tự bịa vạch dừng).
8. **YOLO-A, YOLO-C và OCR có được kích hoạt đúng sự kiện không?**
   - Có. Chỉ sau khi `CrossingGate` + `ViolationEngine` xác nhận crossing lúc đèn đỏ, pipeline mới gọi `resolve_violation_plate_from_crops()` (YOLO-C + multi-frame Tesseract OCR) và `verify_vehicle_class_on_crops()` + `decide_event_vehicle()` (YOLO-A xác minh loại xe + chặn xe đạp không có biển số thành `EXCLUDED_NON_MOTOR_UNVERIFIED`).

---

## 5. Đánh giá 22 tiêu chí nghiệm thu (`TC01–TC22`)

| Mã TC | Mô tả tiêu chí | Kết quả | Bằng chứng |
|---|---|---|---|
| **TC01** | Road ROI không bị dùng nhầm thành detection scope cuối cùng | **PASS** | `app.py` lọc `outside_local_crossing_gate` trước `TrackLedger`; `road_roi` ẩn trên video thường |
| **TC02** | Phân biệt đường một chiều và hai chiều | **PASS** | `classify_road_topology()` + `crossing_gate_results.csv` (`410=one_way`, `388/428=two_way`) |
| **TC03** | Chỉ giám sát target approach được chọn | **PASS** | `CrossingGateRegistry` tạo gate riêng từng `corridor_id` |
| **TC04** | Không bắt xe ở đường đối diện | **PASS** | `1795532625398_21_after_confirmed_f82.jpg`, `cctv_6s_h264_after_confirmed_f45.jpg` |
| **TC05** | Không bắt xe trên vỉa hè/lề đường | **PASS** | `398_after_upload_api_f78.jpg` (biển xanh & xe máy vỉa hè biến mất) |
| **TC06** | Không nhận xe chạy ngang không thuộc approach | **PASS** | `CrossingGate._validate_crossing` + `test_task13b` PASS |
| **TC07** | Không phân loại xe đạp thành xe máy | **PASS** | `event_classifier.py` (`EXCLUDED_NON_MOTOR_UNVERIFIED` cho xe 2 bánh không có bằng chứng biển số YOLO-C) + unit tests |
| **TC08** | Stop-line xác định đúng đoạn | **PARTIAL** | Đúng 6/6 khi xác nhận approach; tự động hoàn toàn trên video upload có vạch mờ vẫn ở `NEEDS_CONFIRMATION` (fail-closed trung thực, không bịa) |
| **TC09** | Stop-line hiển thị bằng đường liền khi validated | **PASS** | Đường liền màu đỏ `Vạch dừng` trên `398_after_confirmed_f82.jpg` & `cctv_6s_h264_after_confirmed_f45.jpg`; ẩn nét đứt trên video thường |
| **TC10** | Violation Region đúng làn | **PASS** | `Vùng vi phạm` bán trong suốt màu đỏ đúng làn, không lấn làn đối diện |
| **TC11** | YOLO-B state khớp đúng signal/corridor | **PASS** | `signal_crossing_association.csv` (6/6 `red` tại crossing) + HUD `Đèn: RED` nhất quán trên `398_after_upload_api_f78.jpg` |
| **TC12** | Crossing history được duy trì trong local gate | **PASS** | `source/crossing_gate.py` (`pre_line_strip` / `post_line_strip`, `inherit_track`, `test_task14f_crossing_gate.py`) |
| **TC13** | Xác nhận crossing theo contact point và hướng | **PASS** | `signed_distance` + `segment_param` + `travel` vector (hỗ trợ vạch nghiêng, không dùng global Y) |
| **TC14** | Chỉ crossing lúc RED mới tạo vi phạm | **PASS** | `CrossingGate` + `ViolationEngine` + 16 unit tests `test_task14f_crossing_gate.py` |
| **TC15** | YOLO-A phân loại phương tiện khi có crossing event | **PASS** | `verify_vehicle_class_on_crops()` chạy trên bộ crop sự kiện, `vehicle_classification_results.csv` (6/6 `VERIFIED_MOTOR_VEHICLE`) |
| **TC16** | YOLO-C crop biển số đúng phương tiện | **PASS** | `evidence_results.csv` (`5/6` có `plate_crop`, `410` từ chối đúng `TẬP LÁI`) |
| **TC17** | Evidence đầy đủ | **PASS** | `6/6` có đủ `vehicle_crop`, `annotated`, `original` gắn cùng `violation_id` |
| **TC18** | Result UI chỉ hiển thị vi phạm | **PASS** | `templates/index.html` (`Violation-Only Table`, `Không phát hiện phương tiện vượt đèn đỏ.`) |
| **TC19** | Không hiển thị pipeline debug công khai | **PASS** | `#analysisSummary` chỉ hiển thị thông tin debug khi `adminView === true` |
| **TC20** | Live Camera Admin configuration hoạt động độc lập | **PASS** | `_LIVE_GATE_CACHE` gắn theo `(session_id, camera_id, config_version)` + `test_admin_features` PASS |
| **TC21** | Upload AutoGeometry hoạt động độc lập | **PASS** | `/api/upload` trên `398` không dùng ROI từ camera khác, trả `geometry_review` độc lập |
| **TC22** | Không regression các trường hợp dương tính của 14D/14E | **PASS** | `6/6` dương tính PASS, `0` false positives trên `Download.mp4`, **325/325 unit/integration tests PASS** (`final_test_results.txt`) |

---

## 6. Giới hạn trung thực còn tồn tại
1. **Tự động chốt Stop-line trên video upload công khai:** do YOLO-D trên bộ 6 video Đắk Lắk/CCTV có độ tin cậy thấp (`0.01–0.40`) và vạch dừng mờ hoặc bị xe che, AutoGeometry (kết hợp YOLO-D + Hough + `background_paint`) vẫn giữ trạng thái `NEEDS_CONFIRMATION` (fail-closed) thay vì tự động tạo vi phạm khi chưa có xác nhận approach/stop-line.
2. **Độ phân giải biển số trên 6 video CCTV nén thấp:** ảnh crop biển số rất nhỏ/mờ nên OCR giữ trung thực `UNKNOWN` (không bịa biển số), trong khi vẫn lưu đủ 4 ảnh chứng cứ và hồ sơ vi phạm.
3. **Checkpoint YOLO-A chưa có lớp `bicycle` riêng:** bảo vệ xe đạp được thực thi bằng quy tắc yêu cầu bằng chứng biển số YOLO-C cho xe 2 bánh (`EXCLUDED_NON_MOTOR_UNVERIFIED`), tránh gắn nhầm xe đạp thành xe máy nhưng đồng thời loại bỏ xe máy mất biển số hoàn toàn khỏi hồ sơ tự động.
