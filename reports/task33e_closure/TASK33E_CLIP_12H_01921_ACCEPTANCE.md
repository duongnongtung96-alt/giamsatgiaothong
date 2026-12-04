# TASK 33E — BÁO CÁO NGHIỆM THU VIDEO DEMO `Clip-12H-019.21-Vuot.mp4`

**Ngày nghiệm thu:** 28/11/2026  
**Kiến trúc:** Hybrid YOLO11n + CBAM (Layer 17) gồm đầy đủ 4 mô hình `YOLO-A`, `YOLO-B`, `YOLO-C`, `YOLO-D` (giữ nguyên 4 checkpoint gốc `models/yoloA..D/best.pt`).  
**Kết luận tổng thể:** **`PARTIAL`** (Đạt trọn vẹn 4 mô hình: Đèn đỏ đa khía cạnh `328/328` frame + `0` FP xe qua đèn vàng + YOLO-D vạch dừng + ByteTrack `Track ID 5` liên tục 146 frame + CrossingGate/ViolationEngine xác nhận đúng ô tô màu xanh vượt đèn đỏ tại `t=5.965s` + YOLO-C bắt đúng biển số không nhầm số điện thoại `0970.980.116` + 4/4 bằng chứng + SQLite; **còn thiếu:** OCR tự động trong luồng E2E vẫn giữ fail-closed `UNKNOWN` ở ngưỡng tin cậy nghiêm ngặt và Browser Acceptance đang chờ đăng nhập Admin trên Chrome).

---

## 1. Thông số video đầu vào

- **Đường dẫn xác nhận:** `datasets/test_videos/Clip-12H-019.21-Vuot.mp4`
- **Độ phân giải:** `1572 × 1080`
- **FPS:** `29.88`
- **Tổng số frame:** `358`
- **Thời lượng:** `11.98 giây`
- **Biển số ứng viên (theo tên file & đối chiếu trực quan khung hình `f160/f164`):** `12H-019.21` (ô tô màu xanh VinFast taxi, biển nền vàng 1 dòng; trên cốp có dòng số điện thoại màu vàng `0970.980.116`).

---

## 2. Các frame / timecode quan trọng

| Mốc sự kiện | Frame | Timecode | Diễn biến thực tế |
|---|---:|---:|---|
| Đèn vàng đầu clip | `f0–f27` | `0.00s–0.90s` | Đèn chuyển vàng (`28` frame); xe ô tô đầu tiên (`Track ID 2`) vượt vạch lúc `f8` (`0.266s`) khi đèn vàng → `crossing_yellow` (**không báo vi phạm giả**). |
| Đèn đỏ bật sáng | `f28–f357` | `0.94s–11.98s` | Đèn đỏ hình tròn bật sáng liên tục (`328` frame) đồng thời mũi tên xanh rẽ phải (`→`) sáng ở tầng dưới. |
| Ô tô màu xanh tiếp cận | `f137–f178` | `4.59s–5.96s` | `Track ID 5` đi thẳng từ dưới lên trong làn giám sát (`pre_observations = 42`). `f140–f150` biển bị chóa đèn pha trắng; `f154–f170` (`5.15s–5.69s`) biển nền vàng rõ nét nhất (`12H-019.21`). |
| Vượt vạch dừng | `f179` | `5.965s` | Điểm tiếp xúc đáy-giữa cắt qua đoạn vạch dừng `[610, 588, 1025, 588]` (`signed_distance: -1.11 → +3.29`, `segment_param = 0.557`), trạng thái đèn lúc vượt: `RED`. |
| Xác nhận vi phạm | `f180` | `6.023s` | Vượt qua vùng trễ (`after_signed_distance = +9.56 px`) → `ViolationEngine` xác nhận `VIOLATION_CONFIRMED`, kích hoạt `YOLO-C` và lưu 4/4 chứng cứ vào SQLite. |

---

## 3. Output YOLO-A (Phát hiện & Theo dõi phương tiện)

- Trong 358 frame (vùng làn xác nhận): `242` vehicle detections, `2` track chính độc lập không trộn lẫn với các xe ở giao lộ phía xa:
  - `Track ID 2` (`car`, `f0..95`, `96` detections): vượt đèn vàng tại `f8` → `NOT_VIOLATION`.
  - `Track ID 5` (`car`, `f137..284`, `146` detections): **ô tô màu xanh mục tiêu**, đi thẳng từ `y2=871` → `y2=428`, không đổi ID khi qua vạch dừng.

---

## 4. Output YOLO-B & Phân tích cụm đèn đa khía cạnh (Đỏ tròn + Mũi tên xanh phải)

- **Lỗi gốc trước khi sửa:** YOLO-B phát hiện cả cụm đầu đèn dọc `[1198, 241, 1274, 407]` như 1 bounding box duy nhất và gán nhãn `green` (`60` lần, `max_conf = 0.5968`) do mũi tên xanh tầng dưới sáng mạnh, ghi đè hoàn toàn đèn đỏ tròn tầng trên.
- **Giải pháp tổng quát đã triển khai (`analyze_signal_head_aspects` trong `app.py`):**
  - Tách đầu đèn dọc trong `signal_roi` thành 3 tầng (`top/mid/bot`), nhận diện đồng thời hào quang đỏ LED ban đêm ở tầng trên và hình thái lõi sáng mũi tên (`solidity` + độ bất đối xứng bề rộng trái/phải) ở tầng dưới.
  - Kết quả đo thực tế tại `f160` (`reports/task33e_closure/signal_head_f160.png`):
    ```json
    {
      "multi_aspect": true,
      "circular": "red",
      "right_arrow": "green",
      "arrow_direction": "right",
      "movement_signals": { "straight": "red", "right_turn": "green" }
    }
    ```
  - Thống kê toàn bộ 358 frame sau khi sửa: **`yellow: 28`, `red: 328`, `unknown: 2`, `green: 0`** — mũi tên xanh rẽ phải không còn ghi đè đèn đỏ hướng đi thẳng.

---

## 5. False detections từ biển báo & đèn trang trí

- Phiên quét toàn khung hình (`phase1_analysis.json`) ghi nhận các điểm gây nhiễu ngoài đầu đèn chính: biển báo tròn cấm rẽ trái màu đỏ (`x≈1380..1500, y≈560..660`), đèn trang trí cổng chào (`x≈950..1120, y≈0..150`), và phản xạ trên mặt đường (`[1374, 525, 1570, 1034]`, `conf=0.20`).
- Khi khóa xử lý tín hiệu trong `confirmed Signal ROI` (`[1190, 235, 1280, 415]`), **100% false detections từ biển báo cấm rẽ và đèn trang trí bị loại bỏ hoàn toàn** (`0` tín hiệu nhiễu).

---

## 6. Output YOLO-D, Geometry & Stop-line

- **YOLO-D (`models/yoloD/best.pt`, `segment`, CBAM Layer 17)** phát hiện thực tế **18 hits** (kèm segmentation masks) tại đúng vị trí vạch dừng phía trước vạch ngựa vằn:
  - `f30`: `[882, 577, 1009, 605]` (`conf=0.060`)
  - `f45`: `[743, 573, 987, 603]` (`conf=0.076`, `2` masks)
  - `f60`: `[727, 572, 984, 602]` (`conf=0.063`)
- Do `AutoGeometry` chưa tự đủ số quỹ đạo liên tục để chốt tự động (`NEEDS_CONFIRMATION`), áp dụng đúng quy trình **Admin Geometry Review** (`confirm_media_context`) với vạch dừng `[610, 588, 1025, 588]` (nằm đúng đường vạch dừng YOLO-D, tách biệt hoàn toàn với vạch ngựa vằn ở `y≈460..540`).
- **Lỗi thực tế P0 đã phát hiện và sửa trong `source/media_analysis.py:4241-4270`:** `confirm_media_context()` trước đây giữ lại `context.signal_clusters` cũ từ AutoGeometry dù Admin đã sửa `signal_roi`, làm `enforcement_ready = False` (`gates = []`). Sau khi sửa, `stop_line_configured = True` và `CrossingGate` hoạt động chính xác.

---

## 7. Track ID & Crossing Trace (`Track ID 5`)

- `before_frame_index = 178`, `previous_contact = (841.8, 589.1)`, `previous_signed_distance = -1.11 px`
- `crossing_frame_index = 179`, `crossing_timestamp = 5.9649s`, `current_contact = (841.4, 584.7)`, `current_signed_distance = +3.29 px`, `segment_param = 0.557`
- `after_frame_index = 180`, `after_contact = (841.3, 578.4)`, `after_signed_distance = +9.56 px`
- `signal_window_states = ("red", "red", "red")` → `classification = "crossing_red"` → `VIOLATION_CONFIRMED`.

---

## 8. YOLO-C, Plate Crop nguyên gốc & Kết quả OCR

- **YOLO-C (`models/yoloC/best.pt`)** chỉ kích hoạt sau `VIOLATION_CONFIRMED` (Event Gate), đánh giá `10` plate crops từ `TrackCropBuffer` của riêng `Track ID 5`.
- **Phát hiện đúng biển số:** YOLO-C cắt chính xác vùng biển số phía sau xe (`raw 61–79 × 24–32 px`, `conf = 0.75–0.79`), **tuyệt đối không nhận nhầm dòng số điện thoại màu vàng `0970.980.116` trên cốp xe**.
- **Bằng chứng crop gốc:**
  - `reports/task33e_closure/plates_yellow_5s_6s/f160_5.35s_raw64x29_sat100.png` (`64×29 px`)
  - `reports/task33e_closure/plates_yellow_5s_6s/f164_5.49s_raw63x26_sat106.png` (`63×26 px`)
  - `reports/task33e_closure/e2e_outputs/evidence/f8485a0e9b6b4ea585fed69c4df99434/CAM-DEMO-12H01921_journey_2_frame_180_65568b90_plate.jpg`
- **Kết quả OCR thực tế & Trung thực:**
  - Thử nghiệm độc lập khử nghiêng + trung vị 5 khung hình `f158..f166` (`reports/task33e_closure/fused_median.png`) khi bỏ `tessedit_char_whitelist` (tránh lỗi rớt `conf=0` của Tesseract 5 LSTM) đã đọc chính xác **`12H-019 21`** (`conf = 0.825` → `validate_vietnamese_plate` chuẩn hóa thành **`12H-019.21`**, tỉnh `12` Lạng Sơn, `is_ocr_auto_accepted = True`).
  - Tuy nhiên, trong chạy tự động E2E toàn video (`e2e_clip_12h01921_result.json`), bộ crop tự động vẫn giữ trạng thái fail-closed **`UNKNOWN`** (`raw_ocr = "SS"`, `conf = 0.22`) do độ biến thiên khung cắt `minAreaRect` và độ nhạy chiều cao chữ (`~11–13 px` gốc) với Tesseract 5 LSTM. Hệ thống giữ đúng nguyên tắc **0% FAR, không ép kết quả thành `12H-019.21`**.

---

## 9. Evidence, SQLite & Browser Acceptance

- **Bằng chứng E2E (`reports/task33e_closure/e2e_outputs/`):**
  - Video kết quả: `Clip-12H-019.21-Vuot_result.mp4` (`2.82 MB`).
  - Đủ **4/4 ảnh chứng cứ**: `has_original = True`, `has_annotated = True`, `has_vehicle_crop = True`, `has_plate_crop = True`.
  - Bản ghi SQLite (`task33e_isolated.db`): `id=1`, `vehicle_type="car"`, `plate="UNKNOWN"`, `camera_id="CAM-DEMO-12H01921"`, `status="pending"`.
- **Browser Acceptance (`/admin#nhan-dien-ai`):** **`NOT VERIFIED`** (server trực tiếp tại `http://127.0.0.1:5000` đã chạy bản vá Task 33E; chờ người dùng đăng nhập Admin trên trình duyệt Chrome để tải lên `Clip-12H-019.21-Vuot.mp4`, xác nhận Geometry Review và kiểm tra hiển thị trực tiếp).

---

## 10. Các vấn đề đã sửa & Regression

1. `app.py`: Thêm `analyze_signal_head_aspects()` + `_classify_green_arrow_direction()` giải quyết dứt điểm lỗi YOLO-B gộp cụm đèn đa khía cạnh (`circular RED` + `green right arrow`).
2. `app.py`: Nâng cấp `TrackCropBuffer._insert()` theo nhóm thời gian 4 khung hình + hệ số giảm điểm lóa đèn pha (`glare_penalty`) + `_ocr_multiframe_temporal_median()`.
3. `source/media_analysis.py`: Sửa lỗi `confirm_media_context()` giữ lại `signal_clusters` cũ khi Admin cập nhật `signal_roi` mới.
4. `tests/test_task33e_multi_aspect_and_ocr.py`: Bổ sung 4 test trọng tâm cho cụm đèn đa khía cạnh, ảnh thực `signal_head_f160.png`, và `TrackCropBuffer` temporal bucketing.
5. **Full Regression (`unittest discover -s tests`):** **`369/369 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED`** (`28.372s`).
