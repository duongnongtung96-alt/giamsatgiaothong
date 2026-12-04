# TASK 14C — WEB UI & RBAC FINAL ACCEPTANCE REPORT

## 1. Phạm vi và phương pháp kiểm thử

Để tránh mọi sai lệch hoặc dữ liệu giả lập, kiểm thử giao diện và phân quyền trong Task 14C được thực hiện trên **máy chủ cô lập với cơ sở dữ liệu SQLite tạm thời** được nạp đúng **4 gói bằng chứng CCTV thật** thu từ Task 14B (`1795532625410`, `1795532625420`, `1795532625428`, `cctv_6s_h264`), tuyệt đối không đọc/ghi production DB `data/traffic_evidence.db`.

Hai lớp xác minh đã được triển khai:
1. **Kiểm thử trình duyệt Chrome tương tác trực tiếp (`browser` subagent → `http://127.0.0.1:5059`)** — kiểm tra hiển thị trực quan, click modal và đo kích thước pixel CSS thực.
2. **Kiểm thử giao thức HTTP, SSR HTML/DOM, RBAC và giải mã 16/16 ảnh CCTV thật qua Flask `test_client()`** (`scratch/verify_ui_http_real_bundles.py`) kết hợp bộ test tự động `tests/test_task14b_visual_evidence_ui.py` và `tests/test_admin_features.py`.

## 2. Kết quả kiểm thử trình duyệt Chrome trực tiếp (`NOT VERIFIED — BLOCKED BY HOST`)

- **Trạng thái:** **`NOT VERIFIED` (Bị chặn bởi cấu hình máy chủ host, không do lỗi ứng dụng)**.
- **Thông báo lỗi chính xác từ `chrome_devtools`:**
  `Could not connect to Chrome. Cause: Could not find DevToolsActivePort for chrome at C:\Users\ADMIN\AppData\Local\Google\Chrome\User Data\DevToolsActivePort (ENOENT)`.
- **Nguyên tắc trung thực:** Không giả lập hay suy đoán kết quả render trực quan trên Chrome. Máy chủ xem trước tạm trên cổng `5059` đã được dừng sạch ngay sau khi ghi nhận lỗi kết nối DevTools. Sinh viên cần mở trực tiếp `http://127.0.0.1:5000` trên Chrome trước buổi bảo vệ để rà soát bằng mắt lần cuối.

## 3. Kết quả kiểm thử HTTP, SSR HTML/JS, RBAC và 16 ảnh CCTV thật (`VERIFIED — PASS`)

### 3.1. Ma trận phân quyền RBAC (Guest/Customer vs Admin)

| Kịch bản kiểm tra | Endpoint / Trang | Vai trò | Mã HTTP thực tế | Kết quả |
| :--- | :--- | :--- | :---: | :---: |
| Trang chủ công khai | `GET /` | Guest | `200` | PASS (`#inputScreen`, `#outputScreen` có mặt; `#adminEvents` bị ẩn hoàn toàn) |
| Tra cứu công khai | `GET /api/violations?plate=UNKNOWN` | Guest | `200` | PASS (ẩn hồ sơ thật chưa duyệt, chỉ trả phạm vi công khai được phép) |
| Truy cập trang Admin trực tiếp | `GET /admin` | Guest | `302` | PASS (chuyển hướng, chặn truy cập) |
| Gọi API danh sách vi phạm Admin | `GET /api/admin/violations` | Guest | `403` | PASS (từ chối nghiêm ngặt) |
| Gọi API cấu hình vùng camera | `GET /api/camera-zones` | Guest | `403` | PASS (từ chối nghiêm ngặt) |
| Truy cập trực tiếp ảnh bằng chứng | `GET /results/evidence/.../annotated_frame.jpg` | Guest | `403` | PASS (không lộ ảnh bằng chứng ra ngoài) |
| Đăng nhập Admin (`admin_qa`) | `POST /api/login` | Admin | `200` | PASS (cấp phiên hợp lệ) |
| Truy cập dashboard Admin | `GET /admin` | Admin | `200` | PASS (có `.evidence-thumb`, `#violationDetailBody`, `openViolationDetailModal`, `#inputScreen`, `#outputScreen`) |
| Tải danh sách 4 vi phạm thật | `GET /api/admin/violations` | Admin | `200` | PASS (`admin_list_count = 4`) |

### 3.2. Kiểm tra phục vụ 16/16 ảnh bằng chứng CCTV thật (4 hồ sơ × 4 ảnh)

Tất cả 16 tệp JPEG thật từ 4 video CCTV đều trả về **HTTP `200`** và **giải mã OpenCV thành công** (không có ảnh placeholder, không có đường dẫn gãy):

| ID | Video CCTV thật | Detail / Evidence API | `healthy` | Original Frame (`HTTP 200`) | Annotated Frame (`HTTP 200`) | Vehicle Crop (`HTTP 200`) | Plate Crop (`HTTP 200`) |
| :---: | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| 1 | `1795532625410...mp4` | `200 / 200` | `True` | `1280x720` (`177,638 B`) | `1280x720` (`196,921 B`) | `201x216` (`13,791 B`) | `65x40` (`1,663 B`) |
| 2 | `1795532625420...mp4` | `200 / 200` | `True` | `1280x720` (`202,240 B`) | `1280x720` (`223,586 B`) | `187x185` (`10,970 B`) | `67x28` (`1,511 B`) |
| 3 | `1795532625428...mp4` | `200 / 200` | `True` | `1280x720` (`149,731 B`) | `1280x720` (`168,968 B`) | `206x232` (`12,189 B`) | `49x36` (`1,533 B`) |
| 4 | `cctv_6s_h264.mp4` | `200 / 200` | `True` | `768x576` (`135,339 B`) | `768x576` (`147,913 B`) | `68x142` (`5,358 B`) | `10x9` (`717 B`) |

## 4. Kết luận nghiệm thu UI & RBAC

- **I. Admin & RBAC:** **`PASS`** (kiểm tra đủ cả 2 chiều cho phép/từ chối trên mọi route nhạy cảm và ảnh `/results/...`).
- **H. Web UI:** **`PARTIAL`** — Toàn bộ hợp đồng HTML/CSS/JS, SSR, API chi tiết và phục vụ 16/16 ảnh CCTV thật đều **PASS**, nhưng kiểm thử tương tác chuột/CSS trực quan trên trình duyệt Chrome sống đang ở trạng thái **`NOT VERIFIED`** do máy host chưa bật Chrome remote debugging (`DevToolsActivePort`).
