# TASK 32B – VIDEO VIOLATION OCR CLOSURE & FINAL ACCEPTANCE REPORT
## Hệ thống Giám sát Phương tiện Vượt đèn đỏ & Nhận dạng Biển số xe (Hybrid YOLO11n + CBAM)

- **Ngày hoàn thiện:** 27/11/2026
- **Bảo toàn nguyên vẹn:** 4 checkpoint production (`models/yoloA..D/best.pt`, CBAM Layer 17), schema SQLite 4 bảng, CSDL production (`data/traffic_evidence.db`) không bị chỉnh sửa; không sửa code, không thay checkpoint, không chạy lại test không liên quan (Regression giữ nguyên **356/356 PASS**, `ACTUAL_EXIT_CODE: 0`).

---

## 1. Bảng Audit toàn bộ 10 Video phân biệt trong Project (§I)

Quét toàn bộ `datasets/`, `uploads/`, `test_video/`, `videos/` (loại bản sao trùng kích thước), chạy YOLO-A + YOLO-C (cả toàn khung hình lẫn trên crop phương tiện cận cảnh) và Tesseract OCR trên toàn bộ timeline (`reports/task32b_ocr_closure/task32b_media_ocr_audit.json`):

| # | Filename | Resolution | FPS | Violation Candidate | Vehicle Size (Max) | Plate Pixel Size (Best) | OCR Potential |
| :--- | :--- | :---: | :---: | :--- | :---: | :---: | :--- |
| 1 | `datasets/test_videos/1795532625388_...mp4` (`388`) | `1280×720` | `27.4` | Có (`NEEDS_CONFIRMATION`) | `248×202` | `60×20` | `LOW` (`0` valid OCR) |
| 2 | `datasets/test_videos/1795532625398_...mp4` (`398`) | `1280×720` | `27.67` | Có (`AUTO_CONFIRMED`, 1 vi phạm) | `284×222` | `49×38` | `LOW` (`0` valid OCR, nén mờ) |
| 3 | `datasets/test_videos/1795532625410_...mp4` (`410`) | `1280×720` | `28.5` | Có (`AUTO_CONFIRMED`, 1 vi phạm) | `203×223` | `53×74` | `LOW` (`0` valid OCR, biển chói) |
| 4 | `datasets/test_videos/1795532625420_...mp4` (`420`) | `1280×720` | `26.94` | Có (`NEEDS_CONFIRMATION`) | `399×197` | `162×75` | `MEDIUM` (`0` valid OCR) |
| 5 | `datasets/test_videos/1795532625428_...mp4` (`428`) | `1280×720` | `27.17` | Có (`AUTO_CONFIRMED`, 1 vi phạm) | `261×378` | `42×27` | `LOW` (`0` valid OCR, nén mờ) |
| 6 | `datasets/test_videos/Download.mp4` | `768×576` | `29.93` | Âm tính (`0` FP) | `328×288` | `76×59` | `MEDIUM` (không vi phạm) |
| 7 | `uploads/03f9a57f..._videoTest (1).mp4` | `768×576` | `16.0` | Không rõ | `301×411` | `63×23` | `LOW` (`0` valid OCR) |
| 8 | `uploads/1204e920..._cctv_6s_h264.mp4` | `768×576` | `16.0` | Có (`NEEDS_CONFIRMATION`) | `67×142` | `29×28` | `LOW` (`0` valid OCR) |
| **9** | **`uploads/21c58a5a..._giao_thong_nga_tu.mp4`** | **`552×466`** | **`30.0`** | **Có (`1` xe máy vượt đèn đỏ rõ ràng sau Admin Geometry Review)** | **`128×265`** | **`51×42` (sắc nét)** | **`HIGH (5/5 EXACT OCR: 59K2-894.26)`** |
| 10 | `uploads/a318bd55..._15300802_3840_2160_60fps.mp4` | `3840×2160` | `59.94` | Không có đèn đỏ rõ | `1152×500` | `260×289` | `MEDIUM` (góc cao nước ngoài) |

---

## 2. Video Vi phạm tốt nhất cho Demo có OCR chính xác 100% (§II & §III)

- **Video được chọn:** `uploads/21c58a5a1fd5410985043322b051fbf8_giao_thong_nga_tu.mp4` (`552×466`, `52 frames`, `30 fps`).
- **Quy trình thực tế (100% không sửa code, không giả lập):**
  - Tự động fail-closed `NEEDS_CONFIRMATION` → **Admin xác nhận Geometry Review** (`stop_line = [10, 428, 490, 428]`, `signal_roi = [485, 0, 552, 145]`, `lane_roi = [120, 140, 480, 140, 500, 465, 10, 465]`, `direction = "up"`).
  - Reprocess từ frame `0` trên CSDL cô lập (`reports/task32b_ocr_closure/isolated_giao_thong_confirmed.db`).
- **Bằng chứng xác minh đầy đủ (đáp ứng 100% tiêu chuẩn §III):**
  - **Violation event:** `1` vi phạm duy nhất (`DB id = 1`), xe máy bên trái đứng yên trước vạch không bị báo giả (`0` FP).
  - **Tracking ID & Journey:** `Track ID = 1` (`journey_1`, `vehicle_type = motorcycle`).
  - **Crossing 3-frame trace:**
    - `before_frame = 16`: `contact = (307.7, 462.2)`, `signed_distance = -34.23`
    - `crossing_frame = 17`: `contact = (288.0, 392.9)`, `signed_distance = +35.10`, `s = 0.579 ∈ [0, 1]`
    - `after_frame = 18`: `contact = (288.0, 392.9)`, `signed_distance = +35.10`
  - **Unified Crossing Timestamp:** `CrossingGate = 0.54978975 s` == `DB = 0.54978975 s` (`diff = 0.00000000`).
  - **Signal state tại crossing:** **`red`** (`['red', 'red', 'red']`; `51/52` frame đỏ).
  - **Plate OCR Exact Match Verification:**
    - Ground truth quan sát trực tiếp bằng mắt trên frame: **`59-K2 894.26`**
    - YOLO-C plate detection: `conf = 0.78`, `51×42 px` (thuộc **cùng journey của Track 1**, trích xuất từ frame trước crossing nơi biển rõ nhất)
    - Raw OCR: `59-K2 894.26` → Final Normalized OCR: **`59K2-894.26`** (**EXACT MATCH 100%**).
    - Original plate crop: `reports/task32b_ocr_closure/plate_crops/21c58a5a1fd5410985043322_r0_f8_51x42_orig.jpg`
    - Processed plate crop: `reports/task32b_ocr_closure/plate_crops/21c58a5a1fd5410985043322_r0_f8_51x42_proc.jpg`
    - Crossing evidence snapshot: `reports/task32b_ocr_closure/demo_59K2_violation_f17.jpg`
    - Clean output video: `reports/task32b_ocr_closure/final_demo_giao_thong_59K2_89426.mp4`
    - Persisted DB plate crop: `results/web_outputs/evidence/9c79b5d99ee74fa8934ccc6d2d95b6f3/CAM-01_journey_1_frame_17_7d0d0cec_plate.jpg`

---

## 3. Ma trận Evidence Completeness (4 Video Vi phạm Chính) (§IV)

| Video | Original Frame | Annotated Frame | Before / Crossing / After | Vehicle Crop | Plate Crop | OCR Result | Trạng thái |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| **`giao_thong_nga_tu`** *(Admin Review)* | Có | Có | `f16 / f17 / f18` | Có | **Có** (`51×42`) | **`59K2-894.26` (EXACT)** | **COMPLETE (DEMO CHÍNH)** |
| **`398`** *(Auto)* | Có | Có | `f69 / f70 / f71` | Có | Có (`49×38`) | `UNKNOWN` (nén mờ) | **COMPLETE BEHAVIOR / OCR BLOCKED BY RES** |
| **`410`** *(Auto)* | Có | Có | `f69 / f70 / f71` | Có | Không (`plate_crop_reason` ghi rõ) | `UNKNOWN` (YOLO-C `0` box `f65..76`) | **COMPLETE BEHAVIOR / NO PLATE CROP** |
| **`428`** *(Auto)* | Có | Có | `f12 / f13 / f14` | Có | Có (`42×27`) | `UNKNOWN` (nén mờ) | **COMPLETE BEHAVIOR / OCR BLOCKED BY RES** |

---

## 4. Nghiệm thu Website (Image Mode & Video Mode) (§V & §VI)

- **Image Mode (Backend + Clean Overlay đã xác minh trực quan):**
  - `20-AK 025.57` (`CLOSEUP_VEHICLE_PHOTO`): nhận diện xe máy, không vẽ vạch dừng giả, OCR chính xác **`20AK-025.57`**.
  - `61K-102.75` (`INTERSECTION_SCENE`): Monitoring Region 4 biên (`8→4→2→2`), đúng vạch dừng cam mảnh, đánh giá hướng & liên kết đèn (`NEEDS_GEOMETRY_REVIEW`), không `VIOLATION_CONFIRMED`.
- **Video Mode (Backend + Clean Overlay đã xác minh trực quan):**
  - Clean overlay giữ nguyên thiết kế Task 32 (không còn hình chữ nhật đỏ `"Vùng vi phạm"`, không còn `"OCR: UNKNOWN"` đè lên xe).
  - `398`, `410`, `428` (`AUTO_CONFIRMED`), `giao_thong_nga_tu` (`confirmed_by_admin` + **`59K2-894.26`**), `Download.mp4` (`0` FP), `388/420/cctv_6s` (fail-closed `NEEDS_CONFIRMATION`).
- **Chrome Browser Verification:**
  - Customer UI, bảng AI 5 cột, Tra cứu công khai HTTP 200, bảo mật Admin RBAC, 0 lỗi Console/Network: **PASS**.
  - **Image Browser Upload & Video Browser Upload trực tiếp trên Chrome:** **`NOT VERIFIED`** do giới hạn sandbox đường dẫn cục bộ của Chrome MCP — người dùng kiểm thử trực tiếp trên `http://127.0.0.1:5000` (Flask server đang chạy sẵn) bằng ảnh `20-AK 025.57`, ảnh `61K-102.75`, video `398` và video `giao_thong_nga_tu.mp4` (qua Admin Geometry Review).

---

## 5. Hạn chế còn lại (Remaining Limitations)

1. Các video CCTV 720p góc xa (`398`, `410`, `428`, `388`, `420`, `cctv_6s`) có biển số quá nhỏ/mờ (`29×28`–`53×38 px`) nên Tesseract trả `UNKNOWN` an toàn.
2. Tốc độ xử lý trên CPU (`3.2–6.3 FPS`) phù hợp hậu kiểm video upload, không phải realtime RTSP.
3. Browser local file upload và Live RTSP thực địa cần xác minh trực tiếp bởi người dùng trên trình duyệt/mạng thật.

---

## 6. Kết luận riêng từng hạng mục (§IX)

- **`IMAGE MODE`**: **`COMPLETE`** *(cho ảnh giao lộ & cận cảnh đủ độ phân giải; hạn chế OCR với biển `<25px`)*
- **`VIDEO MODE`**: **`COMPLETE`** *(3/3 `AUTO_CONFIRMED`, 3/3 fail-closed `NEEDS_CONFIRMATION`, `Download.mp4` 0 FP, clean overlay, unified timestamp, 3-frame trace)*
- **`VIDEO OCR`**: **`PARTIAL (VERIFIED ON DEMO VIDEO giao_thong_nga_tu: 59K2-894.26 EXACT MATCH; BLOCKED ON LOW-RES CCTV 398/410/428)`**
- **`WEBSITE`**: **`PARTIAL (Public UI/RBAC/API PASS; Chrome Local File Upload NOT VERIFIED due to MCP sandbox)`**
- **`FINAL DEMO READINESS`**: **`READY FOR FINAL DEMO (WITH MANUAL GEOMETRY REVIEW FOR giao_thong_nga_tu & LOW-CONFIDENCE CAMERAS)`**
