# TASK 33C — NGHIỆM THU TRÌNH DUYỆT & SERVER TRỰC TIẾP (BROWSER ACCEPTANCE)

**Server trực tiếp:** `http://127.0.0.1:5000` (đang chạy ổn định với bản vá Task 33C, `RUNTIME_TMP_DIR = D:\traffic_ai_tmp`).

---

## 1. Các hạng mục đã xác minh tự động (HTTP/API & Unit Regression)

| Hạng mục | Kết quả | Bằng chứng |
|---|---|---|
| Khởi động Flask server với `D:\traffic_ai_tmp` | **PASS** | `RUNTIME_TMP_DIR = D:\traffic_ai_tmp` (ASCII, ổ `D:` còn `234.31 GB` trống) |
| `POST /api/upload` chế độ Admin (`mode="monitoring"`) | **PASS** | `6/6` video chính thức (gồm `428`) trả HTTP `200`, `0` lỗi `500` (`verify_admin_and_6videos.json`) |
| Xử lý lỗi `ENOSPC` (`errno=28`) | **PASS** | Trả HTTP `507` + thông báo tiếng Việt rõ ràng (`test_enospc_error_handler_returns_507`) |
| Tesseract OCR qua `D:\traffic_ai_tmp` | **PASS** | `0` lỗi `ocr_exception` / `OCR_UNAVAILABLE` (`test_ocr_on_ascii_tmp_does_not_hit_ocr_exception`) |
| Bảng vi phạm UI (`templates/index.html`) | **PASS** | Hiển thị cả `ev.vehicle_crop_path` + `ev.plate_crop_path` và chú thích `UNKNOWN` rõ ràng (`test_violation_table_template_renders_plate_crop_and_unknown_note`) |
| Bộ kiểm thử hồi quy toàn dự án | **PASS** | **`365/365 PASS, 0 FAIL, 0 ERRORS, 0 SKIPPED`** (`46.540s`) |

## 2. Hạng mục thao tác chọn tệp thủ công trên trình duyệt thật (User Browser Verification)

Do giới hạn sandbox của trình duyệt tự động không thể mở hộp thoại chọn tệp cục bộ ngoài thư mục gốc, trạng thái tương tác file-picker trên Chrome thật được ghi nhận trung thực là **`NOT VERIFIED BY AUTOMATED FILE PICKER`** — người dùng có thể kiểm chứng trực tiếp trong 30 giây theo 4 bước sau:

1. Mở trình duyệt tới `http://127.0.0.1:5000/admin#nhan-dien-ai` (đăng nhập tài khoản Admin).
2. Chọn video `datasets/test_videos/1795532625428_213613169602811173_4786259612591525823 - Copy.mp4` và bấm **Xử lý**.
3. Xác nhận: **không còn lỗi** `"Lỗi hệ thống nội bộ khi xử lý yêu cầu"`, tiến trình chạy hoàn tất, video kết quả hiển thị đầy đủ.
4. Kiểm tra bảng **Danh sách sự kiện vi phạm**: xác nhận hiển thị `1` xe `Car`, biển số `UNKNOWN` kèm chú thích `Biển nhỏ/mờ (chưa đủ rõ cho OCR)`, cột **Chứng cứ** hiển thị song song ảnh crop xe và ảnh crop biển số.
