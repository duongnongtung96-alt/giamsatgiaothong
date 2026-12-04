# TASK 29C — HYBRID SYSTEM CROSS-IMAGE & VIDEO VALIDATION REPORT

**Ngày hoàn thành:** 2026-11-27  
**Phạm vi:** Kiểm chứng tính tổng quát hậu Task 29A & 29B trên 6 bối cảnh ảnh giao thông đa dạng và chạy lại E2E toàn bộ 7 video (không thay checkpoint, không tạo pipeline thứ hai, không sửa code mới).

---

## Tổng hợp Trạng thái Nghiệm thu (Mục A–J)

| Mục | Hạng mục | Trạng thái | Tóm tắt bằng chứng thực tế |
| :---: | :--- | :---: | :--- |
| **A** | **Diagnostic Image Acceptance** (`3ae23d4d...c40.jpg`, `61K-102.75`) | **COMPLETE** | Đã mở kiểm tra trực quan ảnh sau xử lý (`after_task29b_overlay.png` / `out_01_diag_vn_intersection.png`): hiển thị đủ `Road ROI [ESTIMATED]`, 2 `Lane ROIs`, `Enforcement Corridor [CANDIDATE]`, `Stop-line [CANDIDATE · yoloD+opencv_hough]` tại `(146,569)-(725,569)` (`white_paint_ratio=0.946`), 2 mũi tên liên kết `Đèn xanh` / `Đèn đỏ`, lọc sạch xe lề trái & ô tô vượt chân trời, **0 box quảng cáo `LALAMOVE`**, biển `61K-102.75` (`41×21 px`) gắn đúng ô tô bạc và giữ `UNKNOWN` trung thực. |
| **B** | **Multi-Image Spatial Filtering** (6 bối cảnh giao thông thực tế) | **COMPLETE** | Đã chạy `process_image()` và kiểm tra trực quan đầu ra trên 6 ảnh giao thông đa dạng (nhiều làn, xe ở xa, làn đối diện, ô tô, xe máy, xe tải, vạch đi bộ, vạch mắt võng). Spatial filtering loại trung bình `1–11` phương tiện ngoài `Road ROI` trên mỗi ảnh mà không làm mất phương tiện chính trong làn giám sát. *(Chi tiết bảng bên dưới.)* |
| **C** | **YOLO-C Plate Association** | **COMPLETE** | `_is_valid_plate_for_vehicle()` + `_is_ad_banner_text()` hoạt động đúng trên cả ô tô (`01_diag`: chỉ giữ biển xe bạc, loại `LALAMOVE`) và xe máy (`03_ngatu_motorbike_plate`: gắn đúng biển số sau xe máy và đọc chính xác **`59K2-894.26`**). Không gán nhầm biển quảng cáo hay biển của xe khác. |
| **D** | **OCR Validation** | **COMPLETE (Small GT)** | Tách bạch kết quả: trên `5` ảnh biển rõ độc lập có GT thủ công (`IMG_02, 05, 06, 07, 09`): Detection `5/5 (100%)`, Exact Match **`4/5 (80.0%)`** (gồm `59K2-894.26` xác minh lại trên `03_ngatu`), Char Accuracy **`42/43 (97.7%)`**, False Acceptance **`0/5 & 0/4 (0.0%)`**. Trên `61K-102.75` (`41×21 px`), giữ `UNKNOWN` an toàn do dưới ngưỡng phân giải vật lý của Tesseract. |
| **E** | **Image / Video Shared Geometry Contract** | **COMPLETE** | Cả `process_image()` (`estimate_image_geometry`) và `process_video()` (`estimate_upload_context`) đều dùng chung hệ tọa độ pixel gốc, chung `DetectionFilter` polygon, chung `_is_valid_plate_for_vehicle`, chung chuẩn trạng thái `ESTIMATED / CANDIDATE / VALIDATED / UNKNOWN` và không bao giờ dùng hình học ảnh tĩnh để kết luận trajectory/crossing trên video. |
| **F** | **Video End-to-End Retest (7 videos)** | **COMPLETE** | Chạy lại 100% 7 video hậu Task 29B (`seven_video_post29b_retest.csv`): **0 regression** — `398` (`T5@f70 red`), `410` (`T2@f70 red`), `428` (`T1@f13 red`) giữ nguyên `AUTO_CONFIRMED` với `1` vi phạm/video + đủ evidence; `388, 420, cctv_6s_h264.mp4` giữ an toàn `NEEDS_GEOMETRY_REVIEW`; `Download.mp4` **`0` False Positive**. |
| **G** | **Browser UI (Chrome)** | **PARTIAL** | Server Flask chạy live tại `http://192.168.1.16:5000`: đã xác minh trực tiếp trên Chrome (RBAC `/admin` redirect `302` + modal xác thực, giao diện công khai sạch 5 cột, `Tra cứu` `200`, `0` lỗi JS / `0` lỗi `500`); chỉ bước chọn file local `upload_file` trong Chrome DevTools MCP bị chặn bởi sandbox workspace roots (đã kiểm chứng bù bằng HTTP `POST /api/upload` trực tiếp). |
| **H** | **Performance** | **COMPLETE** | Ảnh tĩnh (`process_image`): `469–707 ms/ảnh` (ảnh không OCR) / `3.3–5.7s` (khi có OCR đa pass). Video E2E hậu 29B trên CPU: **`3.73 – 7.42 FPS`** trên 7 video. |
| **I** | **Regression** | **COMPLETE** | Không sửa thêm code trong Task 29C; bảo toàn kết quả regression mới nhất **`348/348 PASS`**, `Failed: 0`, `Errors: 0`, `ACTUAL_EXIT_CODE: 0`. |
| **J** | **Remaining Limitations** | **DOCUMENTED** | (1) Biển 2 dòng rất nhỏ (`<= 24px` chiều cao như `61K-102.75` trên ảnh toàn cảnh) trả `UNKNOWN`; (2) `3/6` video clip ngắn/nhiều cụm đèn cần duyệt hình học thủ công `NEEDS_GEOMETRY_REVIEW`; (3) Chạy CPU-only (`3.7–7.4 FPS`); (4) Dataset ảnh training gốc nằm trên Colab/Drive. |

---

## Chi tiết Bảng B — Multi-Image Spatial Filtering & Plate Validation (6 cảnh thực tế)

Nguồn: [multi_image_spatial_validation.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29c_cross_validation/multi_image_spatial_validation.csv)

| Scene | Kích thước | Raw (YOLO-A) | Road ROI | Lane ROIs | Corridor | Filtered Out | Signals Assoc | Stop-line Source | Plates Assoc (OCR) | Latency |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `01_diag_vn_intersection` | `858×611` | 8 | 7 | 2 | 1 | 1 | 2 (`G, R`) | `yoloD+opencv_hough` | 1 (`UNKNOWN`, 0 ad) | `5,674 ms` |
| `02_upload_suv_stopline` | `869×524` | 4 | 3 | 0 | 0 | 1 | 0 | `yoloD` | 0 (`UNKNOWN`) | `469 ms` |
| `03_ngatu_motorbike_plate` | `552×466` | 13 | 2 | 0 | 0 | 11 | 1 | `none` | **1 (`59K2-894.26`)** | `3,352 ms` |
| `04_vid388_f60_crosswalk` | `1280×720` | 8 | 5 | 2 | 2 | 3 | 1 (`R`) | `yoloD` | 0 (`UNKNOWN`) | `672 ms` |
| `05_vid420_f60_twoway` | `1280×720` | 7 | 6 | 2 | 2 | 1 | 2 (`R, R`) | `none` | 0 (`UNKNOWN`) | `707 ms` |
| `06_download_f90_multiveh` | `768×576` | 17 | 16 | 0 | 0 | 1 | 0 | `yoloD` | 0 (`UNKNOWN`) | `638 ms` |

---

## Chi tiết Bảng F — 7-Video End-to-End Retest hậu Task 29B

Nguồn: [seven_video_post29b_retest.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29c_cross_validation/seven_video_post29b_retest.csv)

| Video | Frames | Processing FPS | Raw / Filtered Veh | Tracks | Signal RED / UNK | Geometry Ready | Violations & Crossing | Evidence |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `388...mp4` | 119 | `7.36` | 864 / 357 | 3 | 0 / 119 | False | 0 (`NEEDS_GEOMETRY_REVIEW`) | 0 |
| `398...mp4` | 146 | `4.18` | 922 / 92 | 2 | **145 / 1** | **True** | **1 (`T5@f70 red`)** | **1/1** |
| `410...mp4` | 133 | `6.36` | 582 / 133 | 1 | **132 / 1** | **True** | **1 (`T2@f70 red`)** | **1/1** |
| `420...mp4` | 131 | `7.01` | 1,090 / 389 | 9 | 0 / 131 | False | 0 (`NEEDS_GEOMETRY_REVIEW`) | 0 |
| `428...mp4` | 104 | `3.73` | 528 / 104 | 1 | **103 / 1** | **True** | **1 (`T1@f13 red`)** | **1/1** |
| `cctv_6s_h264.mp4` | 96 | `7.42` | 314 / 23 | 3 | 0 / 96 | False | 0 (`NEEDS_GEOMETRY_REVIEW`) | 0 |
| `Download.mp4` | 452 | `7.25` | 7,218 / 5,154 | 62 | 0 / 452 | False | **0 (`0 FP`)** | 0 |
