# TASK 33C — DANH SÁCH KIỂM TRA DEMO BẢO VỆ ĐỒ ÁN (FINAL DEMO CHECKLIST)

**Dự án:** Hệ thống giám sát và phát hiện phương tiện vi phạm vượt đèn đỏ sử dụng AI (Hybrid YOLO11n + CBAM)  
**Trạng thái hệ thống:** Sẵn sàng trình diễn ổn định (đã khắc phục triệt để lỗi 500 Admin, `365/365` test PASS, `6/6` video chính thức không lỗi).

---

## 1. Checklist chuẩn bị trước giờ bảo vệ

- [x] **4 Production Checkpoints nguyên vẹn (CBAM Layer 17):** `models/yoloA/best.pt`, `models/yoloB/best.pt`, `models/yoloC/best.pt`, `models/yoloD/best.pt`.
- [x] **Thư mục tạm ASCII trên ổ `D:`:** `D:\traffic_ai_tmp` (`>230 GB` trống, tránh hoàn toàn lỗi `C:` đầy `ENOSPC` và lỗi đường dẫn Unicode của Tesseract).
- [x] **Production DB an toàn:** `data/traffic_evidence.db` không bị làm bẩn bởi dữ liệu test.
- [x] **Full Regression:** `365/365 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED`.
- [x] **Live Server:** `.\.venv\Scripts\python.exe app.py` đang chạy tại `http://127.0.0.1:5000`.

## 2. Kịch bản trình diễn (Demo Script) khuyến nghị cho Hội đồng

1. **Demo 1 — Luồng giám sát vi phạm E2E đủ 4 mô hình trên Admin (`/admin#nhan-dien-ai`):**
   - Tải lên video `1795532625398_...mp4` hoặc `1795532625428_... - Copy.mp4`.
   - Trình bày chính xác luồng thực thi 2 pha của 4 mô hình Hybrid YOLO11n + CBAM (Layer 17):
     - **Pha 0 (Khởi tạo hình học):** `YOLO-D (segment + CBAM)` phối hợp `YOLO-A/B` xác định vạch dừng (`Stop-line`) và `Monitoring Region`.
     - **Pha 1 (Giám sát từng khung hình):** `YOLO-A + CBAM` → `Monitoring Region` → `ByteTrack` → `YOLO-B + CBAM (Đỏ)` → `CrossingGate` & `ViolationEngine (VIOLATION_CONFIRMED)` → `Event-gated YOLO-C + CBAM` → `Tesseract OCR` → `Evidence 4/4` → `SQLite` → `Web UI`.
   - Chỉ ra bảng chứng cứ hiển thị **ảnh crop phương tiện + ảnh crop biển số** và lý do fail-closed `UNKNOWN` (0% FAR, không bịa biển số khi camera CCTV nén H.264 mờ).
2. **Demo 2 — Cơ chế an toàn Fail-Closed (`NEEDS_CONFIRMATION`):**
   - Tải lên `1795532625388_...mp4` hoặc `Download.mp4`: hệ thống tự động yêu cầu xác minh hình học, `0` báo lỗi giả (`0 FP`).
3. **Demo 3 — Khả năng đọc chính xác biển số (OCR Exact Match) khi đủ độ phân giải:**
   - Trình diễn ảnh cận cảnh biển số rõ (`20A-155.46` / `20AK-025.57`) hoặc trích xuất `59K2-894.26` để chứng minh cùng pipeline YOLO-C + Tesseract đạt **Exact Match với 0% FAR** khi biển số đạt ngưỡng vật lý `>= 18–20 px/ký tự`.
4. **Trả lời câu hỏi phản biện về giới hạn OCR trên CCTV góc xa:**
   - Trình bày bảng đo đạc thực nghiệm (`TASK33C_OCR_AND_PLATE_VALIDATION.md`): trên ảnh `61K-102.75` (`28×15 px`, `7–8 px/dòng`) và 3 video CCTV (`398`, `410`, `428`), chiều cao ký tự nằm dưới ngưỡng giải mã vật lý của Tesseract 5 LSTM (~16–20 px/ký tự).
   - Hướng phát triển tiếp theo: bổ sung camera góc gần hơn hoặc tích hợp mô hình neural LPR/OCR chuyên biệt cho biển số độ phân giải thấp (PaddleOCR / CRNN fine-tuned trên biển số VN).

## 3. Ghi nhận trạng thái trung thực cuối cùng

| Hạng mục | Trạng thái |
|---|---|
| Sửa lỗi P0 HTTP 500 trên `/admin#nhan-dien-ai` | **PASS** |
| Khôi phục xử lý 6/6 video chính thức (`3/6` AUTO_CONFIRMED, `3/6` fail-closed, `0` lỗi) | **PASS** |
| Full Regression Suite (`unittest discover -s tests`) | **PASS (`365/365`)** |
| `ONE_COMPLETE_END_TO_END_DEMO` (video ô tô có Exact OCR) | **FAIL (BLOCKED BY INPUT VIDEO RESOLUTION)** |
