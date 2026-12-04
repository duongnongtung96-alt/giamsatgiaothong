# TASK 08A — ĐỀ XUẤT PHẠM VI TASK 08B (SAU KHI CHỐT KIỂM TOÁN)
## Ưu tiên thực dụng trước mốc đóng băng sản phẩm 27–28/11/2026 (Hạn nộp: 07/12/2026)

**Trạng thái hiện tại:** Task 08A kết thúc ở chế độ 100% READ-ONLY. Chưa thực hiện bất kỳ chỉnh sửa nào trên source code, test, checkpoint, template hay database production.

---

## 1. Chiến lược thực tế cho 4–5 ngày còn lại trước đóng băng (23/11 → 27–28/11/2026)

Kết quả kiểm toán 4 video thật chứng minh một sự thật quan trọng:
- **Điểm mạnh đã sẵn sàng bảo vệ đồ án:** Cơ chế **fail-closed an toàn** (`0` vi phạm sai, `0` ghi DB trái phép, tách biệt hoàn toàn Uploaded Video vs Live Camera, Admin confirmation có audit trail) và **Hough fallback / YOLO-B signal ROI** đã định vị đúng thực tế trên các video góc CCTV có vạch dừng rõ (`cctv_6s_h264.mp4`, `giao_thong_nga_tu.mp4`).
- **Điểm yếu cốt lõi KHÔNG NÊN cố "ép" giải quyết bằng train lại model lúc này:**
  - `YOLO-D` (`models/yoloD/best.pt`) thất bại trên `4/4` video thật (0/4 usable). Retrain YOLO-D trước 27/11 rủi ro cao, thiếu dữ liệu gán nhãn thực tế, và vi phạm quy tắc giữ ổn định checkpoint đã nghiệm thu.
  - `YOLO-B` bỏ lỡ đèn đỏ trên `Download.mp4` (`3/24` frame green, 0 red) và sinh false-positive trên nền trời/biển quảng cáo ở `test_traffic.mp4`. Không cần train lại YOLO-B trong 4 ngày; thay vào đó giữ nguyên cổng an toàn + lọc hình học + cho phép Admin xác nhận nhanh.
  - Video hỗn loạn đa hướng không có vạch dừng (`test_traffic.mp4`) là **giới hạn đầu vào (input limitation)** — hệ thống **PHẢI** tiếp tục trả về `NEEDS_CONFIRMATION` / `INSUFFICIENT_DATA`, tuyệt đối không ép `AUTO_CONFIRMED`.

Do đó, **mục tiêu đúng của Task 08B** KHÔNG phải là ép mọi video đều `AUTO_CONFIRMED`, mà là:
1. **Biến AutoGeometry thành trợ lý đề xuất geometry chính xác & nhất quán (Assisted AutoGeometry)** để trên các video góc CCTV chuẩn (`cctv_6s_h264`, `giao_thong_nga_tu`, `Download`), Admin chỉ cần **1 click kiểm tra & xác nhận** (thay vì vẽ lại từ đầu hoặc nhận candidate rác).
2. **Sửa các lỗi logic/kiến trúc hẹp đã chứng minh rõ ràng** trong `source/media_analysis.py` và `app.py` mà **KHÔNG đụng** vào OCR (Task 06A–06C), Validator (Task 07A–07D), Violation Engine lõi, RBAC, hay DB schema.

---

## 2. Danh sách ưu tiên đề xuất cho Task 08B (Hẹp, an toàn, có thể hoàn thành trong 1–2 ngày)

### Nhóm P0 — Bắt buộc trước đóng băng (Ảnh hưởng trực tiếp chất lượng đề xuất & độ an toàn)

| ID | Hạng mục | File tác động dự kiến | Root cause đã chứng minh tại Task 08A | Hiệu quả kỳ vọng |
|---|---|---|---|---|
| **08B-1** | **Tách đánh giá hướng theo từng approach/corridor & tính `direction_vector`** | `source/media_analysis.py` | Trên `Download.mp4`, corridor chính `up` có `19` quỹ đạo (`conf=0.858`), nhưng bị đánh rớt vì gộp chung nhánh ngang `left` (`10` quỹ đạo → `19/32 = 0.594 < 0.60`). Đồng thời `direction_vector` luôn là `None`, khiến Admin UI không nhận được vector pre-fill khi xác nhận. | `Download.mp4` nhận diện đúng `observed_direction="up"` + pre-fill `direction_vector` hợp lệ cho Admin confirmation. |
| **08B-2** | **Chống False Negative từ `vehicle_detection_roi` chưa xác nhận ở chế độ Public Analysis (Finding S2)** | `app.py` (`L3430-3458`) + `source/media_analysis.py` | Trên `cctv_6s_h264.mp4`, `vehicle_detection_roi = [0, 0, 576, 576]` (từ 24 frame mẫu) cắt mất `25%` lề phải (`x=576..768`) nhưng vẫn gắn nhãn `validated (1.0)` và nạp vào `DetectionFilter` ở chế độ Public Analysis. Ngoài ra `as_dict()` đang hardcode `road_roi_status = "candidate"` mâu thuẫn với `geometry_status["vehicle_detection_roi"] = "validated"`. | Khi `decision_state != AUTO_CONFIRMED/ADMIN_CONFIRMED`, không lọc cứng `DetectionFilter` bằng envelope 24 frame chưa xác nhận (hoặc nới toàn khung), đồng nhất trạng thái `road_roi_status`. |
| **08B-3** | **Khắc phục hiệu ứng khóa chéo trên video đèn đỏ ít xe chạy (Sparse Red-Light Clips)** | `source/media_analysis.py` | Trên `cctv_6s_h264.mp4` và `giao_thong_nga_tu.mp4`, đa số xe **đang dừng chờ đèn đỏ** nên không vượt ngưỡng dịch chuyển → `lane_roi = None` → làm tụt hạng `signal_roi` (dù `giao_thong_nga_tu` đạt `0.966` và đúng vị trí đèn!) và hạ điểm `stop_line` Hough (dù vạch magenta nằm đúng vạch dừng thật!). | Cho phép `signal_roi` và Hough `stop_line` candidate được xếp hạng rõ ràng hơn cho Admin pre-fill (ví dụ dùng cả vị trí xe đang dừng làm road-surface anchor), trong khi **VẪN GIỮ NGUYÊN** yêu cầu `NEEDS_CONFIRMATION` nếu thiếu bằng chứng hướng/làn (không làm lỏng an toàn). |
| **08B-4** | **Đồng bộ hóa cờ `signal_roi_confirmed` (Finding S1) & lưu phân bố lớp YOLO-B (`red`/`yellow`/`green`) vào `MediaAnalysisContext`** | `app.py` (`L3419-3425`), `source/media_analysis.py` | `signal_roi_confirmed` hiện có thể bằng `True` khi `decision_state == NEEDS_CONFIRMATION`; `MediaAnalysisContext` chưa lưu thống kê `red/yellow/green` quan sát được từ YOLO-B, gây khó kiểm chứng trong JSON artifact. | Nhất quán ngữ nghĩa cờ `signal_roi_confirmed` với trạng thái xác nhận tổng thể; bổ sung `signal_class_counts` vào JSON artifact. |

### Nhóm P1 — Nên làm nếu kịp tiến độ (Tăng tốc độ & độ tái lập cho demo/báo cáo)

| ID | Hạng mục | File tác động dự kiến | Root cause đã chứng minh tại Task 08A | Hiệu quả kỳ vọng |
|---|---|---|---|---|
| **08B-5** | **Tối ưu tốc độ tạo overlay artifact & bổ sung metadata tái lập (`input_video_sha256`, timestamps)** | `source/media_analysis.py` (`write_geometry_artifacts`) | Hiện `write_geometry_artifacts()` re-encode toàn bộ video (`497` frame 4K `test_traffic.mp4` mất `36.04s`!). JSON artifact thiếu `input_video_sha256` và timestamp của các evidence frames. | Rút ngắn thời gian chờ upload video 4K từ `~36s` xuống `< 12s` (ví dụ chỉ xuất ảnh keyframe/overlay độ phân giải chuẩn hóa hoặc giới hạn số frame overlay), bổ sung `input_video_sha256` & `evidence_timestamps_s`. |
| **08B-6** | **Giảm false-positive của bộ phát hiện `pedestrian_crossing_clusters`** | `source/media_analysis.py` | Trên `Download.mp4` (`3` cụm hồng giả bọc lề phải và nền xa) và `test_traffic.mp4` (`1` cụm hồng giả bọc hàng xe máy), bộ tách crosswalk lọc nhầm vùng mặt đường và triệt tiêu luôn vạch dừng thật ngay dưới vạch người đi bộ trên `Download.mp4`. | Yêu cầu tính tuần hoàn hình học của các vạch sơn sáng (bright white stripe contrast + đều bước) trước khi đánh dấu crosswalk cluster, giúp khôi phục Hough stop-line candidate trên `Download.mp4`. |

### Nhóm KHÔNG LÀM trong Task 08B (Cố định ngoài phạm vi trước bảo vệ)

- ❌ **KHÔNG** huấn luyện lại YOLO-A / YOLO-B / YOLO-C / YOLO-D.
- ❌ **KHÔNG** hạ ngưỡng `AUTO_CONFIRMED` một cách mù quáng để cố đạt `4/4 AUTO_CONFIRMED` (sẽ phá vỡ bảo vệ anti-false-violation).
- ❌ **KHÔNG** sửa OCR (`app.py` OCR pipeline Task 06A–06C), Validator (`source/plate_validator.py` Task 07C–07D), RBAC, hay database schema.
- ❌ **KHÔNG** làm lại UI lớn; chỉ giữ nguyên luồng xác nhận của Admin hiện có và cải thiện chất lượng dữ liệu pre-fill mà AutoGeometry gửi lên UI.

---

## 3. Tiêu chí nghiệm thu đề xuất cho Task 08B

1. Giữ nguyên `190/190` unit/integration tests hiện có PASS + bổ sung unit tests cho từng mục `08B-1..08B-6`.
2. Trên `cctv_6s_h264.mp4` và `giao_thong_nga_tu.mp4`: `signal_roi` + Hough `stop_line` candidate khớp chính xác bằng mắt thường và được pre-fill rõ ràng cho Admin; `0` vi phạm giả khi chưa xác nhận.
3. Trên `Download.mp4`: `lane_roi` + `observed_direction="up"` + `direction_vector` hợp lệ; giảm false-positive crosswalk clusters; vẫn giữ `NEEDS_CONFIRMATION` (vì YOLO-B chưa khóa được đèn đỏ).
4. Trên `test_traffic.mp4`: **BẮT BUỘC** giữ `NEEDS_CONFIRMATION` / `INSUFFICIENT_DATA`, `signal_roi = None`, `stop_line = None`, `is_violation_ready = False`, không tạo vi phạm giả.
5. Không làm hồi quy bất kỳ module nào từ Task 02–07D (chứng minh bằng regression suite + diff scope hẹp).
