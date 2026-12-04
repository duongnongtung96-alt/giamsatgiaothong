# 05 – VIOLATION LOGIC & VISUALIZATION FORENSIC AUDIT

Tài liệu này truy vết chi tiết 100% từ source code thực tế tại `source/violation_engine.py`, `source/crossing_gate.py` và `app.py`.

---

## 1. Xác định vượt vạch dừng (Stop Line Crossing — Trả lời 10 câu hỏi bắt buộc)

| # | Câu hỏi kiểm toán | Kết luận thực tế từ code | File & Dòng code |
|---|---|---|---|
| 1–2 | Sử dụng tọa độ nào của bounding box? | **Điểm đáy-giữa (bottom-center / road-contact point)**: `anchor = ((x1 + x2) / 2.0, float(y2))`. Với xe bản rộng (`bw >= 120px`) đi sát mép đầu mút vạch dừng, kiểm tra bổ sung 2 điểm bánh xe trong (`x1 + 0.25*bw`, `x1 + 0.75*bw` tại `y2`). | `source/violation_engine.py:L259-L261`, `L313-L320`; `source/crossing_gate.py:L185-L191` |
| 3 | Stop line biểu diễn bằng gì? | **Đoạn thẳng hữu hạn có hướng** xác định bởi 2 điểm đầu mút `(p1=(x1,y1), p2=(x2,y2))` kèm vector pháp tuyến `normal` chỉ từ vùng trước vạch (`sd < 0`) sang sau vạch (`sd >= 0`). | `source/crossing_gate.py:L139-L152`; `source/violation_engine.py:L88-L125` (`StopLineConfig`) |
| 4 | Cách tính xe đã vượt qua vạch? | Nội suy tuyến tính điểm giao khi khoảng cách có dấu chuyển dấu `previous_distance < 0.0 <= distance` (`fraction = -previous_distance / (distance - previous_distance)`), chiếu điểm giao lên đoạn vạch dừng (`0 <= projection <= 1`), rồi đòi hỏi vượt ngưỡng trễ **hysteresis** `distance >= margin` (mặc định `hysteresis_px = 8`). | `source/violation_engine.py:L298-L321`, `L385`; `source/crossing_gate.py:L290-L307` |
| 5 | Có xét hướng chuyển động không? | **CÓ.** Cả `VehicleZoneFilter` (`direction_allowed`), `UnifiedSpatialModel` (`direction_relation`), lẫn `CrossingGate._validate_crossing()` (`(mx*tx + my*ty) >= 0.5*mnorm` và `step_along > 0`) đều bắt buộc xe di chuyển đúng hướng lưu thông cho phép; xe đi ngược chiều hoặc cắt ngang (`opposite_direction`, `cross_traffic`) bị gọi `forget_track()`. | `source/crossing_gate.py:L300-L305`; `app.py:L3924-L3929` |
| 6 | Có dùng trạng thái trước & sau vượt vạch không? | **CÓ.** Xe phải được **nạp trạng thái chờ (`armed`)** ở phía trước vạch (`distance < -margin` trong `ViolationEngine`, `first_side == "pre"` và `pre_count >= 2` trong `CrossingGate`), sau đó tiến qua vạch vào vùng `post_line_violation_region` (`distance >= margin`). Nếu quay lại trước vạch trước khi xác nhận (`distance < 0.0`), lần thử bị hủy (`L358-L366`). | `source/violation_engine.py:L285`, `L358-L385`; `source/crossing_gate.py:L282-L299` |
| 7 | Có sử dụng tracking trajectory không? | **CÓ.** Sử dụng lịch sử điểm đáy-giữa nhiều frame liên tiếp qua `CrossingGate._tracks[tid].obs` (deque), `VehicleTrackLedger`, và `ViolationEngine.history[tid]` (tối thiểu `seen_frames >= 2`). | `source/crossing_gate.py:L286`; `source/violation_engine.py:L386-L387` |
| 8 | Có xét Monitoring Region không? | **CÓ.** Bắt buộc xe thỏa `spatial_allows_violation` trong `UnifiedSpatialModel` (thuộc Road ROI, Lane/Corridor hợp lệ, liên kết `signal_roi` & `stop_line`) và kiểm tra `in_post_line_region` (Zone 3 `post_line_violation_region`). | `app.py:L3870-L3885`; `source/violation_engine.py:L372-L385` |
| 9 | Có xử lý xe đã vượt vạch trước khi bắt đầu giám sát không? | **CÓ.** Xe xuất hiện lần đầu ở phía sau vạch có `armed = False` (`ViolationEngine`) và `first_side = "post"` (`status = "started_after_line_no_crossing_history"` trong `CrossingGate`), nên **không bao giờ** bị phạt. | `source/violation_engine.py:L285`; `source/crossing_gate.py:L281-L284`, `L296-L297` |
| 10 | Có chống tạo sự kiện lặp không? | **CÓ (3 lớp).** (1) `crossing_consumed = True` & `recorded = True` theo `track_id`; (2) `recorded_journeys` theo `vehicle_journey_id` (chống lặp cả khi ByteTrack đổi ID); (3) `CrossingGate.state.emitted = True`; (4) `compute_event_dedup_key()` ở tầng SQLite. | `source/violation_engine.py:L388-L391`, `L463`, `L471`; `source/crossing_gate.py:L262`; `source/violation_record_service.py:L127` |

---

## 2. Biểu thức logic xác nhận vi phạm đèn đỏ (Trả lời câu hỏi trọng tâm)

> **Hỏi: Có phải cứ xe vượt Stop Line là hệ thống tạo sự kiện vi phạm không?**  
> **Đáp: KHÔNG.**

Trích xuất biểu thức logic thực tế kết hợp từ `app.py:L3870-L4025`, `source/violation_engine.py:L128-L137`, `L385-L405` và `source/crossing_gate.py:L294-L355`:

```python
# 1. Điều kiện không gian & liên kết hình học (app.py:L3879-L3885)
spatial_allows_violation = (
    spatial_assessment.enforcement_eligible
    and spatial_assessment.violation_eligible
    and signal_binding_ok
    and stopline_binding_ok
)

# 2. Điều kiện vượt vạch vật lý có hysteresis & nằm trong Zone 3 (source/violation_engine.py:L385)
crossed = (
    crossing_detected                # armed ở trước vạch + previous_distance < 0 <= distance + hits_segment
    and not consumed                 # vạch chưa bị tiêu thụ trước đó
    and distance >= margin           # vượt quá hysteresis (mặc định 8px)
    and in_post_line_region          # nằm trong post_line_violation_region (Zone 3)
)

# 3. Trạng thái đèn ĐÓNG BĂNG tại đúng frame cắt vạch (source/violation_engine.py:L336-L342)
crossing_signal = (
    current_signal
    if (current_signal in {"red", "green", "yellow"}
        and current_signal == previous_signal
        and _signal_consistent_across_gap(prev_frame_idx, curr_frame_idx, current_signal))
    else "unknown"
)

# 4. Quyết định của ViolationEngine (source/violation_engine.py:L128-L136 & L400-L405)
should_record = (
    bool(direction_allowed)
    and crossed
    and not already_recorded         # chưa ghi theo track_id và chưa thuộc recorded_journeys
    and (seen_frames >= 2)           # track ổn định
    and (crossing_signal == "red")   # CHỈ ĐÈN ĐỎ (green / yellow / unknown => False!)
)

# 5. Xác nhận kép bởi CrossingGate cục bộ (app.py:L3956-L3968)
# Bắt buộc gate_candidate tồn tại và gate_candidate.is_red_light_crossing == True
# (first_side == "pre", pre_count >= 2, hướng di chuyển đúng, đèn tại frame cắt là RED).

# 6. Lọc đối tượng phi cơ giới trên crop sự kiện (app.py:L4002-L4024)
# Nếu decide_event_vehicle() đánh dấu excluded == True => should_violate = False.
```

---

## 3. Vòng đời sự kiện vi phạm (Violation Event Lifecycle)

Trạng thái máy trạng thái Task 30 trong `ViolationEngine.evaluate()` (`source/violation_engine.py:L407-L445`):
1. `TRACKED` (`seen_frames < 2`, `distance < 0`) → `APPROACHING_STOP_LINE` (`distance < -25px`) → `NEAR_STOP_LINE` (`-25px <= distance < 0`).
2. `CROSSED_STOP_LINE` (`crossing_pending_direction`: đã cắt vạch nhưng đang chờ xác nhận hướng chuyển động; `crossing_signal` & `crossing_timestamp` đã được đóng băng).
3. Phân nhánh kết thúc khi tiêu thụ crossing (`crossing_consumed = True`):
   - `VIOLATION_CONFIRMED` (`should_record == True`, đèn `red` + hướng hợp lệ)
   - `NOT_VIOLATION` (đèn `green` hoặc `yellow` lúc vượt vạch, hoặc xe đi sau vạch không có crossing)
   - `NEEDS_REVIEW` (vượt vạch khi đèn `unknown` hoặc thiếu xác minh hướng)
4. **Trình tự thực thi ngay khi `should_violate == True` (`app.py:L3979-L4120`):**
   - Bước A (`L3980-L4000`): Gọi `resolve_violation_plate_from_crops()` → chạy **YOLO-C** (`conf=0.18`) trên bộ đệm crop của đúng xe đó → chạy **Tesseract OCR** (`ocr_plate_details`) → kiểm chứng cú pháp (`plate_validator.py`).
   - Bước B (`L4002-L4027`): Chạy `verify_vehicle_class_on_crops()` & `decide_event_vehicle()`. Nếu bị loại là phi cơ giới, hủy sự kiện (`should_violate = False`).
   - Bước C (`L4088-L4120`): Khởi tạo dict sự kiện chứa `crossing_timestamp_seconds`, `confirmation_timestamp_seconds`, `crossing_signal_state`, `plate`, `ocr_details`, `plate_crop`, `best_vehicle_crop`.
   - Bước D (Persistence — tách biệt theo nguồn):
     - **Manual Upload (`source_mode="upload"`, `app.py:L6313`):** `persist_events=False` → **KHÔNG lưu SQLite**, chỉ gán mã sự kiện tạm trong phiên để hiển thị kết quả phân tích AI.
     - **Live Camera (`source_mode="camera"`, `app.py:L4440-L4462`):** Stage bộ 4 ảnh bằng chứng nguyên tử (`stage_evidence_bundle`) → gọi `record_violation()` ghi 1 bản ghi vào bảng `violations` (cấp `id` tự tăng `INTEGER PRIMARY KEY AUTOINCREMENT`).

---

## 4. Kiểm toán Bounding Box vi phạm & Hiển thị (Trả lời 10 câu hỏi bắt buộc)

| # | Câu hỏi kiểm toán | Kết luận thực tế từ code | File & Dòng code |
|---|---|---|---|
| 1 | Có bounding box riêng cho trạng thái vi phạm không? | **CÓ.** Hàm vẽ chuyên biệt cho xe đã xác nhận vi phạm vẽ khung chữ nhật đỏ dày `3px` có padding mở rộng `9%` bao trọn xe + chấm đỏ-trắng tại điểm đáy-giữa `(cx_pt, raw_y2)`. | `app.py:L1465-L1503` |
| 2–3 | Bounding box có đổi màu sau khi xác nhận không? Module nào quyết định? | **CÓ.** Quyết định trực tiếp trong `app.py` (`L1500` vẽ màu BGR `(0, 0, 255)` = **ĐỎ** cho xe vi phạm; xe thường dùng màu xanh/xám phân biệt; bbox biển số trên frame vi phạm vẽ màu vàng `(0, 255, 255)` tại `L1511`). | `app.py:L1500`, `L1511` |
| 4 | Có hiển thị nhãn VIOLATION không? | **CÓ.** Trên khung xe vẽ nhãn nền tối viền đỏ: dòng 1 `"Vượt đèn đỏ · ID: <track_id>"` (`L1520`), dòng 2 loại phương tiện màu vàng (`L1521`, `L1537`); ở góc trên frame xác nhận vẽ thêm banner `"RED-LIGHT VIOLATION · PHƯƠNG TIỆN VƯỢT ĐÈN ĐỎ"` (`L4032`). | `app.py:L1514-L1538`, `L4030-L4046` |
| 5 | Có hiển thị Track ID không? | **CÓ** trên video/ảnh chú thích (`"Vượt đèn đỏ · ID: <track_id>"` tại `L1517-L1520` và banner `Track <id>` tại `L4041`). Trên **giao diện modal chi tiết hồ sơ web**, dòng `Corridor / Track` đã được loại bỏ theo Task 36 (`templates/index.html`). | `app.py:L1517-L1520`, `L4041`; `templates/index.html:L472`, `L877` |
| 6 | Có vẽ stop line trên video không? | **CÓ**, khi vạch dừng đã được xác nhận (`AUTO_CONFIRMED` / `ADMIN_CONFIRMED` / camera zone configured). Khi `NEEDS_CONFIRMATION` (chưa xác nhận), không vẽ vạch dừng chính thức. | `app.py:L4500-L4590`, `source/media_analysis.py:L3957` |
| 7 | Có hiển thị trạng thái đèn giao thông không? | **CÓ**, vẽ khung đèn và trạng thái đã làm mượt (`Đèn đỏ / Đèn xanh / Đèn vàng / Chưa rõ`) trên video đầu ra và trong banner sự kiện. | `app.py:L3390-L3450`, `L4041` |
| 8 | Khi sự kiện chưa được xác nhận, giao diện hiển thị thế nào? | Video hiển thị xe bình thường (không có khung đỏ vi phạm, không có banner đỏ, không gọi YOLO-C/OCR); giao diện web hiển thị thông báo `"Chưa có dữ liệu vi phạm vượt đèn đỏ."` (`templates/index.html:L144`). | `templates/index.html:L144`, `L478-L480` |
| 9 | Khi sự kiện đã được xác nhận, giao diện hiển thị thế nào? | Trên video: khung đỏ dày + nhãn `"Vượt đèn đỏ"` + (chỉ khi OCR nhận diện được biển hợp lệ hoặc bật Debug) ô ảnh phóng to biển số `OCR: <plate>` (`L1543`). Trên web: thanh cảnh báo đỏ `#analysisViolationAlert`, bảng tóm tắt sự kiện và modal xem 4 ảnh bằng chứng (`templates/index.html:L145`, `L470-L495`). | `app.py:L1539-L1560`; `templates/index.html:L145`, `L454-L473` |
| 10 | Ảnh bằng chứng có khác video realtime không? | **CÓ.** Hệ thống lưu riêng **4 tệp ảnh độc lập**: (1) `original_frame_*.jpg` — ảnh gốc **hoàn toàn chưa vẽ chú thích**, (2) `evidence_path` — ảnh toàn cảnh **có chú thích vi phạm**, (3) `vehicle_crop_path` — ảnh cắt phương tiện rõ nhất, (4) `plate_crop_path` — ảnh cắt biển số. | `app.py:L4440-L4458`, `L5437-L5470`; `source/violation_record_service.py:L194` |
