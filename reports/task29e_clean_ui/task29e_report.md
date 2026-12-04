# TASK 29E — SIMPLIFY TRAFFIC MONITORING UI & FINALIZE VEHICLE VIOLATION LOGIC

**Ngày hoàn thành:** 2026-11-27  
**Bảo toàn:** Giữ nguyên toàn bộ kiến trúc & checkpoint `models/yoloA..D/best.pt`, ByteTrack, AutoGeometry, ViolationEngine, Tesseract OCR, SQLite, Flask; không huấn luyện baseline; không xóa dữ liệu geometry ở backend.

---

## 1. Các thay đổi đã triển khai ([app.py](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/app.py))
1. **Giao diện mặc định tối giản (`draw_image_geometry_overlay(..., show_debug_overlay=False)`):**
   - **Chỉ hiển thị:** Bounding box phương tiện thuộc vùng giám sát (`Ô tô`, `Xe máy`, `Xe tải`, `Xe buýt`), **1 đường Stop-line mảnh màu cam rõ ràng**, trạng thái đèn tín hiệu (`Đèn đỏ` / `Đèn vàng` / `Đèn xanh`), và khung đỏ vi phạm khi ViolationEngine xác nhận.
   - **Ẩn hoàn toàn mặc định:** Road ROI polygon phủ mặt đường, Lane polygons, Enforcement Corridor polygon, mũi tên movement đỏ/xanh và các nhãn `ESTIMATED`/`CANDIDATE` chồng lên ảnh.
2. **Giữ nguyên chế độ Admin Debug (`show_debug_overlay=True`):**
   - Toàn bộ lớp hình học (`APPROACH-1 Road ROI`, `Approach Corridor`, mũi tên tín hiệu, nguồn Stop-line) và JSON API `geometry` + `vehicle_filtering_trace` được bảo toàn 100% cho Admin kiểm tra khi bật toggle.
3. **Không ghi đè `UNKNOWN` lên biển số (`app.py:3933-3940`):**
   - Biển số đọc xác minh được (như `59K2-894.26` trên `03_motorbike_clean.png`) vẫn vẽ box tím rõ ràng; biển chưa đọc được (`UNKNOWN` như `61K-102.75` trên `01_diag_clean_default.png`) **không vẽ nhãn `UNKNOWN` đè che khuất vùng biển số trên ảnh gốc**, vẫn giữ `UNKNOWN` trung thực trong dữ liệu API & bảng kết quả.

---

## 2. Kết quả Nghiệm thu Thực tế

| Hạng mục | Trạng thái | Bằng chứng |
| :--- | :---: | :--- |
| **Ảnh tĩnh (`01_diag`, `03_motorbike`, `04_vid388`)** | **COMPLETE** | Giao diện sạch ([01_diag_clean_default.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29e_clean_ui/01_diag_clean_default.png), [03_motorbike_clean.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29e_clean_ui/03_motorbike_clean.png), [04_vid388_clean.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29e_clean_ui/04_vid388_clean.png)); lọc đúng `4/8` phương tiện trong `APPROACH-1` (loại xe tải ngược chiều, xe tải lề trái, ô tô xa, xe máy vỉa hè); 1 đường Stop-line sắc nét; không còn `UNKNOWN` che biển `61K-102.75`; biển `59K2-894.26` hiển thị chính xác; không tạo violation giả trên ảnh tĩnh. |
| **Chế độ Admin Debug** | **COMPLETE** | [01_diag_admin_debug.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29e_clean_ui/01_diag_admin_debug.png) giữ nguyên đầy đủ lớp hình học khi bật `show_debug_overlay=True`. |
| **Video E2E & ViolationEngine (7 videos)** | **COMPLETE** | `398, 410, 428`: `AUTO_CONFIRMED`, `1` vi phạm/video đúng frame crossing khi `RED`, đủ 4/4 ảnh bằng chứng; `388, 420, cctv_6s_h264.mp4`: `NEEDS_GEOMETRY_REVIEW`; `Download.mp4`: `0` FP (`99.34%` 3 trạng thái trong confirmed ROI). |
| **Full Regression** | **COMPLETE** | **`348/348 PASS`**, `Failed: 0`, `Errors: 0`, `37.510s`, **`ACTUAL_EXIT_CODE: 0`** ([final_test_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29e_clean_ui/final_test_results.txt)). |
