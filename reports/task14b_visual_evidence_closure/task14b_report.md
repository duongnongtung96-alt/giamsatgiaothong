# TASK 14B — BÁO CÁO NGHIỆM THU HIỂN THỊ VI PHẠM, EVIDENCE ENGINE & 7 VIDEO THỰC TẾ

**Ngày thực hiện:** 24/11/2026  
**Kế thừa trực tiếp:** Task 14A (AutoGeometry 4 vùng & `ViolationEngine` Zone 3)  
**Phạm vi duy nhất:** Phát hiện phương tiện **vượt đèn đỏ** và nhận dạng biển số (không triển khai mũ bảo hiểm hay hành vi khác).

---

## 1. Tóm tắt kết quả xác minh toàn hệ thống

- **Tập video kiểm thử chính thức (`datasets/test_videos/`):** Xác minh chính xác **7 video** độc lập (`0` trùng SHA-256), giải mã hợp lệ `7/7`, đo chính xác dải đen pillarbox trên cả 5 video Đắk Lắk (`L=126..145 px`, `R=126..146 px`) và bảo toàn tọa độ ảnh gốc ([seven_video_validation.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14b_visual_evidence_closure/seven_video_validation.csv)).
- **Kiểm thử E2E thực tế trên 7 video (`ADMIN_CONFIRMED` trên DB tạm, không chạm DB production):**
  - **4/6 video có vượt đèn đỏ thật** (`1795532625410`, `1795532625420`, `1795532625428`, `cctv_6s_h264`) ghi nhận thành công **đúng 1 hồ sơ vi phạm thật/video**, `0` vi phạm giả đối với xe dừng trước vạch, xe tải ngược chiều hay xe tải chạy cắt ngang ([violation_e2e_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14b_visual_evidence_closure/violation_e2e_results.csv)).
  - **4/4 gói bằng chứng thật** đạt `integrity_status = verified`, `healthy = True`, đọc thành công bằng OpenCV cho đủ 4 tệp ảnh (`original_frame`, `annotated_frame`, `vehicle_crop`, `plate_crop`) + video bằng chứng và truy xuất thành công sau khi khởi tạo lại `ViolationRecordService` ([evidence_integrity_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14b_visual_evidence_closure/evidence_integrity_results.csv)).
  - **2/6 video còn lại (`1795532625388`, `1795532625398`)** ghi nhận trung thực `0` sự kiện (xe ở `388` đã ở sát/qua vạch từ đầu clip nên thiếu lịch sử trước vạch hợp lệ; xe ở `398` đi vào sát mép dưới `y=660`, giữ nguyên quy tắc không suy diễn vượt vạch). **Video âm tính (`Download.mp4`)**: `0` vi phạm giả.
  - **Trung thực kết quả OCR:** Cả 4 crop biển số thật từ CCTV nén (`10x9` đến `67x28 px`) được YOLO-C cắt thành công `4/4`, trong đó 3 ảnh ô tô thấy rõ biển số thực trên inset phóng to nhưng do độ phân giải CCTV nén thấp (và biển phụ `TẬP LÁI` ở video `410`), Tesseract chưa đạt ngưỡng auto-accept nên hệ thống trung thực trả **`UNKNOWN`** và tuyệt đối không bịa biển số ([plate_crop_ocr_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14b_visual_evidence_closure/plate_crop_ocr_results.csv)).
- **Kiểm thử hồi quy toàn bộ cuối cùng:** **`294 / 294 PASS`** (`22.513s`, `TEST_EXIT=0`) — [test_results.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14b_visual_evidence_closure/test_results.txt).
- **Toàn vẹn SHA-256:** `25/25` file bảo vệ nguyên vẹn (YOLO-A/B/C/D checkpoints, `data/traffic_evidence.db`, `plate_validator.py`, `camera_config_service.py`, `spatial_intelligence.py`, `media_analysis.py`, `violation_engine.py`, `track_ledger.py`), `3` file sửa đúng phạm vi (`app.py`, `source/violation_record_service.py`, `templates/index.html`), `0` sửa đổi ngoài dự kiến, `6/6` bản backup khớp SHA-256 — [sha256_verification.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task14b_visual_evidence_closure/sha256_verification.txt).

---

## 2. Bảng nghiệm thu đầy đủ `TC01`–`TC24` (Trung thực theo bằng chứng)

| Mã TC | Tiêu chí nghiệm thu | Phán quyết | Bằng chứng xác minh |
|---|---|---|---|
| **TC01** | Bounding box xe vi phạm màu đỏ | **PASS** | Đã xác minh trực quan trên 4 ảnh CCTV thật (`overlay_examples/*_confirmed_violation_vid1.jpg`) và unit test `TestVisualAcceptanceViolationAnnotation`. |
| **TC02** | Nhãn `Vượt đèn đỏ` hiển thị đúng | **PASS** | Hiển thị màu đỏ phía trên bounding box (`Vượt đèn đỏ · ID <tid>`) trên cả 4 ảnh thật & test tự động. |
| **TC03** | Nhãn loại phương tiện chính xác | **PASS** | Hiển thị màu vàng `Loại: Car` trên `410/420/428` và `Loại: Motorcycle` trên `cctv_6s_h264`. |
| **TC04** | Ảnh crop biển số xuất hiện bên trong hoặc cạnh bounding box | **PASS** | Xác minh trực quan trên cả 4 ảnh thật (nằm gọn trong khung xe ô tô ở `410/420/428`, nằm gọn phía trên tiêu đề với xe máy hẹp ở `cctv_6s_h264`). |
| **TC05** | OCR hiển thị cạnh/bên dưới ảnh crop | **PASS** | Dòng `OCR: <biển số>` / `OCR: UNKNOWN` nằm ngay dưới inset phóng to trong khung riêng (trung thực `UNKNOWN` khi OCR thực CCTV chưa đủ tin cậy; `OCR: 47A-123.45` khi đọc hợp lệ trong unit test). |
| **TC06** | Plate crop liên kết chính xác với Track ID | **PASS** | Lưu tách biệt theo `track_id` trong `track_history[track_id]` & `TrackCropBuffer`; kiểm chứng không lẫn pixel giữa 2 xe trong `test_confirmed_violation_visual_layout_and_multi_vehicle_plate_isolation`. |
| **TC07** | Stop-line overlay đúng vị trí | **PASS** | `draw_traffic_zone()` vẽ đoạn `stop_line` đỏ khớp chính xác vạch sơn từng hành lang trên cả 4 ảnh thật (không vẽ đường ngang toàn frame). |
| **TC08** | Post-line violation region hiển thị đúng corridor | **PASS** | Vùng `post_line_violation_region` bán trong suốt màu đỏ + contact point trắng-đỏ hiển thị đúng sau vạch dừng từng corridor. |
| **TC09** | Không đổi màu đỏ khi chưa có sự kiện hợp lệ | **PASS** | Xe máy áo xanh dừng trước vạch (`420`) và xe máy phía xa (`410`) giữ nguyên khung bình thường; `test_vehicle_entering_zone3_without_violation_never_gets_red_box` PASS. |
| **TC10** | Nhiều xe vi phạm có annotation độc lập | **PASS** | Xác minh tự động trong `test_confirmed_violation_visual_layout_and_multi_vehicle_plate_isolation` (2 khung đỏ, 2 nhãn, 2 inset biển số độc lập hoàn toàn). |
| **TC11** | Evidence lưu đủ ảnh gốc (`original_frame`) | **PASS** | `4/4` hồ sơ CCTV thật có `original_frame_readable = True` trong `evidence_integrity_results.csv` & `evidence_examples/*/original_frame.jpg`. |
| **TC12** | Evidence lưu đủ ảnh annotated (`annotated_frame`) | **PASS** | `4/4` hồ sơ thật có `annotated_frame_readable = True` & lưu trong `evidence_examples/*/annotated_frame.jpg`. |
| **TC13** | Evidence lưu `vehicle_crop` | **PASS** | `4/4` hồ sơ thật có `vehicle_crop_readable = True` & lưu trong `evidence_examples/*/vehicle_crop.jpg`. |
| **TC14** | Evidence lưu `plate_crop` | **PASS** | `4/4` hồ sơ thật có `plate_crop_readable = True` & lưu trong `evidence_examples/*/plate_crop.jpg`. |
| **TC15** | Evidence lưu `ocr_result` | **PARTIAL** | Cấu trúc lưu trữ `plate`, `raw_ocr`, `ocr_confidence`, `ocr_validation_status` hoạt động đầy đủ (`PASS` về kỹ thuật/schema & synthetic OCR), nhưng trên 4 video CCTV thật biển số có kích thước nhỏ/nén mạnh (và biển `TẬP LÁI` ở video `410`) nên Tesseract chưa đọc ra biển số chuẩn (`plate = UNKNOWN`, trung thực không bịa biển số). |
| **TC16** | Evidence liên kết đầy đủ bằng `violation_id` | **PASS** | Mọi tệp và metadata (`corridor_id`, `stop_line_id`, `signal_cluster_id`, `track_id`) liên kết chặt theo `violation_id` trong DB & API `/api/admin/violations/<id>`. |
| **TC17** | Trang danh sách hiển thị ảnh chứng cứ | **PASS** | Bảng `#adminEvents` trong `templates/index.html` có cột **Ảnh chứng cứ** (`.evidence-thumb`), hành vi `Vượt đèn đỏ`, nút **Chi tiết**; xác minh HTML trong `test_task14b_visual_evidence_ui.py`. |
| **TC18** | Trang chi tiết hiển thị đầy đủ bằng chứng | **PASS** | Modal `#violationDetailBody` (`openViolationDetailModal`) hiển thị đủ 4 ảnh thật (gốc, annotate, crop xe, crop biển số), video bằng chứng, OCR/confidence, frame/timestamp, đèn lúc crossing, corridor/track. |
| **TC19** | Reload server vẫn truy xuất được evidence | **PASS** | Xác minh `4/4` trên 4 video thật bằng instance `ViolationRecordService` khởi tạo mới từ SQLite + kiểm thử HTTP `/results/...` (`200 OK` + OpenCV decode) trong `test_task14b_visual_evidence_ui.py`. |
| **TC20** | Admin và Customer đúng quyền | **PASS** | Khách bị chặn `403` trên toàn bộ API Admin & `/results/evidence/...`; Admin truy cập đầy đủ (`tests/test_admin_features.py` + `tests/test_task14b_visual_evidence_ui.py` PASS). |
| **TC21** | Video đầu vào/đầu ra hiển thị đúng | **PASS** | `#inputScreen` và `#outputScreen` đối xứng `.media-grid` (`aspect-ratio: 16/9`), đồng bộ phát qua `bindPlaybackSync()`, xác minh giữ nguyên trong HTML & `test_video_delivery.py`. |
| **TC22** | Đã kiểm tra đủ 7 video | **PASS** | Đủ 7/7 video chính thức trong `datasets/test_videos/` (5 clip Đắk Lắk mới + `cctv_6s_h264.mp4` + `Download.mp4`), `0` trùng lặp, đầy đủ kết quả tại `seven_video_validation.csv`. |
| **TC23** | Không xảy ra false violation đối với xe bên kia đường | **PASS** | Xác minh cả trên video thật (`428` xe tải xanh làn đối diện = 0, `420` xe tải cắt ngang + xe máy dừng = 0, `398` xe máy làn đối diện = 0, `Download.mp4` = 0) lẫn 12 kịch bản âm tính tự động. |
| **TC24** | Không xảy ra regression các chức năng cũ | **PASS** | **`294 / 294 PASS`** (`22.513s`, `TEST_EXIT=0`), `0` lỗi hồi quy. |

---

## 3. Ghi chú trung thực các giới hạn khách quan còn lại
1. **Độ phân giải biển số trên 4 video CCTV thật (`TC15 = PARTIAL`):** Dù YOLO-C cắt trúng vùng biển số `4/4` (rất rõ bằng mắt thường trên `420` `47A-395.30` và `428`), kích thước pixel crop thật nhỏ (`49x36` – `67x28 px`) cộng nén video 720p khiến Tesseract OCR trả độ tin cậy thấp (`0.0–0.13`). Hệ thống giữ nguyên tắc an toàn **hiển thị `UNKNOWN` để cán bộ Admin đối chiếu trực tiếp từ ảnh crop phóng to**, tuyệt đối không tự tạo biển số giả.
2. **Hai clip `1795532625388` & `1795532625398`:** Không ép hạ ngưỡng để tạo sự kiện giả; `388` thiếu lịch sử xe trước vạch dừng từ đầu clip, `398` xe vào sát biên đáy khung hình `y=660`.
3. **AutoGeometry trên clip ngắn ít xe (`NEEDS_CONFIRMATION`):** Các clip ngắn 4–6 giây chỉ có 1–2 xe di chuyển nên AutoGeometry trung thực dừng ở `NEEDS_CONFIRMATION` và chờ Admin xác nhận hình học (Live Camera / Confirmed Upload), bảo đảm **0 vi phạm giả** trên luồng tự động.
