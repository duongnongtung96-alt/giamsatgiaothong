# TASK 12B — AUTOGEOMETRY: TRAFFIC SIGNAL ROI & STOP-LINE DETECTION

**Ngày thực hiện:** 2026-11-23  
**Phạm vi:** Xây dựng và cải thiện hai thành phần AutoGeometry: **(1) Traffic Signal ROI detection & validation** và **(2) Stop-line detection, crosswalk rejection & YOLO-D fallback** trên `source/media_analysis.py` và `source/stop_line_geometry.py`, kèm 14 kiểm thử mới (`tests/test_task12b_signal_stopline.py`). Giữ nguyên toàn bộ cải tiến Direction/Lane của Task 12A, không huấn luyện lại YOLO, không sửa `app.py`, DB, OCR/Validator, Task 10A/11A hoặc giao diện.  
**Trạng thái tổng thể:** **PASS** trong phạm vi Task 12B (với các giới hạn cố hữu của mô hình đóng băng YOLO-B/YOLO-D và cảnh dừng xe được báo cáo trung thực ở Mục 5).

---

## 1. Các cải tiến cốt lõi đã triển khai

Chi tiết kỹ thuật đầy đủ tại `change_log.md`:

### A. Traffic Signal ROI (`source/media_analysis.py`)
1. **Khử trùng lặp theo từng frame (`per-frame spatial deduplication`) trước khi gom cụm theo thời gian:**
   - Khi YOLO-B trả nhiều box chồng lấn trên cùng một cột đèn trong cùng một frame (điển hình `cctv_6s_h264.mp4`: 48 box / 24 frame), hệ thống hợp nhất thành 1 đại diện mỗi frame trước khi tính độ ổn định vị trí (`position_stability`). Trên `cctv_6s_h264.mp4`, `position_stability` tăng từ `0.457` → **`0.982`**.
2. **Đánh giá Signal ROI độc lập với Lane ROI (`signal_quality_score` vs `corridor_association_status`):**
   - Signal ROI không còn phụ thuộc cứng vào `lane_roi` hay mật độ xe di chuyển. Trên cảnh ít xe / dừng đèn đỏ (`cctv_6s_h264.mp4`, `giao_thong_nga_tu.mp4`), cụm đèn ổn định 24/24 frame đạt **`validated`** độc lập (`0.968` và `0.989`), đồng thời ghi rõ `corridor_association_status = unlinked_no_corridor`.
3. **Hỗ trợ đa cụm đèn (`signal_clusters`) và loại nhiễu cứng (`rejected` / `unknown`):**
   - Gom cụm chặt (`IoU >= 0.20` hoặc khoảng cách tâm `<= 0.065`) để không gộp hai cụm đèn độc lập.
   - Mọi cụm đèn xuất hiện đơn lẻ (`support_frames < max(2, round(sampled * 0.10))`), vị trí/kích thước phi lý (bầu trời, tòa nhà, logo, xe máy), dao động mạnh hoặc confidence thấp đều bị gán `geometry_status = rejected`. Khi không còn cụm đèn hợp lệ, `signal_roi` trả trung thực **`unknown (0.0)`** và không tự đoán màu.
4. **Liên kết signal ↔ corridor có kiểm soát:**
   - Chỉ liên kết với corridor hợp lệ tương thích hình học, tuyệt đối không gán cùng một đèn cho hai luồng ngược chiều; nếu có tranh chấp tương đương thì đánh dấu `ambiguous`.

### B. Stop-Line Detection, Crosswalk Rejection & YOLO-D (`source/stop_line_geometry.py` + `source/media_analysis.py`)
1. **Cứng hóa lọc mask YOLO-D (`source/stop_line_geometry.py`):**
   - Loại mask blob quá lớn (`> 20%` diện tích khung hình), mask vụn (`solidity < 0.30`), bổ sung `orientation_deg`, `solidity`, và `temporal_consistency` trong `StopLineStabilizer` (yêu cầu `temporal_consistency >= 0.55`).
   - Khi YOLO-D thất bại hoặc bị từ chối (cả 4 video thực tế), pipeline tự động fallback sang OpenCV Hough mà không bị confidence YOLO-D chi phối.
2. **Đánh giá Crosswalk đa đặc trưng (`crosswalk_likelihood`):**
   - Kết hợp 4 tín hiệu: (i) cụm đa vạch song song (`_pedestrian_crossing_clusters`), (ii) họa tiết ngựa vằn tuần hoàn đồng pha (`_zebra_stripe_likelihood`), (iii) độ liên tục sơn trắng liền mạch (`_solid_stop_bar_paint_score`), và (iv) mật độ đường song song lân cận.
   - Thu hẹp biên loại crosswalk khi phát hiện thanh sơn trắng liền mạch (`solid_paint_score >= 0.45`) để **không xóa nhầm vạch dừng thật nằm ngay trước vạch người đi bộ** (như `Download.mp4` tại `y = 508px` ngay sau `crossing_4`).
3. **Phân loại đường và metadata đầy đủ cho từng ứng viên vạch dừng:**
   - Gán `line_classification` (`stop_line`, `crosswalk`, `lane_marking`, `road_edge`, `shadow_or_texture_noise`) và đầy đủ 10 trường metadata bắt buộc (`stop_line_id`, `endpoints_px`, `orientation`, `orientation_deg`, `position_relative_to_corridor`, `detection_method`, `frame_support`, `temporal_consistency`, `crosswalk_likelihood`, `confidence`, `geometry_status`).
   - Phân biệt `outside_lane_roi` (`lane_overlap < 0.25`) với `partial_corridor_overlap` (`0.25 <= lane_overlap < 0.50` trong `lane_span`), giúp giữ vạch dừng thật bị xe dừng đèn đỏ che một nửa (`Download.mp4`, `14/24` frame) ở trạng thái `candidate` trung thực (không over-promote thành `validated`).

---

## 2. Kết quả định lượng và trực quan trên 4 video thực tế

Nguồn chi tiết: `four_video_comparison.csv`, `signal_roi_results.csv`, `stopline_results.csv`, `crosswalk_rejection_results.csv`, và 8 ảnh trong `overlay_before_after/`.

| Video | State / Ready | `signal_roi` (Trước → Sau) | Cụm đèn (Hợp lệ / Loại) | `stop_line` (Trước → Sau) | Crosswalk bị loại | YOLO-D status | Task 12A Lane / Dir (bảo toàn) | Đánh giá |
|---|---|---|---|---|---|---|---|---|
| `cctv_6s_h264.mp4` | `NEEDS_CONFIRMATION` / `False` | `estimated (0.727)` → **`validated (0.968)`** | `1 / 0` (`[666, 73, 707, 218]`, `red`, `24/24`) | `candidate (0.662)` → **`candidate (0.662)`** (`[404, 470, 578, 470]`, `10/24`) | `0` | `rejected_low_confidence` | `unknown` / `candidate` | **PASS** |
| `giao_thong_nga_tu.mp4` | `NEEDS_CONFIRMATION` / `False` | `validated (0.966)` → **`validated (0.989)`** | `1 / 1` (`[488, 0, 551, 146]`, `red`, `24/24`; loại box xe máy `signal_02`) | `candidate (0.680)` → **`candidate (0.680)`** (`[91, 432, 480, 432]`, `24/24`, `tc=0.976`) | `0` | `rejected_low_confidence` | `unknown` / `candidate` | **PASS** |
| `Download.mp4` | `NEEDS_CONFIRMATION` / `False` | `candidate (0.563)` → **`unknown (0.0)`** | `0 / 2` (loại 2 box nhiễu xanh trên xe máy) | `unknown (0.0)` → **`candidate (0.385)`** (`[17, 508, 308, 508]`, `14/24`, `cw=0.0`) | **`3`** (`crossing_1`, `4`, `7`) | `rejected_geometry` | **`validated (0.981)` / `up validated (0.955)`** | **PASS (Stop-line & Crosswalk) / PARTIAL (Signal do giới hạn YOLO-B)** |
| `test_traffic.mp4` | `NEEDS_CONFIRMATION` / `False` | `candidate (0.373)` → **`unknown (0.0)`** | **`0 / 8`** (loại toàn bộ 8 box nhiễu trời/tòa nhà/xe) | `unknown (0.0)` → **`unknown (0.0)`** (`0` candidate) | `1` | `rejected_low_confidence` | `unknown` / `candidate` | **PASS** |

### Kiểm chứng bằng mắt trên các ảnh đối chiếu (`overlay_before_after/*_compare_*.png`)
- **`cctv_6s_h264_compare_f50.png`:** Khung xanh lá `signal_01 [validated] red 0.97` ôm khít cột đèn đỏ bên phải; vạch tím `stopline_01 [candidate:opencv_hough] cw=0.00` nằm đúng trên vạch dừng sơn trắng; đoạn nhiễu YOLO-D `stopline_02 [rejected]` tách màu xám-đỏ mờ.
- **`giao_thong_nga_tu_compare_f27.png`:** `signal_01 [validated] red 0.99` đúng cột đèn góc phải trên; box xe máy sai `signal_02` chuyển từ cam sang `rejected`; vạch tím `stopline_01 [candidate:opencv_hough]` bám sát vạch dừng trắng đáy khung hình.
- **`Download_compare_f235.png`:** Toàn bộ hình thang phối cảnh `corridor_up_01` + mũi tên vàng + nhánh ngang xanh lá `corridor_left_01` từ Task 12A giữ nguyên vẹn; 3 vùng ngựa vằn đánh nhãn `[crosswalk_rejected]`; vạch tím `stopline_01 [candidate:opencv_hough] cw=0.00` tại `y=508px` trùng khớp chính xác vạch dừng sơn trắng thật ngay phía dưới vạch người đi bộ; box đèn giả `signal_01` bị hạ sang `rejected`.
- **`d051f8f921b449a6b3e71aa4265c828c_test_traffic_compare_f259.png`:** Toàn bộ 8 box nhiễu trên bầu trời/tòa nhà/logo bị hạ sang `rejected`; không có signal ROI hay stop-line giả nào được tạo.

---

## 3. Kết quả kiểm thử hồi quy & kiểm chứng SHA-256

- **Tổng bộ kiểm thử:** **238/238 PASS** (`224` baseline sau Task 12A + `14` test mới trong `tests/test_task12b_signal_stopline.py`), exit code `0`. Log đầy đủ tại `test_results.txt`.
- **Kiểm chứng SHA-256 (`sha256_verification.txt`):**
  - `42/42` tệp được bảo vệ (`app.py`, checkpoints YOLO-A/B/C/D, DB production `data/traffic_evidence.db`, OCR/Validator, Task 10A/11A, UI `templates/index.html`, tests cũ) **MATCH 100%**.
  - `2/2` tệp được phép sửa: `source/media_analysis.py` và `source/stop_line_geometry.py` (backup tại `.codex_backups/task12b_before/` xác minh trùng khớp 100% SHA-256 trước khi sửa).
  - `1` tệp test mới: `tests/test_task12b_signal_stopline.py`.
  - `0` sai lệch ngoài phạm vi.

---

## 4. Các trường hợp chưa giải quyết triệt để và lý do trung thực

1. **Đèn tín hiệu ngang treo giàn trên `Download.mp4` (`signal_roi = unknown`):**
   - Kiểm tra trực tiếp frame và crop xác nhận cụm đèn thực tế trên `Download.mp4` là **đèn treo ngang** (`x ≈ 0.64..0.84, y ≈ 0.11..0.20`, chuyển vàng → đỏ + đếm ngược `58`).
   - Checkpoint đóng băng `models/yoloB/best.pt` hầu như chỉ phát hiện tốt đèn **dọc**, chỉ bắt thoáng qua 1 lần trên tile ở mức `0.245` và còn nhầm biển báo cấm đi ngược chiều bên trái (`[0.165, 0.172]`) thành đèn đỏ khi chạy tile.
   - Theo quy tắc không huấn luyện lại YOLO và không tự suy đoán màu đèn, hệ thống từ chối các box nhiễu và giữ `signal_roi = unknown` là trung thực và an toàn nhất. Giải pháp căn cơ thuộc về bổ sung dữ liệu đèn treo ngang cho YOLO-B (ngoài phạm vi Task 12B) hoặc Admin xác nhận ROI đèn cho upload.
2. **Stop-line trên 3 video (`cctv_6s_h264`, `giao_thong_nga_tu`, `Download`) dừng ở `candidate` (chưa `validated`):**
   - `cctv_6s_h264.mp4` và `giao_thong_nga_tu.mp4`: vạch dừng Hough khớp chính xác thực tế (`10/24` và `24/24` frame), nhưng xe đang đứng chờ đèn đỏ nên chưa có đủ quỹ đạo cắt qua vạch (`allowed_direction = None`, `trajectory_relation = 0.0`) → giữ `candidate` theo nguyên tắc fail-closed.
   - `Download.mp4`: nửa bên phải của vạch dừng (`x ≈ 0.42..0.76`) bị xe máy và SUV dừng đèn đỏ che khuất, nên phần vạch dừng lộ rõ chỉ đạt `lane_overlap = 0.333` (`partial_corridor_overlap`) và các xe phía sau đang đứng chờ (`trajectory_relation = 0.062`) → giữ `candidate` thay vì hạ ngưỡng để ép `validated`.
3. **YOLO-D (`models/yoloD/best.pt`) chưa đủ độ tin cậy trên cả 4 video thực tế:**
   - Confidence trên `cctv`, `giao_thong`, `test_traffic` chỉ ở `0.016–0.150` (`rejected_low_confidence`); trên `Download.mp4` (`0.569`) chỉ bắt một đoạn ngắn lệch biên (`lane_overlap = 0.137`, `rejected_geometry`). Cơ chế Hough fallback hoạt động ổn định thay thế.

---

## 5. Danh mục 10 Deliverables tại `reports/task12b_signal_stopline/`

1. `task12b_report.md`
2. `change_log.md`
3. `signal_roi_results.csv`
4. `stopline_results.csv`
5. `crosswalk_rejection_results.csv`
6. `four_video_comparison.csv`
7. `test_results.txt`
8. `overlay_before_after/` (8 ảnh PNG: 4 ảnh so sánh trước/sau + 4 ảnh sau)
9. `sha256_verification.txt`
10. `rollback_instructions.md`
