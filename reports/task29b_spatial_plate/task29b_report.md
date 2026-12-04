# TASK 29B — VISUAL DETECTION, SPATIAL FILTERING & LICENSE PLATE ACCURACY REPORT

**Ngày hoàn thành:** 2026-11-27  
**Nguyên tắc:** Giữ nguyên toàn bộ production checkpoints `models/yoloA..D/best.pt`, không huấn luyện baseline, không tạo pipeline mới, không hardcode tọa độ cho ảnh kiểm thử.

---

## 1. P0-1: Bảng thống kê Spatial Filtering theo từng giai đoạn (trên ảnh `858×611`)

| Giai đoạn lọc | Số phương tiện | Ghi chú kỹ thuật (Polygon-based, không hardcode) |
| :--- | :---: | :--- |
| **1. YOLO-A RAW (`conf=0.35`)** | **`8`** | Gồm ô tô bạc tiền cảnh, 4 xe máy, xe tải làn trái, xe tải bên ngoài mép trái và ô tô rất xa phía trên chân trời. |
| **2. Lọc theo `Road ROI [ESTIMATED]` (`DetectionFilter`)** | **`7` (loại `1` ngoài mặt đường)** | Dùng điểm tiếp đất bottom-center `(cx, y2)` qua `cv2.pointPolygonTest` + `DetectionFilter(corridor_rois=(road_poly,))` — loại bỏ xe tải bên lề trái & ô tô vượt trên chân trời khỏi hiển thị nghiệp vụ (vẫn giữ ở Admin Debug nếu bật). |
| **3. Thuộc `Lane ROIs [ESTIMATED]` (2 làn hướng giám sát)** | **`2`** | Ô tô bạc tiền cảnh (`Làn 1`) và xe máy đang di chuyển (`Làn 2`). |
| **4. Thuộc `Enforcement Corridor [CANDIDATE]` (làn đèn đỏ)** | **`1`** | Chỉ giữ phương tiện thuộc đúng hành lang đèn đỏ (`Làn 2 (đi thẳng)`); không đưa xe làn đối diện hay xe đỗ ngoài vỉa hè vào vùng xét vi phạm. |

---

## 2. P0-2: Sửa lỗi YOLO-C Plate Association (Loại bỏ triệt để biển quảng cáo `LALAMOVE`)

- **Nguyên nhân gốc (`app.py:3846-3848`):** Vòng lặp cũ vẽ mù mọi box YOLO-C toàn khung hình bằng nhãn `"Biển số"` **trước khi** kiểm tra liên kết phương tiện, khiến biển quảng cáo `LALAMOVE` trên thùng xe tải đỗ bên phải bị vẽ là biển số.
- **Khắc phục (`app.py:3846-3915`):**
  1. Gỡ bỏ vòng vẽ mù trước khi associate.
  2. Bổ sung `_is_valid_plate_for_vehicle(plate_det, veh_det)`: yêu cầu `>= 70%` diện tích biển nằm trong bbox phương tiện hợp lệ, vị trí tương đối nằm ở phần dưới thân xe (`rel_y >= 0.42` cho ô tô/xe tải/xe buýt, `>= 0.35` cho xe máy — loại hoàn toàn quảng cáo trên thành thùng xe tải), giới hạn tỷ lệ rộng & diện tích (`pw/vw <= 0.58`, `p_area/v_area <= 0.14`).
  3. Bổ sung `_is_ad_banner_text(details)`: loại bỏ các chuỗi chỉ có chữ cái không có chữ số (`>= 4` chữ cái, `0` chữ số như `LALAMO`/`LALAMC`).
- **Kết quả sau sửa:** **`0` biển quảng cáo `LALAMOVE`** trên ảnh đầu ra và trong `ocr_results`; chỉ còn đúng biển số thật `[426.7, 449.5, 467.9, 471.5]` gắn với ô tô bạc.

---

## 3. P0-3: Ma trận kiểm chứng OCR trên `61K-102.75` (Không tự sửa ký tự)

Đối chiếu đầy đủ 9 phương pháp tiền xử lý × 4 PSM (`6, 7, 8, 11`) trên cả 2 crop (`reports/task29b_spatial_plate/ocr_61K10275_matrix.json`):

| Crop nguồn | Kích thước gốc → 4× | Original (PSM 6/7) | Upscale 3×/4× | CLAHE 4× | Sharpen 4× | Otsu 4× | Adaptive 4× | Split 2 dòng (Otsu 4×, PSM 7) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Full-frame YOLO-C** | `41×21` → `164×84` | `19275` | `''` / `AAS` | `192.75 J` | `192-75` | `192-75` | `ISIK 31 402-` | top=`''`, bot=`1102-754` |
| **Vehicle-crop YOLO-C** | `52×24` → `208×96` | `1302.75` | `1102.75` (PSM11) | `''` | `''` | `''` | `1SK D C A` | top=`''`, bot=`1102-753.4` |

- **Kết luận trung thực:** Biển 2 dòng `61K / 102-75` ở kích thước gốc `41×21 px` (~9 px chiều cao mỗi dòng ký tự) nằm dưới ngưỡng vật lý của Tesseract LSTM (chỉ đọc được một phần dòng dưới `102.75`, không đọc được dòng trên `61K`). Hệ thống **giữ nguyên `UNKNOWN` an toàn** (không đoán ký tự) và lưu sẵn crop phóng lớn 4× CLAHE+Sharpen ([full_yoloC_41x21_up4x_clahe_sharp.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29b_spatial_plate/full_yoloC_41x21_up4x_clahe_sharp.png)) để Admin kiểm tra thủ công.

---

## 4. P1-4, P1-5 & P1-6: Xác minh Geometry, Đồng bộ Image/Video & Bằng chứng trực quan
- **Geometry JSON nhất quán (`after_task29b_result.json`):** `stop_line` tại `[146, 569, 725, 569]` (`source = yoloD+opencv_hough`, `white_paint_ratio = 0.946`, `CANDIDATE`), loại bỏ vạch mắt võng vàng và vạch đi bộ; 2 cụm đèn liên kết độc lập (`SIG-1 green 0.807 → LANE-1`, `SIG-2 red 0.725 → LANE-2`); luôn giữ `NEEDS_GEOMETRY_REVIEW` (`is_violation_ready = False`) trên ảnh tĩnh.
- **Đồng bộ Image ↔ Video:** Cả hai luồng đều dùng chung `DetectionFilter` polygon, chung bộ lọc biển số gắn với phương tiện (`_is_valid_plate_for_vehicle`), chung hệ tọa độ ảnh gốc; luồng video giữ nguyên temporal tracking/AutoGeometry/ViolationEngine (`398, 410, 428` auto-confirmed; `388, 420, cctv_6s_h264.mp4` `NEEDS_GEOMETRY_REVIEW`; `Download.mp4` `0` FP).
- **Ảnh Trước / Sau:**
  - Trước: `results/web_outputs/3ae23d4d76f24a548661497f2765a4fc_...c40_result.png` (dính quảng cáo `LALAMOVE`, không lọc ngoài đường, không có hình học).
  - Sau: [after_task29b_overlay.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29b_spatial_plate/after_task29b_overlay.png).
- **Giới hạn còn tồn tại:** (1) Biển số 2 dòng quá nhỏ (`<= 24px` chiều cao) trên ảnh toàn cảnh vẫn trả `UNKNOWN` do giới hạn độ phân giải của Tesseract; (2) Hình học trên ảnh tĩnh ở mức `ESTIMATED`/`CANDIDATE` (chưa có quỹ đạo thời gian).
