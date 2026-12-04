# TASK 14C — CROSS-TASK INTEGRATION AUDIT & FINAL ACCEPTANCE REPORT

- **Ngày kiểm toán:** `2026-11-24`
- **Phạm vi kiểm toán:** Tổng hợp & đối chiếu chéo **Task 14A** (AutoGeometry 4 vùng & Spatial Enforcement), **Task 14B** (Visual Annotation, Evidence Persistence, UI & 7-Video Closure), và bản vá đồng bộ tích hợp **Task 14C**.
- **Mục tiêu khóa luận:** Hệ thống AI giám sát vi phạm vượt đèn đỏ và nhận dạng biển số xe (mốc đóng băng `27–28/11/2026`, nộp `07/12/2026`).

---

## 1. KẾT LUẬN TỔNG THỂ VỀ MỨC ĐỘ SẴN SÀNG ĐÓNG BĂNG (FREEZE-READINESS VERDICT)

> ### **PHÁN QUYẾT: `CONDITIONAL GO FOR PRODUCT FREEZE` (SẴN SÀNG ĐÓNG BĂNG MÃ NGUỒN CÓ ĐIỀU KIỆN)**
>
> - **Về mặt kiến trúc phần mềm, tích hợp backend, lưu trữ bằng chứng, bảo mật RBAC và kiểm thử hồi quy:** Hệ thống **ĐẠT CHUẨN ĐÓNG BĂNG** (`295/295 tests PASS`, `0` thay đổi ngoài phạm vi trên `27/27` tệp bảo vệ gồm toàn bộ checkpoint YOLO-A/B/C/D và production DB `data/traffic_evidence.db`, `0` vi phạm giả trên toàn bộ 7 video thật, đã vá triệt để lỗ hổng đồng bộ bằng chứng trên nhánh Live Camera).
> - **Điều kiện bắt buộc đi kèm khi đóng băng & viết báo cáo khóa luận:**
>   1. **Kiểm tra trực quan 5 phút trên trình duyệt Chrome thật** của máy sinh viên (vì `chrome_devtools` bị chặn bởi `ENOENT DevToolsActivePort` nên tương tác Chrome chưa được xác minh tự động).
>   2. **Công bố trung thực 100% các giới hạn của mô hình đóng băng và dữ liệu thực địa** trong báo cáo khóa luận: `0/4` OCR đọc được trên 4 video CCTV thật do độ mờ nén/glare (`UNKNOWN` trung thực), `1/4` crop nhầm biển phụ `TẬP LÁI` (`1795532625410`), `2/6` video dương tính không phát sinh sự kiện do biên khung hình (`388`, `398`), và trạng thái **`AI-assisted provisional ground truth`** của bộ tọa độ 7 video cho đến khi người hướng dẫn/sinh viên ký duyệt thủ công.

---

## 2. BẢNG ĐÁNH GIÁ CHÍNH THỨC 10 TIÊU CHÍ NGHIỆM THU (`A` – `J`)

| Tiêu chí | Kết quả | Bằng chứng kiểm toán thực tế | Lưu ý / Giới hạn trung thực |
| :--- | :---: | :--- | :--- |
| **A. AutoGeometry** | **`PARTIAL`** | Kiến trúc 4 vùng (`detection_corridor`, `stop_line_search_region`, `post_line_violation_region`, `warning_region`) và 5 lớp `surface_line_class` vận hành ổn định; `Download.mp4` validate `lane_roi=0.981` & `direction=up (0.955)` và loại bỏ 3 cụm vạch đi bộ; `1795532625428` (`0.987`) và `cctv_6s_h264` (`0.968`) validate `signal_roi`. | Cả 7/7 video giữ trạng thái an toàn `NEEDS_CONFIRMATION` (đúng nguyên tắc không ép `AUTO_CONFIRMED`); YOLO-B đóng băng không bắt đèn treo ngang (`Download.mp4`, `388`, `410`); tệp `write_geometry_artifacts` (`JSON`+`MP4`) mới xuất cho 2/7 video (`cctv_6s_h264`, `Download.mp4`). |
| **B. Spatial Filtering** | **`PASS`** | `UnifiedSpatialModel` + `CorridorEnforcementBinding` + `assess_vehicle_spatial_context()` chạy thực tế trong cả `process_video` và `_live_camera_processor`; loại bỏ sạch xe dừng trước vạch (`388`, `420`, `Download.mp4`), xe ngược chiều (`398`, `428`) và xe cắt ngang (`420`) với **0 false positive**. | Sau bản vá Task 14C, nhánh Live Camera đã đồng bộ lưu `corridor_id`, `stop_line_id`, `signal_cluster_id` ngang hàng nhánh Upload. |
| **C. Stop-line & Post-line Violation Region** | **`PASS`** | Stop-line nằm gọn trong hành lang (sai số `y` 3–5 px trên các video đo ở Task 14A); Zone 3 (`post_line_violation_region`) hoạt động như cổng xác nhận hình học bắt buộc trong `ViolationEngine.update()`; cả 4 hồ sơ thật lưu đầy đủ `stop_line_coords` và đa giác `post_line_violation_region`. | Phụ thuộc độ chính xác của bước Admin-Confirmed khi AutoGeometry ở trạng thái `NEEDS_CONFIRMATION`. |
| **D. ViolationEngine** | **`PARTIAL`** | **0 vi phạm giả** trên mọi đối tượng âm tính và video đối chứng `Download.mp4`; xác nhận đúng 4/6 video có vi phạm thật (`410`, `420`, `428`, `cctv_6s_h264`) kèm khóa chống trùng lặp `event_dedup_key` và kiểm tra tín hiệu đỏ liên tục tại thời điểm vượt vạch. | 2/6 video dương tính (`388`, `398`) cho 0 sự kiện do biên khung hình gần vạch dừng / 20 frame đầu `signal=unknown`; `cctv_6s_h264` xác nhận qua nội suy `crossing_gap_frames=13` (`0.8125s <= 1.0s`) vì YOLO-A mất dấu dưới bóng cây. |
| **E. Bounding Box Annotation** | **`PASS`** | Chỉ có **01 hàm duy nhất** `draw_confirmed_violation_annotation()` trong `app.py` (không trùng lặp logic); vẽ đúng chuẩn khung đỏ, chấm tiếp xúc bánh xe, nhãn đỏ `Vượt đèn đỏ`, nhãn vàng `Loại: Car/Motorcycle/Bus/Truck`, ảnh inset phóng to biển số, `OCR: <text>` / `OCR: UNKNOWN`, đoạn vạch dừng đỏ & vùng sau vạch. | Đã kiểm tra trực quan bằng mắt trên ảnh `annotated_frame.jpg` thật từ cả 4 video vi phạm (`1280x720` và `768x576`). |
| **F. YOLO-C & OCR** | **`PARTIAL`** | Kích hoạt **on-demand chỉ khi vi phạm được xác nhận**; quy tắc **`UNKNOWN`** hoạt động chính xác (không bịa biển số; tự bỏ qua crop quá nhỏ `10x9 px` trên `cctv_6s_h264`); crop đúng biển số thật trên `420` (`67x28 px`) và `428` (`49x36 px`). | **Giới hạn thực địa quan trọng:** trên `410`, YOLO-C đóng băng (`conf=0.455`) **crop nhầm biển phụ màu xanh `TẬP LÁI`** thay vì biển trắng `78A 104.80`; trên `420` và `428`, độ mờ nén CCTV khiến Tesseract đọc rác → `0/4` biển số đọc được hợp lệ trên video thật; `plate_bbox` metadata đang là `null`. |
| **G. Evidence Persistence** | **`PASS`** | Thống nhất 100% qua `ViolationRecordService` cho cả Upload và Live Camera (đã vá parity trong Task 14C); lưu đủ 4 ảnh thật (`original_frame`, `annotated_frame`, `vehicle_crop`, `plate_crop`) + video + metadata đầy đủ; xác minh giải mã OpenCV (`16/16` ảnh CCTV thật `healthy=True`, `HTTP 200`) và phục hồi 100% sau reload từ SQLite; **0 đổi schema DB**. | Production DB `data/traffic_evidence.db` giữ nguyên SHA-256 `c47072a2...` (100% bất biến). |
| **H. Web UI** | **`PARTIAL`** | Hợp đồng HTML/CSS/JS (`templates/index.html`), SSR `/` và `/admin`, lưới video cân bằng tỷ lệ (`#inputScreen`/`#outputScreen`), bảng Admin có `.evidence-thumb` & hành vi `Vượt đèn đỏ`, modal `#violationDetailBody` / `openViolationDetailModal()` hiển thị đủ 4 ảnh thật + video + metadata, và phục vụ 16/16 ảnh CCTV thật qua Flask HTTP đều **PASS**. | **Tương tác trực quan trên trình duyệt Chrome sống ở trạng thái `NOT VERIFIED`** do máy host chưa bật Chrome remote debugging (`ENOENT DevToolsActivePort`). |
| **I. Admin & RBAC** | **`PASS`** | Xác minh đầy đủ trên kịch bản HTTP thật với 4 gói CCTV + unit/integration tests: Guest nhận `302` tại `/admin`, `403` tại `/api/admin/violations`, `/api/camera-zones`, `/results/<evidence>`, không lộ bảng Admin hay cấu hình camera; Admin đăng nhập `POST /api/login` (`200`) truy cập đầy đủ dashboard, chi tiết và 16/16 ảnh thật. | Không phát hiện lỗ hổng vượt quyền hay rò rỉ đường dẫn bằng chứng công khai. |
| **J. 7-Video Testing** | **`PARTIAL`** | Đủ **7/7 video chính thức** trong `datasets/test_videos/` (0 thiếu, 0 trùng SHA-256), có đo pillarbox, AutoGeometry, ảnh overlay 4 vùng, E2E trên DB tạm cô lập với 4 gói bằng chứng thật và 0 false positive. | 2/6 video dương tính (`388`, `398`) không tạo sự kiện; bộ tọa độ `manual_ground_truth_7videos.json` là **`AI-assisted provisional ground truth`** chưa có ký duyệt thủ công độc lập; full `write_geometry_artifacts` mới xuất cho 2/7 video. |

---

## 3. CÁC PHÁT HIỆN TRỌNG YẾU ĐÃ ĐƯỢC LÀM RÕ & KHẮC PHỤC TRONG TASK 14C

1. **Khắc phục lỗ hổng tích hợp thật giữa Upload và Live Camera (`app.py:_live_camera_processor`):**
   - Trước Task 14C, `_live_camera_processor` không lưu `original_frame_*.jpg`, gán cứng `"corridor_id": None`, và thiếu `stop_line_id`, `signal_cluster_id`, `post_line_violation_region`, `plate_bbox`.
   - Đã tạo backup tại `.codex_backups/task14c_before/app.py`, áp dụng bản vá phẫu thuật (`+21/-1` dòng), thêm bài test `test_live_camera_processor_evidence_parity`, và chạy **01 lần hồi quy toàn phần duy nhất**: **`295/295 PASS` (`24.325s`)**, SHA-256 xác nhận `27/27` tệp bảo vệ giữ nguyên 100%, `0` sửa đổi ngoài dự kiến.
2. **Giải quyết dứt điểm mâu thuẫn `cctv_6s_h264.mp4` giữa Task 14A (`0` sự kiện) và Task 14B (`1` sự kiện):**
   - Đã truy vết chính xác 2 nguyên nhân thật: (1) script chạy của Task 14A gọi `process_video(..., media_context_override=ctx)` **nhưng quên truyền `source_mode="upload"`**, nên `process_video` mặc định chạy nhánh `"camera"` (`CAM-01` chưa cấu hình stop-line → `0` sự kiện); (2) sau khi Task 14B truyền đúng `source_mode="upload"` cùng các bản vá cuối Task 14A (padding đối xứng cho signal ROI và làm mới spatial context sau `inherit_track`), xe máy thật (`journey_id=1`, `track_id=5`) đã được xác nhận vượt đèn đỏ tại frame 45 (với ghi chú trung thực `crossing_gap_frames=13`, `0.8125s <= 1.0s`, đèn đỏ liên tục suốt khoảng bóng cây).
3. **Kiểm toán trung thực ảnh bằng chứng thật & nguồn gốc Ground Truth:**
   - Kiểm tra trực quan bằng mắt toàn bộ 4 cặp `vehicle_crop.jpg` + `plate_crop.jpg`: phát hiện và công bố rõ ràng vụ **crop nhầm biển phụ `TẬP LÁI`** trên `1795532625410` (mặc dù trên `vehicle_crop.jpg` thấy rõ biển trắng `78A 104.80`), xác nhận 2 biển số thật được crop chuẩn nhưng mờ trên `420` (`47A-395.30`) và `428` (`78A 160.26`), và xác nhận patch chói sáng `10x9 px` trên `cctv_6s_h264` bị chặn đúng quy trình trước Tesseract.
   - Phân loại chính thức `manual_ground_truth_7videos.json` là **`AI-assisted provisional ground truth`** (công bố minh bạch việc điều chỉnh `signal_roi` của `1795532625428` sau đối chiếu với YOLO-B).

---

## 4. DANH MỤC 9 TÀI LIỆU NGHIỆM THU TASK 14C (`reports/task14c_cross_task_acceptance/`)

1. `task14c_report.md` — Báo cáo nghiệm thu tổng hợp & phán quyết đóng băng (tệp này).
2. `task14a_vs_14b_diff.md` — Đối chiếu mã nguồn Task 14A vs 14B vs 14C và chi tiết bản vá Live Camera.
3. `seven_video_final_matrix.csv` — Ma trận nghiệm thu hợp nhất đúng 7 video chính thức trong `datasets/test_videos/`.
4. `violation_event_crosscheck.csv` — Đối chiếu sự kiện vi phạm, giải trình `cctv_6s_h264` (0 vs 1) và 4 hồ sơ thật.
5. `ground_truth_integrity_audit.md` — Kiểm toán nguồn gốc Ground Truth (`AI-assisted provisional ground truth`).
6. `evidence_crosscheck.csv` — Kiểm toán chi tiết 4 gói bằng chứng (16 ảnh thật, mis-crop `TẬP LÁI`, OCR, reload, HTTP 200).
7. `ui_final_acceptance.md` — Báo cáo kiểm thử Web UI, RBAC, 16 ảnh CCTV thật và trạng thái Chrome DevTools (`NOT VERIFIED`).
8. `regression_and_sha256.md` — Báo cáo kết quả hồi quy `295/295 PASS` và đối chiếu toàn vẹn SHA-256 (`27/27` bảo vệ khớp).
9. `unresolved_issues.md` — Sổ đăng ký 9 vấn đề & giới hạn còn tồn tại (`U1`–`U9`) phục vụ bảo vệ khóa luận.
