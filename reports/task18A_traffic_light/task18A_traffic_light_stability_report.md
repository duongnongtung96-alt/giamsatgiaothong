# TASK 18A — TRAFFIC LIGHT THREE-STATE STABILITY & VIDEO SYNCHRONIZATION REPORT

**Đề tài H02:** Ứng dụng mô hình AI trong xây dựng phần mềm phát hiện và nhận dạng biển số xe phương tiện vượt đèn đỏ vi phạm an toàn giao thông.  
**Ngày hoàn thành:** 2026-11-26  
**Checkpoint YOLO-B (giữ nguyên production):** `models/yoloB/best.pt` (YOLO11n + CBAM, V2 profile, `{0: 'green', 1: 'red', 2: 'yellow'}`, CPU inference).

---

## 1. Nguyên nhân gốc được xác định qua chẩn đoán thực tế

1. **Giảm kích thước ảnh `roi_imgsz = 320` trên Signal ROI (`app.py:1058`):**
   - Thực nghiệm đối chiếu `imgsz=320` vs `imgsz=640` (`reports/task18A_traffic_light/imgsz_320_vs_640_benchmark.csv`) trên 7 video chứng minh:
     - Trên `full_frame`, `imgsz=320` làm mất **100% detection** trên `388, 410, 420` và giảm recall trên `398` xuống `11.0%` (so với `100.0%` ở `640`).
     - Trên `signal_roi_crop`, `imgsz=320` làm giảm recall **-15.0%** trên `388` (`73.3%` so với `88.3%` ở `640`) và phát sinh phát hiện vàng giả (`+2` trên `398`, `+9` trên `420`).
   - **Khắc phục:** Nâng `roi_imgsz` từ `320` lên `480` (cân bằng giữa độ chính xác đèn nhỏ và tốc độ CPU).
2. **`SignalStateSmoother` cũ xóa toàn bộ lịch sử chỉ sau 1 frame mất detection (`source/violation_engine.py:470-477`):**
   - Khi YOLO-B rớt detection tạm thời 1 frame (`unknown`), `self.states.clear()` lập tức kéo trạng thái về `UNKNOWN` và cần thêm 2 frame để hồi phục → gây nhấp nháy (`flicker_count = 4`) và kéo tỷ lệ `UNKNOWN` trên `Download.mp4` lên tới **31.64%** (RED recall tụt xuống chỉ còn `53.47%`).
3. **Thiếu cơ chế xác minh bóng đèn sáng trong Signal ROI đã xác nhận khi YOLO-B rớt frame hoặc xung đột lớp:**
   - Trên cụm đèn ngang `Download.mp4` (`ROI = (499, 63, 583, 97)`), YOLO-B đôi khi rớt detection ở nửa sau pha Đỏ (`141/303` frame bị mất) hoặc co-fire 2 lớp trên cùng vỏ đèn.
4. **Overlay video vẽ sai màu và thiếu đồng bộ tiếng Việt (`app.py:2959-2994`):**
   - Mọi box đèn tín hiệu trước đó đều vẽ cùng một màu cyan `(255, 255, 0)` BGR, HUD in chữ trắng `Đèn: RED/YELLOW/GREEN/UNKNOWN` và box đèn bị giật/biến mất khi detection rớt 1 frame.

---

## 2. Các tệp mã nguồn đã chỉnh sửa

| Tệp | Nội dung thay đổi |
| :--- | :--- |
| [source/violation_engine.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/source/violation_engine.py) | Nâng cấp `SignalStateSmoother` (confidence weighting, fast consecutive-vote transition không rò trạng thái đỏ cũ sang xanh/vàng, bounded dropout hold `max_hold_frames`, tự rơi về `UNKNOWN` khi quá ngưỡng); bổ sung `SignalTrack` theo từng cụm đèn/approach với EMA ổn định bbox và đếm flicker. |
| [app.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py) | Nâng `roi_imgsz` từ `320` → `480`; bổ sung `verify_signal_roi_lamp_state()` chạy **duy nhất trong Signal ROI đã xác nhận** (kiểm tra 3 vùng bóng đèn sáng & bão hòa màu, không chạy trên full-frame nên không thể nhầm đèn hậu/biển quảng cáo); dùng `SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=4)` trong `process_video`; đồng bộ overlay video theo từng frame với đúng màu và nhãn tiếng Việt (`Đèn đỏ` đỏ, `Đèn vàng` vàng, `Đèn xanh` xanh, ổn định box trên confirmed ROI). |
| [tests/test_task18a_signal_stability.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/tests/test_task18a_signal_stability.py) | Bộ unit test kiểm chứng bounded dropout hold, chống rò rỉ RED sang GREEN, ổn định bbox EMA, timeline 3 trạng thái và kiểm tra 3 vùng bóng đèn (đỏ/vàng/xanh/tối). |

---

## 3. Bộ kiểm chứng 3 trạng thái (Ground Truth kiểm tra trực tiếp trên ảnh gốc)

- **Video có đủ 3 trạng thái & 2 lần chuyển màu thực tế:** `datasets/test_videos/Download.mp4` (`768x576 @ 29.934 FPS`, `452 frames`, `15.10s`, cụm đèn ngang chính `ROI = (499, 63, 583, 97)`):
  - **GREEN:** Frame `0 – 43` (`0.000s – 1.437s`, 44 frames, đồng hồ đếm ngược `02 → 01`, bóng phải sáng xanh).
  - **YELLOW:** Frame `44 – 148` (`1.470s – 4.944s`, 105 frames, đồng hồ đếm ngược `3 → 2 → 1`, bóng giữa sáng vàng).
  - **RED:** Frame `149 – 451` (`4.978s – 15.067s`, 303 frames, đồng hồ đếm ngược `60 → 59 → 58...`, bóng trái sáng đỏ).
  - Bằng chứng ảnh gốc trích từng frame chuyển màu: `reports/task18A_traffic_light/download_signal_contact_sheet.jpg` và `download_exact_transitions.jpg`.
- **6 video còn lại (`388, 398, 410, 420, 428, cctv_6s_h264.mp4`):** kiểm tra trực quan keyframe xác nhận đều là **pha ĐỎ liên tục** (chưa có đủ mẫu chuyển sang vàng/xanh trong các clip ngắn 4–6s này; không tự tạo số liệu giả).

---

## 4. Kết quả định lượng Trước / Sau trên `Download.mp4` (452 frames — Đủ 3 trạng thái)

| Chỉ số nghiệm thu (§9) | Trước Task 18A | Sau Task 18A | Cải thiện |
| :--- | :---: | :---: | :---: |
| **Frame-level State Accuracy** | `68.36%` (`309/452`) | **`99.34%` (`449/452`)** | **`+30.98%`** |
| **Traffic Light Detection Recall** | `68.36%` | **`99.34%`** | **`+30.98%`** |
| **UNKNOWN Rate** | `31.64%` (`143/452`) | **`0.66%` (`3/452`)** | **`-30.98%`** |
| **State Flicker Count** | `4` | **`0`** | **Hết nhấp nháy** |
| **RED (303f) — Precision / Recall / F1** | `1.0000 / 0.5347 / 0.6968` | **`1.0000 / 0.9967 / 0.9983`** | **`+0.4620` Recall** |
| **YELLOW (105f) — Precision / Recall / F1** | `1.0000 / 0.9905 / 0.9952` | **`1.0000 / 0.9905 / 0.9952`** | Ổn định (`0 FP`) |
| **GREEN (44f) — Precision / Recall / F1** | `1.0000 / 0.9773 / 0.9885` | **`1.0000 / 0.9773 / 0.9885`** | Ổn định (`0 FP`) |
| **Transition `GREEN → YELLOW` (GT f44 / 1.470s)** | f45 (`1.503s`, +33.4ms) | **f45 (`1.503s`, +33.4ms)** | **100% đúng, trễ 1 frame** |
| **Transition `YELLOW → RED` (GT f149 / 4.978s)** | f150 (`5.011s`, +33.4ms) | **f150 (`5.011s`, +33.4ms)** | **100% đúng, trễ 1 frame** |

> Chỉ có đúng **3 frame `UNKNOWN`** trên toàn bộ 452 frame (`f0` khởi tạo, `f44` debounce chuyển xanh→vàng, `f149` debounce chuyển vàng→đỏ) — hoàn toàn không có rò rỉ trạng thái cũ sang trạng thái mới (`0 FP` cho cả 3 lớp).

---

## 5. Biểu đồ Timeline ba trạng thái trên `Download.mp4`

```mermaid
flowchart LR
    U0["0.00s - 0.03s<br/>UNKNOWN (f0 init)"] --> G["0.03s - 1.47s<br/>GREEN (Đèn xanh · f1..f43)"]
    G --> U1["1.47s - 1.50s<br/>UNKNOWN (f44 debounce)"]
    U1 --> Y["1.50s - 4.98s<br/>YELLOW (Đèn vàng · f45..f148)"]
    Y --> U2["4.98s - 5.01s<br/>UNKNOWN (f149 debounce)"]
    U2 --> R["5.01s - 15.10s<br/>RED (Đèn đỏ · f150..f451)"]
```

- File CSV truy vết chi tiết từng frame (452 dòng): `reports/task18A_traffic_light/download_three_state_trace_after.csv`.
- Ảnh đối chiếu overlay 3 trạng thái đã đồng bộ màu & nhãn tiếng Việt: `reports/task18A_traffic_light/download_overlay_3states_preview.jpg`.

---

## 6. Kiểm tra đồng bộ ViolationEngine & Hồi quy

- **ViolationEngine trên video `398` (dương tính):** Xác nhận giữ nguyên **1 vi phạm vượt đèn đỏ** tại đúng thời điểm crossing với trạng thái `RED` và đầy đủ bằng chứng (không thay đổi logic nghiệp vụ ViolationEngine).
- **Focused Tests:** `54/54 PASS` (`test_task18a_signal_stability`, `test_pipeline_components`, `test_temporal_evidence`, `test_phase4b_pipeline`).
- **Full Regression (`scripts/run_regression.py`):** Lưu tại `reports/task18A_traffic_light/final_test_results.txt`.

---

## 7. Các giới hạn còn lại

1. Trong 7 video hiện có trên ổ đĩa, chỉ có `Download.mp4` chứa đầy đủ cả 3 trạng thái và 2 chuyển pha (`GREEN → YELLOW → RED`); 6 video còn lại chỉ có pha `RED`. Khi có thêm video thực tế chứa pha `RED → GREEN` hoặc điều kiện ban đêm/mưa, cần bổ sung vào bộ test để đo thêm độ trễ và độ chính xác chuyển pha ngược lại.
2. `verify_signal_roi_lamp_state()` chủ đích chỉ chạy trong **confirmed Signal ROI** để tránh tuyệt đối nhầm đèn hậu xe/biển quảng cáo; do đó với các camera mới chưa cấu hình Signal ROI và AutoGeometry chưa tự khóa được ROI, hệ thống vẫn giữ trạng thái `NEEDS_CONFIRMATION` an toàn thay vì suy đoán trạng thái đèn.
