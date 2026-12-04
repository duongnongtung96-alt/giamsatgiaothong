# TASK 14D — WEB UI VERIFICATION & MANUAL CHROME CHECKLIST

## 1. Kết quả kiểm chứng tự động (HTTP / SSR / RBAC / 23 ảnh CCTV thật)

Thực thi qua `ui_http_6bundles.json` trên cơ sở dữ liệu tạm cô lập nạp đủ **6 hồ sơ vi phạm CCTV thật** sau Task 14D (`388`, `398`, `410`, `420`, `428`, `cctv_6s_h264`):

- **Phân quyền Guest (chưa đăng nhập):**
  - `GET /` → `200 OK`
  - `GET /admin` → `302 Redirect` (chặn truy cập)
  - `GET /api/admin/violations` → `403 Forbidden`
  - `GET /api/camera-zones` → `403 Forbidden`
  - `GET /results/<evidence_path>` → `403 Forbidden`
- **Phiên Admin (`POST /api/login` → `200 OK`):**
  - `GET /admin` → `200 OK`
  - `GET /api/admin/violations` → `200 OK`, trả đủ **6/6 hồ sơ thật**
  - **23/23 tệp ảnh bằng chứng thật** (`5` hồ sơ × `4` ảnh + `1795532625410` × `3` ảnh vì đã loại bỏ biển phụ `TẬP LÁI`) đều trả **`HTTP 200`** và **giải mã OpenCV thành công**.
- **Trạng thái kiểm thử Chrome tự động:** **`NOT VERIFIED`** — công cụ `chrome_devtools` bị chặn bởi cấu hình máy host (`ENOENT DevToolsActivePort`), tuyệt đối không ghi `PASS` thay thế.

## 2. Hướng dẫn kiểm tra thủ công nhanh trên Chrome (5 bước — 3 phút)

1. Khởi chạy server từ thư mục dự án:
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
2. Mở Chrome tại `http://127.0.0.1:5000/`:
   - Kiểm tra tab **Tra cứu công khai** hiển thị gọn, không lộ danh sách hồ sơ Admin hay cấu hình vùng camera.
   - Chuyển sang tab **Nhận diện AI** và xác nhận 2 khung `#inputScreen` và `#outputScreen` có chiều rộng/tỷ lệ cân đối nhau.
   - Thử truy cập thẳng `http://127.0.0.1:5000/admin` khi chưa đăng nhập → xác nhận bị chuyển hướng/yêu cầu đăng nhập.
3. Đăng nhập tài khoản Admin → vào `/admin`:
   - Kiểm tra bảng **Danh sách vi phạm** hiển thị cột ảnh thumbnail thật (`.evidence-thumb`), hành vi `Vượt đèn đỏ`, loại phương tiện và biển số (hoặc `UNKNOWN`).
4. Bấm **Chi tiết** trên 1 hồ sơ vi phạm thật (ví dụ từ video upload đã xác nhận hình học):
   - Xác nhận modal hiển thị rõ đủ các ảnh bằng chứng thật (**Ảnh toàn cảnh gốc**, **Ảnh đã chú thích** có khung đỏ + `Vượt đèn đỏ` + `Loại: Car/Motorcycle` + ảnh inset biển số + `OCR: ...` + vạch dừng đỏ, **Ảnh crop phương tiện**, **Ảnh crop biển số**) và phát được video kết quả.
5. Kiểm tra tab **Cấu hình Camera** (Admin):
   - Xác nhận có thể vẽ/lưu riêng Stop-line, Signal ROI, Lane ROI, Direction cho từng `camera_id` mà không ảnh hưởng video upload.
