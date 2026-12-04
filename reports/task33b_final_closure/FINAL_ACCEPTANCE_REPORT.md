# FINAL ACCEPTANCE REPORT — TASK 33B (PROJECT FREEZE)
## Hệ thống Giám sát và Phát hiện Phương tiện Vi phạm Lỗi Vượt đèn đỏ (Hybrid YOLO11n + CBAM)

- **Ngày đóng băng nghiệm thu:** 28/11/2026
- **Kiến trúc mục tiêu bảo toàn 100%:** Hybrid **YOLO11n + CBAM (Layer 17)** gồm `YOLO-A` (Vehicle), `YOLO-B V2` (Traffic Light), `YOLO-C` (Event-Gated License Plate + OCR), `YOLO-D` (Optional Stop-line Seg + OpenCV Hough) trên `.venv` Python `3.11.9` (`device=cpu`).
- **Phán quyết Nghiệm thu Cuối cùng (Final Verdict):** **`READY FOR FINAL DEFENSE & DEMO (WITH DOCUMENTED LIMITATIONS & MANUAL GEOMETRY REVIEW)`**

---

## 1. Kết quả thực hiện từng Phase (Tất cả 6 Phase)

| Phase | Nội dung chính | Kết quả thực tế | Bằng chứng |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Đối chiếu toàn bộ yêu cầu đồ án với mã nguồn & kết quả thực tế | Hoàn tất bảng 7 nhóm yêu cầu (`REQ-01`–`REQ-07C`), ghi nhận minh bạch file đề cương `.docx` nằm ngoài workspace | `REQUIREMENTS_TRACEABILITY_MATRIX.md` |
| **Phase 2** | Sửa 2 regression test bị `SKIPPED` & rà soát Geometry Review `388/420` | Đạt **`360/360 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED`** (`ACTUAL_EXIT_CODE: 0`); `388/420` giữ fail-closed an toàn | `FINAL_REGRESSION_RESULTS.txt` |
| **Phase 3** | Thực nghiệm khoa học **17 phương pháp tiền xử lý OCR (A–I + Prod)** | Chứng minh định lượng: `0/4` trên CCTV 720p mờ (`42×27`–`52×31 px`) do mất thông tin pixel nguồn; `C1_bicubic_2x` & `I2_lanczos3x_bilat_sharp` đạt `0% FAR` và nhanh hơn; giữ nguyên OCR production ổn định | `OCR_PREPROCESSING_COMPARISON.md`, `ocr_preprocessing_benchmark.json` |
| **Phase 4** | Kiểm chứng toàn bộ pipeline AI & Event-Gated YOLO-C | Chứng minh bằng log thực tế: `yoloC_analysis = 0` trên 6/6 video; `yoloC_event = 1` **chỉ** sau `VIOLATION_CONFIRMED` trên `398/410/428`; unified `crossing_timestamp` (`|diff|=0.00000000`), 3-frame trace | `official_6videos_integrated_e2e.json` |
| **Phase 5** | Nghiệm thu 6 video chính thức (`datasets/test_videos/`) & Website | `398/410/428`: `1` vi phạm/video (`0` FP, `0` dup); `388/420`: fail-closed `NEEDS_CONFIRMATION`; `Download.mp4`: `0` FP; Flask live `HTTP 200`, `0` lỗi Console/Network; Chrome local upload & Admin login giữ trung thực `NOT VERIFIED` | `FINAL_VIDEO_ACCEPTANCE_MATRIX.md` |
| **Phase 6** | Chạy regression cuối, xuất 5 tài liệu nghiệm thu & đóng băng sản phẩm | Hoàn tất đầy đủ 5 tài liệu chuẩn bảo vệ đồ án, bảo toàn 100% checkpoint & CSDL production | `reports/task33b_final_closure/*` |

---

## 2. Lệnh kiểm thử thực tế & Kết quả (Reproducible)

1. **Focused tests 2 file đã sửa:**
   - Lệnh: `.\.venv\Scripts\python.exe -m unittest tests\test_critical_image_geometry.py tests\test_task31_monitoring_region.py -v`
   - Kết quả: **`Ran 5 tests in 6.271s — OK (0 skipped)`**.
2. **Full Regression Suite (360 tests):**
   - Lệnh: `.\.venv\Scripts\python.exe scripts\run_regression.py --output reports\task33b_final_closure\FINAL_REGRESSION_RESULTS.txt`
   - Kết quả verbatim:
     - `Total collected : 360`
     - `Tests run       : 360`
     - `Passed          : 360`
     - `Failed          : 0`
     - `Errors          : 0`
     - `Skipped         : 0`
     - `Elapsed seconds : 35.536`
     - `ACTUAL_EXIT_CODE: 0`
3. **Phase 3 OCR Benchmark (17 cấu hình A–I):**
   - Lệnh: `.\.venv\Scripts\python.exe reports\task33b_final_closure\run_ocr_preprocessing_matrix.py`
   - Kết quả: `reports/task33b_final_closure/ocr_preprocessing_benchmark.json`.

---

## 3. Các tệp & hàm đã sửa trong Task 33B (Tối thiểu, không phá vỡ kiến trúc)

| Tệp | Hàm đã sửa | Lý do & Phạm vi |
| :--- | :--- | :--- |
| `tests/test_critical_image_geometry.py` | `test_ad_banner_outside_vehicle_or_upper_wall_never_drawn_as_plate` | Sửa đường dẫn fixture hardcode cũ sang glob `*94a446f7e031dcb1c8336c4dc3c19c40.jpg` để test chạy thật (không skip) |
| `tests/test_task31_monitoring_region.py` | `test_diagnostic_image_filters_far_upstream_motorbikes_from_monitoring_output` | Sửa đường dẫn fixture hardcode cũ sang glob `*94a446f7e031dcb1c8336c4dc3c19c40.jpg` để test chạy thật (không skip) |

*(Không sửa đổi bất kỳ checkpoint `models/yoloA..D/best.pt`, `ViolationEngine`, `CrossingGate`, `media_analysis.py`, `app.py`, hay schema SQLite nào trong Task 33B).*

---

## 4. Giới hạn còn tồn tại (Trung thực khoa học)

1. **Biển số CCTV 720p chính thức (`398`, `410`, `428`):** Kích thước biển số thực tế chỉ `42×27`–`52×31 px` và bị nén H.264 mờ → cả 17 phương pháp tiền xử lý đều trả `UNKNOWN` (`0% FAR` trên nhóm `A/C/I2`). Để đọc chính xác biển số video thực tế cần camera độ phân giải cao hơn (biển `>= 90×45 px`) hoặc mô hình nhận dạng chữ chuyên dụng (CRNN/PaddleOCR).
2. **Geometry Review cho góc camera thiếu đồng thuận (`388`, `420`):** Hệ thống giữ fail-closed `NEEDS_CONFIRMATION`, yêu cầu Admin xác nhận một lần trên giao diện Geometry Review.
3. **Kiểm thử trình duyệt thực tế & RTSP:** Browser local file upload và phiên đăng nhập Admin trên Chrome (`NOT VERIFIED` do sandbox MCP và chính sách không đặt mật khẩu mặc định) cùng luồng RTSP vật lý (`NOT VERIFIED` do chưa có camera IP thật) cần người dùng xác minh trực tiếp tại `http://127.0.0.1:5000` trước buổi bảo vệ.
4. **Hiệu năng CPU-only:** `4.24–7.91 FPS` trên 6 video chính thức — phù hợp demo hậu kiểm video upload, không phải realtime 25 FPS (cần PyTorch CUDA nếu triển khai realtime).

---

## 5. Kết luận nghiệm thu từng hạng mục (Đóng băng sản phẩm)

- **Kiến trúc Hybrid YOLO11n + CBAM & 4 Checkpoints:** **`COMPLETE`**
- **Detection, Monitoring Region, Tracking, CrossingGate, ViolationEngine:** **`COMPLETE`**
- **Event-Gated YOLO-C Architecture & Evidence/SQLite:** **`COMPLETE`**
- **Full Regression Suite (`360/360 PASS, 0 SKIPPED`):** **`COMPLETE`**
- **OCR trên Official CCTV 720p (`datasets/test_videos/`):** **`PARTIAL / BLOCKED BY SOURCE RESOLUTION`** *(trả `UNKNOWN` an toàn, `0%` bịa biển số)*
- **Website (Public UI / API / CPU Lifecycle):** **`COMPLETE`** | **Chrome Local Upload & Admin Session / Live RTSP:** **`NOT VERIFIED`**
- **Trạng thái sản phẩm:** **CHÍNH THỨC ĐÓNG BĂNG (FROZEN RELEASE CANDIDATE)** — sẵn sàng chuyển sang giai đoạn hoàn thiện báo cáo đồ án và chuẩn bị bảo vệ.
