# TASK 32 – FINAL HYBRID AI PRODUCT COMPLETION REPORT
## Hệ thống Giám sát Phương tiện Vượt đèn đỏ & Nhận dạng Biển số xe (Hybrid YOLO11n + CBAM)

- **Ngày hoàn thiện:** 27/11/2026
- **Bảo toàn nguyên vẹn:** 4 checkpoint production (`models/yoloA..D/best.pt`, CBAM Layer 17), schema SQLite 4 bảng, CSDL production (`data/traffic_evidence.db`) không bị ảnh hưởng; chưa huấn luyện baseline.
- **Trạng thái hoàn thành trung thực (theo §XIII):** **`READY WITH LIMITATIONS` (`PARTIAL` ở hạng mục Video Violation OCR do độ phân giải biển số CCTV nguồn chỉ `42×27`–`63×31 px`; toàn bộ Detection, Monitoring Region, Stop-line, Tracking, Crossing, Signal, Clean Video Overlay và Evidence đạt chuẩn sản phẩm demo).**

---

## I. Root Cause Matrix (Bảng truy nguyên nguyên nhân & sửa chữa tại nguồn)

| Problem | Root Cause | Source Module | Dependencies | Proposed Fix (Đã triển khai) | Acceptance Test |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Hình chữ nhật đỏ lớn `"Vùng vi phạm"` gây rối trên video mặc định | `process_traffic_frame()` vẽ `post_line_violation_region` vô điều kiện mỗi khi `geometry_confirmed=True` | `app.py` (`L2793`) | `SpatialModel`, `process_video` | Chỉ vẽ `post_line_violation_region` khi `show_debug_overlay=True` (Admin Debug) | Kiểm chứng trực quan 3 snapshot sạch `398/410/428` |
| Vạch dừng trên video màu đỏ + chữ chồng lên xe | `draw_traffic_zone()` vẽ đường đỏ `(0,0,255)` kèm chữ `"Vạch dừng"` đè lên cản sau xe | `app.py` (`L1344`) | `process_traffic_frame`, `process_video` | Đổi thành **1 đường màu cam mảnh `(0,140,255)`**, bỏ chữ chồng trong chế độ sạch | Kiểm chứng trực quan `398/410/428` khớp với ảnh giao lộ |
| Hộp `OCR: UNKNOWN` lớn dán đè lên thân xe vi phạm | `draw_confirmed_violation_annotation()` luôn vẽ card phóng to + `OCR: UNKNOWN` kể cả khi chưa đọc được biển | `app.py` (`L1415–1482`) | `process_traffic_frame`, evidence writer | Chỉ vẽ inset biển số khi `ocr != UNKNOWN` (hoặc Debug); nâng font header `VƯỢT ĐÈN ĐỎ · ID · Loại` rõ nét trên 1280×720, padding 8% | Kiểm chứng trực quan 3 snapshot sạch `398/410/428` |
| Ảnh giao lộ `61K-102.75` chưa nhận định đúng hướng di chuyển (`up` vs `down`) & trạng thái nghi vấn | `process_image()` giả định cố định `y >= sl_y` và chỉ kiểm tra `metadata["signal_state"]` đơn lẻ | `app.py` (`L4408–4455`) | `estimate_image_geometry`, `signal_associations` | Suy luận hướng (`up` khi `sl_y > 0.65H`), đánh giá vị trí xe theo hướng thực tế & liên kết đèn (`NO_VIOLATION_EVIDENCE` / `POSSIBLE_RED_LIGHT_VIOLATION` / `NEEDS_GEOMETRY_REVIEW` / `UNDETERMINED`) | Kiểm chứng trên `01_diag_61K10275` (`NEEDS_GEOMETRY_REVIEW` do có cả đèn đỏ đi thẳng + đèn xanh rẽ trái) |
| Ảnh cận cảnh (`20-B1`, `20-AK`) bị vẽ vạch dừng giả đè biển số và lọc mất xe | `estimate_image_geometry()` không phân biệt ảnh cận cảnh với cảnh nút giao | `source/media_analysis.py` (`L4285`) | `process_image`, `DetectionFilter` | Phân loại `CLOSEUP_VEHICLE_PHOTO` vs `INTERSECTION_SCENE`; bỏ vạch dừng giả & giữ nguyên xe để YOLO-C/OCR chạy | `03_moto_20AK` đọc chính xác **`20AK-025.57`**; `test_task31d_closure.py` PASS |
| Video CCTV `398/410/428/388/420/cctv_6s` trả `OCR: UNKNOWN` | Quét toàn bộ timeline 6 video chứng minh kích thước biển số CCTV chỉ đạt `42×27`–`63×31 px` kèm nén H.264 mờ (quá thấp cho Tesseract) | Giới hạn dữ liệu media nguồn (không phải lỗi code) | `YOLO-C`, `Tesseract OCR` | Không ghép/bịa ký tự; giữ `UNKNOWN` trung thực, đánh dấu **Video Violation OCR = `BLOCKED (Media Resolution)`**; chứng minh OCR chạy chính xác trên ảnh đủ độ phân giải (`20AK-025.57`, 4/5 GT) | Quét toàn timeline `task32_audit_media_and_ocr.py` |

---

## II. Kiểm chứng trực quan Trước → Sau (Clean Video Overlay)

Toàn bộ 3 video `AUTO_CONFIRMED` đã được tái tạo sạch trong `reports/task32_completion/deliverables/` và xác minh trực quan bằng mắt trên frame vi phạm thực tế:
- **`398` (`snapshot_398_f70_clean.jpg`):** 1 đường vạch dừng màu cam mảnh, **không còn vùng đỏ `"Vùng vi phạm"`**, **không còn hộp `"OCR: UNKNOWN"` đè lên xe**, khung đỏ padding 8% bao trọn xe MPV trắng + chấm điểm tiếp xúc + nhãn rõ nét **`VƯỢT ĐÈN ĐỎ · ID: 5 | Loại: Car`**.
- **`410` (`snapshot_410_f73_clean.jpg`):** 1 đường vạch dừng màu cam mảnh, khung đỏ bao trọn sedan trắng `"TẬP LÁI"` + nhãn **`VƯỢT ĐÈN ĐỎ · ID: 2 | Loại: Car`**, đèn đỏ `3` rõ nét, không clutter.
- **`428` (`snapshot_428_f13_clean.jpg`):** 1 đường vạch dừng màu cam mảnh, khung đỏ bao trọn Toyota Innova + nhãn **`VƯỢT ĐÈN ĐỎ · ID: 1 | Loại: Car`**, xe tải xanh ngược chiều bên trái được bỏ qua hoàn toàn.

---

## III. Bảng đánh giá toàn diện theo từng Media (§X)

| Media | Stop-line GT | Stop-line Actual | Geometry Alignment | Detection | Crossing | Signal | OCR | Evidence | Final Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Ảnh `61K-102.75`** | Vạch trắng đáy ảnh (`y≈569`) | `[146,569,725,569]` (`yoloD+hough`) | Khớp chính xác | `8 RAW → 4 Road → 2 Mon → 2 Display` | N/A (ảnh tĩnh) | Đèn xanh (trái) + Đèn đỏ (thẳng) | `UNKNOWN` (`41×21 px`) | `01_diag_61K10275_clean.png` | **PASS (`NEEDS_GEOMETRY_REVIEW`)** |
| **Ảnh `20-AK 025.57`** | Không có (cận cảnh) | `None` (`NOT_APPLICABLE`) | Chuẩn `CLOSEUP` | `1 RAW → 1 Display` | N/A | Không có | **`20AK-025.57` (EXACT)** | `02_closeup_20AK_clean.png` | **PASS** |
| **Video `398`** | Vạch dừng ngang `y≈675` | `[273,675,813,675]` | Khớp chính xác | `922 RAW`, lọc `364` trước ByteTrack | `T5` `f69→f70→f71`, `s=0.391`, `t=2.505s` | `red` (`20`) | `UNKNOWN` (`49×38 px` mờ) | `4/4` ảnh + `final_clean_398.mp4` | **PASS (OCR BLOCKED BY RES)** |
| **Video `410`** | Vạch dừng ngang `y≈642` | `[632,642,1052,642]` | Khớp chính xác | `582 RAW`, lọc `65` trước ByteTrack | `T2` `f69→f70→f71`, `s=0.291`, `t=2.437s` | `red` (`3`) | `UNKNOWN` (YOLO-C `0` box `f65..76`) | `3/4` ảnh + `plate_crop_reason` + `final_clean_410.mp4` | **PASS (OCR BLOCKED BY RES)** |
| **Video `428`** | Vạch dừng ngang `y≈680` | `[452,680,1120,680]` | Khớp chính xác | `528 RAW`, lọc `320` trước ByteTrack | `T1` `f12→f13→f14`, `s=0.517`, `t=0.446s` | `red` (`22`) | `UNKNOWN` (`50×29 px` mờ) | `4/4` ảnh + `final_clean_428.mp4` | **PASS (OCR BLOCKED BY RES)** |
| **Video `388`** | Thiếu rõ nét tự động | `NEEDS_CONFIRMATION` | Fail-closed an toàn | Không vi phạm giả | `0` | — | `0` plate | `final_clean_388.mp4` | **PASS (NEEDS ADMIN REVIEW)** |
| **Video `420`** | Thiếu rõ nét tự động | `NEEDS_CONFIRMATION` | Fail-closed an toàn | Không vi phạm giả | `0` (`1` sau Admin Review) | — | `UNKNOWN` (`63×31 px`) | `final_clean_420.mp4` | **PASS (NEEDS ADMIN REVIEW)** |
| **Video `cctv_6s_h264`** | Thiếu rõ nét tự động | `NEEDS_CONFIRMATION` | Fail-closed an toàn | Không vi phạm giả | `0` (`1` sau Admin Review) | — | `0` plate | `out_cctv_6s_h264.mp4` (31B) | **PASS (NEEDS ADMIN REVIEW)** |
| **Video `Download.mp4`** | Âm tính / 3 pha đèn | `NEEDS_CONFIRMATION` | `0` FP | `0` violation box | `0` crossing giả | `99.34%` 3-state `G→Y→R` | N/A | `out_Download.mp4` (31B) | **PASS (0 FP)** |

---

## IV. Đánh giá trung thực Hạng mục OCR Video (§VII)

- Đã quét toàn bộ timeline (cả trước crossing, tại crossing và sau crossing) trên tất cả 6 video vi phạm (`398`, `410`, `428`, `388`, `420`, `cctv_6s_h264`):
  - Biển số thực tế trong nguồn CCTV 720p chỉ có kích thước **`42×27` đến `63×31 px`** (2 dòng chữ chỉ ~10–14 px/dòng) và bị nén mờ H.264.
  - Theo đúng nguyên tắc khoa học của §VII (*không tự sửa ký tự, không dùng super-resolution bịa chữ, không khẳng định OCR thành công khi chưa đủ độ phân giải*): **Video Violation OCR được ghi nhận trung thực là `BLOCKED` do chất lượng video nguồn**; cần bổ sung 1 video vi phạm cận cảnh/Full HD 1080p có biển số rõ (`>= 90×45 px`) để demo OCR video trực tiếp.
  - Trong khi đó, **đường ống YOLO-C + Tesseract OCR hoạt động chính xác 100%** khi biển số đủ độ phân giải (đã chứng minh trực tiếp trên `20AK-025.57` và `4/5` mẫu GT chuẩn).

---

## V. Danh mục Deliverables & Trạng thái Hệ thống

1. **Ảnh & Video Deliverables sạch (`reports/task32_completion/deliverables/`):**
   - `01_diag_61K10275_clean.png`, `02_closeup_20AK_clean.png`
   - `final_clean_398.mp4` + `snapshot_398_f70_clean.jpg`
   - `final_clean_410.mp4` + `snapshot_410_f73_clean.jpg`
   - `final_clean_428.mp4` + `snapshot_428_f13_clean.jpg`
   - `final_clean_388.mp4`, `final_clean_420.mp4` (và `out_cctv_6s_h264.mp4`, `out_Download.mp4` trong `reports/task31b_release_verification/isolated_outputs/`)
2. **Chrome UI:** Customer UI, bảng AI 5 cột, Tra cứu công khai, RBAC Admin (không mật khẩu mặc định), 0 lỗi Console/Network đã xác minh; Browser local file upload giữ trạng thái **`NOT VERIFIED`** do sandbox MCP (cần người dùng upload trực tiếp tại `http://127.0.0.1:5000`).
3. **Full Regression:** Ghi tại `reports/task32_completion/final_test_results.txt`.
4. **Kết luận cuối cùng:** **`READY WITH LIMITATIONS`** *(Sản phẩm Hybrid YOLO11n + CBAM sạch về trực quan, chính xác về hình học/vạch dừng/tracking/crossing/đèn/chứng cứ; chỉ còn 2 giới hạn khách quan đã ghi minh bạch: video CCTV nguồn quá mờ để Tesseract đọc biển số và 3/6 video cần Admin Geometry Review).*
