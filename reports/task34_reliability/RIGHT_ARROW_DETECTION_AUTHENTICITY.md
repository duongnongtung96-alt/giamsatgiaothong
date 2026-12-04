# RIGHT_ARROW_DETECTION_AUTHENTICITY — TASK 34 PHASE 2

**Mục tiêu:** Xác minh rõ nguồn gốc của nhãn và khung **`Rẽ phải →`** hiển thị trên video `Clip-12H-019.21-Vuot.mp4`: là `RAW_MODEL_DETECTION` từ `YOLO-B` hay `POST_PROCESSING_DERIVED`, và kiểm chứng bằng chứng hình ảnh/hình thái trực tiếp trên ảnh nguồn.

---

## 1. Phân loại chính thức nguồn gốc nhãn `Rẽ phải →`

- **Phân loại xác minh:** **`POST_PROCESSING_DERIVED`**
- **KHÔNG phải `RAW_MODEL_DETECTION`:**
  - Checkpoint `models/yoloB/best.pt` (`SHA-256: e1a3490112b73544aaad8d0960c1c7d46185338b0a1fcaeed24d6caa3a44c2f0`) chỉ có **3 lớp**: `{0: "green", 1: "red", 2: "yellow"}`.
  - **Không tồn tại** class `right_arrow` trong `YOLO-B`.
- **Nguồn gốc trong mã nguồn:**
  - Hàm `analyze_signal_head_aspects()` và `classify_green_arrow_direction()` trong `source/signal_aspects.py`, được gọi từ `app.py` (`detect_signal_state()` và `process_traffic_frame()`).

---

## 2. Truy vết đầy đủ từ Raw YOLO-B → Hậu xử lý → Hộp vẽ cuối cùng

| Frame | Raw `YOLO-B` Prediction | Kết quả `analyze_signal_head_aspects()` | Số đo hình thái `bot_zone` (vùng đèn xanh dưới) | Hộp vẽ cuối cùng |
|---|---|---|---|---|
| **f10** | `yellow (0.566)` `[1218, 248, 1265, 338]` *(+ 2 FP: đèn cổng, biển cấm đỗ)* | `multi_aspect: false`, `right_arrow: "off"` | Không kích hoạt (chỉ đèn vàng) | 1 hộp vàng **`Đèn vàng`** |
| **f140** | **`green (0.4715)`** `[1197, 243, 1275, 405]` *(Raw YOLO-B phân loại nhầm cả cụm thành xanh!)* | `multi_aspect: true`, **`circular: "red"`**, `right_arrow: "off"` (mũi tên chưa vượt ngưỡng tỷ số `1.25`) | Không đủ ngưỡng `1.25` -> **không vẽ nhãn `Rẽ phải →`** | 1 hộp đỏ **`Đèn đỏ`** (`[1197, 243, 1275, 321]`) |
| **f160** | **`green (0.2835)`** `[1199, 241, 1277, 402]` | `multi_aspect: true`, **`circular: "red"`**, **`right_arrow: "green"`**, `arrow_direction: "right"`, `movement_signals: {straight: "red", right_turn: "green"}` | `contour_area = 181.0`, `hull_area = 270.0`, **`solidity = 0.6704 < 0.90`**, `left_span = 15.0`, `right_span = 20.0`, **`right/left = 1.333 >= 1.25`** | 2 hộp tách bạch: trên **`Đèn đỏ`** (`[1199, 241, 1277, 318]`), dưới **`Rẽ phải →`** (`[1199, 328, 1277, 402]`) |
| **f185** | `[]` *(Raw full-frame drop; confirmed ROI crop giữ tín hiệu)* | Trên confirmed ROI `[1181, 215, 1290, 434]`: `multi_aspect: true`, **`circular: "red"`**; trên crop tight `f185` trong runtime: `right_arrow: "green"` | Trên ROI có padding: `solidity = 0.6965`, `right/left = 1.0` -> fail-safe `unknown` nếu không đủ ngưỡng | Tầng trên luôn là **`Đèn đỏ`**; chỉ vẽ **`Rẽ phải →`** khi hình thái đạt ngưỡng |

---

## 3. Bằng chứng ảnh crop gốc & mặt nạ hình thái

Kiểm tra trực quan trực tiếp 3 ảnh phóng đại `3×` trích từ ảnh nguồn `f160`:
- `reports/task34_reliability/phase2_right_arrow/f160_signal_head_3x.png`: Tầng trên là đèn **đỏ hình tròn** đang sáng mạnh, tầng dưới là đèn **mũi tên xanh chỉ sang phải (`→`)** có thật 100% trong ảnh gốc.
- `reports/task34_reliability/phase2_right_arrow/f160_green_arrow_zone_3x.png`: Vùng cắt 1/3 dưới tách riêng đèn mũi tên xanh rẽ phải.
- `reports/task34_reliability/phase2_right_arrow/f160_arrow_core_mask_3x.png`: Mặt nạ lõi sáng (`V >= 225, S <= 85`) trích xuất chính xác hình học mũi tên chỉ sang phải (`solidity = 0.6704`, tỷ số sải dọc phải/trái `= 1.333`).

---

## 4. Kết luận Phase 2

1. **Mũi tên rẽ phải có thật trong ảnh gốc** và được nhận diện bằng **hậu xử lý hình thái học (`POST_PROCESSING_DERIVED`)** trên đầu đèn do `YOLO-B` phát hiện — **tuyệt đối không được ghi là `RAW_MODEL_DETECTION` của YOLO-B** trong báo cáo khóa luận.
2. Khi không đủ bằng chứng hình thái (ví dụ `f140` khi bloom sáng làm sải trái/phải chưa đạt tỷ số `1.25`), hệ thống **không tự suy đoán và không vẽ hộp mũi tên**.
3. **Bất biến an toàn:** Mũi tên xanh rẽ phải **không bao giờ ghi đè đèn đỏ hình tròn** — `movement_signals["straight"]` luôn giữ `"red"` trong suốt 328/328 khung hình pha đỏ.
- **Tệp dữ liệu kiểm chứng:** `reports/task34_reliability/phase2_right_arrow/phase2_right_arrow_authenticity.json`.
