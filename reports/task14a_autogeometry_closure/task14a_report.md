# TASK 14A — BÁO CÁO ĐÓNG GÓI AUTOGEOMETRY & KIỂM ĐỊNH VÙNG XỬ LÝ VI PHẠM

**Ngày thực hiện:** 24/11/2026  
**Phạm vi:** Đóng gói kiến trúc 4 vùng theo hành lang, kiểm định vạch dừng & `post_line_violation_region`, tích hợp `ViolationEngine` + hiển thị nghiệm thu vi phạm vượt đèn đỏ, đối chiếu Manual Ground Truth độc lập trên 4 video thực tế.

---

## 1. Tóm tắt kết quả xác minh

- **Kiểm thử hồi quy toàn bộ (chạy 1 lần cuối duy nhất):** **`292 / 292 PASS`** (`28.189s`, `TEST_EXIT=0`), gồm 275 bài test nền tảng + 17 bài test mới của Task 14A ([test_results.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/test_results.txt)).
- **Toàn vẹn SHA-256:** `24/24` file bảo vệ (YOLO-A/B/C/D checkpoints, `data/traffic_evidence.db`, `plate_validator.py`, `camera_config_service.py`, `violation_record_service.py`, `track_ledger.py`, `templates/index.html`) **KHỚP 100%**; `4` file sửa đúng phạm vi (`app.py`, `source/spatial_intelligence.py`, `source/media_analysis.py`, `source/violation_engine.py`); `0` sửa đổi ngoài dự kiến; `6/6` bản backup khớp SHA-256 ([sha256_verification.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/sha256_verification.txt)).
- **Bố cục trực quan nghiệm thu vi phạm vượt đèn đỏ:** Đã triển khai `draw_confirmed_violation_annotation()` và `draw_traffic_zone()` đáp ứng đủ 8/8 yêu cầu (vạch dừng đỏ, vùng vi phạm sau vạch, khung đỏ quanh xe, nhãn `Vượt đèn đỏ` màu đỏ, `Loại: Car/Motorcycle/Bus/Truck` màu vàng, inset crop biển số phóng to + OCR riêng từng xe; kiểm định trực quan tại [visual_acceptance_red_light_annotation_demo.png](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/overlay_before_after/visual_acceptance_red_light_annotation_demo.png)).

---

## 2. Kết quả đối chiếu Manual Ground Truth độc lập trên 4 video thực tế

Ground Truth thủ công được lập bằng mắt trực tiếp từ lưới tọa độ pixel trên ảnh trích xuất từ từng video ([manual_ground_truth.json](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/manual_ground_truth.json)), **không sao chép từ output mô hình**.

| Video | Decision State | Road ROI IoU | Lane ROI IoU | Direction (GT vs Est) | Signal ROI IoU (Status) | Stop-Line Y Error (Status) | Crosswalk Rejected | Viol. Emitted (Unconf.) |
|---|---|---:|---:|---|---:|---:|---:|---:|
| `cctv_6s_h264.mp4` | `NEEDS_CONFIRMATION` | **0.6731** | N/A (`unknown`) | `up` vs `none` | **0.7569** (`validated`, 0.968) | **5.0 px** (`candidate`, `[404,470,578,470]`) | 0 | **0** |
| `giao_thong_nga_tu.mp4` | `NEEDS_CONFIRMATION` | **0.7626** | N/A (`unknown`) | `up` vs `none` | **0.8750** (`validated`, 0.989) | **3.0 px** (`candidate`, `[91,432,480,432]`) | 0 | **0** |
| `Download.mp4` | `NEEDS_CONFIRMATION` | **0.9524** | **0.7139** (`validated`, 0.981) | `up` vs `up` (**Match**, 0.955) | N/A (`unknown`, đèn ngang) | **4.0 px** (`candidate`, `[17,508,308,508]`) | **3** | **0** |
| `test_traffic.mp4` | `NEEDS_CONFIRMATION` | **0.8200** | N/A (`unknown`) | `none` vs `none` (**Match**) | N/A (`unknown`, không đèn) | N/A (`unknown`) | **1** | **0** |

Chi tiết đầy đủ nằm tại [geometry_per_video.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/geometry_per_video.csv), [ground_truth_comparison.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/ground_truth_comparison.csv), [spatial_runtime_metrics.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/spatial_runtime_metrics.csv), [corridor_association.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/corridor_association.csv), [stopline_validation.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/stopline_validation.csv), và [violation_event_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14a_autogeometry_closure/violation_event_results.csv).

---

## 3. Bảng đánh giá tiêu chí nghiệm thu `TC01`–`TC20` (Trung thực theo bằng chứng)

| Mã TC | Hạng mục kiểm định | Phán quyết | Bằng chứng xác minh |
|---|---|---|---|
| **TC01** | Bảo vệ baseline, backup `.codex_backups/task14a_before/` & SHA-256 | **PASS** | `24/24` file bảo vệ nguyên vẹn, `0` thay đổi ngoài phạm vi, `6/6` backup khớp SHA-256 (`sha256_verification.txt`). |
| **TC02** | Không sửa checkpoint YOLO-A/B/C/D, DB production, OCR/Validator, Task 10A/11A, UI | **PASS** | Đối chiếu SHA-256 toàn bộ `models/*.pt`, `data/traffic_evidence.db`, `templates/index.html` và các service bảo vệ đều `MATCH`. |
| **TC03** | Kiến trúc 4 vùng theo từng hành lang (Z1 Detection Corridor, Z2 Stop-Line Search, Z3 Post-Line Violation, Z4 Warning) | **PASS** | `compute_stop_line_search_region`, `compute_post_line_violation_region`, `compute_warning_region` kiểm chứng đủ 4 hướng trong `test_task14a_autogeometry_closure.py` và hiển thị rõ trên `Download_after_task14a_f200.png` & `cctv_6s_h264_admin_confirmed_4zones_f35.png`. |
| **TC04** | Schema đầy đủ trên mỗi `CorridorEnforcementBinding` (16 trường bắt buộc) | **PASS** | `test_corridor_binding_schema_and_overlay_rendering` PASS; xác nhận đủ 16 khóa trong `as_dict()`. |
| **TC05** | Zone 2 (`stop_line_search_region`) giới hạn theo hành lang, không quét toàn khung hình | **PASS** | Diện tích Zone 2 luôn nhỏ hơn toàn khung hình, bám phối cảnh hành lang; đính kèm `in_stop_line_search_region` trên từng ứng viên vạch dừng. |
| **TC06** | Phân loại rõ vạch mặt đường (`stop_line`, `pedestrian_crossing`, `lane_marking`, `road_edge`, `shadow_or_texture_noise`) & chống nhầm crosswalk | **PASS** | `stopline_validation.csv` phân lớp đủ 5 nhóm; `Download.mp4` loại đúng 3 crosswalk và định vị vạch dừng thực `[17, 508, 308, 508]` (sai số `4.0 px`). |
| **TC07** | Zone 3 (`post_line_violation_region`) nhỏ, cục bộ ngay sau vạch dừng, không tràn làn ngược chiều / toàn ngã tư | **PASS** | Diện tích Zone 3 `< 30%` diện tích hành lang, cắt ngang theo biên hành lang; kiểm chứng tọa độ làn đối diện luôn nằm ngoài Zone 3 trên đủ 4 hướng. |
| **TC08** | Cổng `post_line_violation_region` tích hợp trực tiếp trong `ViolationEngine.evaluate()` | **PASS** | Xe ở bên kia đường cùng tọa độ `y` bị chặn (`test_neg01_far_side_vehicle_same_stopline_y_zero_violation` PASS). |
| **TC09** | Zone 4 (`warning_region`) chỉ theo dõi hậu kiểm, không bao giờ tự kích hoạt vi phạm | **PASS** | Xe xuất hiện trực tiếp trong Zone 3 hoặc Zone 4 không có lịch sử trước vạch tạo `0` vi phạm (`test_neg08` & `test_vehicle_entering_zone3_without_violation_never_gets_red_box` PASS). |
| **TC10** | Đa hướng (`up`, `down`, `left`, `right`) trong `ViolationEngine` + 4 vùng | **PASS** | `test_four_directions_positive_crossing_with_zone3` PASS trên cả 4 hướng. |
| **TC11** | Đủ 12 kịch bản âm tính bắt buộc (làn ngược chiều, cắt ngang, dừng trước vạch, đèn xanh/vàng, xanh→đỏ giữa giao lộ, mất ID/gap đèn `unknown`, đa nhánh độc lập) | **PASS** | Toàn bộ 12 kịch bản âm tính PASS (`0` vi phạm giả) trong `tests/test_task14a_autogeometry_closure.py`. |
| **TC12** | Bảo toàn dữ liệu AutoGeometry trên 4 video thực tế + Manual GT độc lập | **PASS** | Road ROI IoU `0.6731–0.9524`, Signal ROI IoU `0.7569–0.8750` (trên 2 video có đèn dọc), Stop-line Y error `3.0–5.0 px` trên cả 3 video có vạch dừng; `Download.mp4` giữ nguyên `lane_roi=0.981`, `allowed_direction=up (0.955)`. |
| **TC13** | Điều tra trung thực đèn treo ngang `Download.mp4` & bảo toàn mapping YOLO-B V2 | **PASS** | Đã ghi nhận đầy đủ trong `root_cause_analysis.md`; YOLO-B V2 `0=green, 1=red, 2=yellow` bất biến; biển Cấm đi ngược chiều bị loại đúng. |
| **TC14** | An toàn tuyệt đối trên upload chưa xác nhận (`NEEDS_CONFIRMATION` → 0 vi phạm, 0 ghi DB, không drop xe hợp lệ) | **PASS** | Cả 4 video thực tế đều `NEEDS_CONFIRMATION`, `0` vi phạm, `0` bản ghi DB; `Download.mp4` giữ `4173/4236` detection hợp lệ qua lớp không gian. |
| **TC15** | Tái liên kết track qua khoảng che khuất ngắn giữ nguyên hướng không gian | **PASS** | `app.py` cập nhật lại `assess_vehicle_spatial_context` ngay sau `vehicle_zone_filter.inherit_track()`. |
| **TC16** | Bố cục hiển thị nghiệm thu bắt buộc (khung đỏ, `Vượt đèn đỏ` đỏ, `Loại: <Type>` vàng, inset crop biển số phóng to + OCR riêng từng xe, vạch dừng đỏ, giữ nguyên ảnh gốc) | **PASS** | Kiểm chứng tự động qua `TestVisualAcceptanceViolationAnnotation` (cô lập crop biển số đa xe) và kiểm tra trực quan ảnh `visual_acceptance_red_light_annotation_demo.png`. |
| **TC17** | Gói bằng chứng đầy đủ (`original_frame`, `evidence_frame`, `vehicle_crop`, `plate_crop`, OCR + confidence, gắn `violation_id`) | **PASS** | Xác minh trong `app.py` + `tests/test_evidence_persistence.py` + `tests/test_task14a_autogeometry_closure.py`. |
| **TC18** | Đủ 14 sản phẩm bàn giao trong `reports/task14a_autogeometry_closure/` (bao gồm `geometry_artifacts/` 4 video & `overlay_before_after/`) | **PASS** | Toàn bộ 14 hạng mục có mặt đầy đủ trên đĩa. |
| **TC19** | Kiểm thử hồi quy toàn bộ cuối cùng (`unittest discover -s tests`) | **PASS** | **`292/292 PASS`** (`28.189s`, `TEST_EXIT=0`). |
| **TC20** | Xác minh Positive End-to-End (Tổng hợp vs Video thực tế) | **PARTIAL** | **Synthetic Positive E2E: PASS** (1 sự kiện, đúng `corridor_id`, `post_line_violation_region`, `plate_bbox`, on-demand YOLO-C = 1 lần gọi, OCR `59-K2 894.26`, ảnh gốc nguyên vẹn). **Real-video AutoGeometry Positive E2E: NOT VERIFIED** (cả 4 video ở `NEEDS_CONFIRMATION` vì lý do kỹ thuật có thật). **Real-video `ADMIN_CONFIRMED` trên `cctv_6s_h264.mp4` (DB tạm): PARTIAL** (`signal_roi` bắt đèn đỏ ổn định `0.77–0.85` và 4 vùng khớp chính xác, nhưng checkpoint YOLO-A đóng băng bị mất xe máy liên tiếp 5 frame `f33–f37` dưới bóng râm tán cây đúng lúc vượt vạch nên hệ thống giữ an toàn `0` sự kiện thay vì suy diễn vượt vạch). |

---

## 4. Kết luận sẵn sàng đóng băng sản phẩm (Mốc 27–28/11/2026)

Hệ thống backend AutoGeometry + Spatial Enforcement 4 vùng + ViolationEngine + hiển thị nghiệm thu vi phạm đã **hoàn chỉnh kiến trúc, ổn định tuyệt đối (`292/292 PASS`), bảo toàn 100% thành phần bảo vệ**, sẵn sàng cho giai đoạn đóng băng và tích hợp giao diện/vận hành Live Camera Admin-Confirmed. Hai giới hạn khách quan còn lại thuộc về **trọng số detector đóng băng** (YOLO-B chưa có mẫu đèn treo ngang như `Download.mp4`; YOLO-A rớt detection dưới bóng cây gắt trên `cctv_6s_h264.mp4`) và đã được cô lập an toàn bằng cơ chế xác nhận hình học (`NEEDS_CONFIRMATION`) để đảm bảo **0 vi phạm giả**.
