# 17 – BÁO CÁO NGHIỆM THU TASK 40: LOẠI BỎ HỒ SƠ MÔ PHỎNG KHỎI TRANG QUẢN LÝ VI PHẠM

**Ngày nghiệm thu:** 2026-12-04  
**Trạng thái tổng thể:** **PASS**

---

## 1. Tóm tắt thay đổi đã thực hiện

| Hạng mục | File đã chỉnh sửa | Chi tiết thay đổi |
|---|---|---|
| **Giao diện thống kê 3 thẻ** | `templates/index.html` | Xóa hoàn toàn thẻ `Hồ sơ mô phỏng` (`#adminDemo`); giữ đúng 3 thẻ (`Vi phạm thực tế`, `Chờ xác minh`, `Đã xác minh`); đổi lưới `.admin-grid` từ `repeat(4,1fr)` sang `repeat(3,1fr)` (tự xếp 1 cột trên màn hình nhỏ `<=700px`) để cân đối. |
| **Lọc hiển thị bảng Hồ sơ vi phạm** | `templates/index.html`, `app.py` | `GET /api/admin/overview` gọi `get_admin_violations(100, include_demo=False)` (`COALESCE(test_only, 0) = 0`) và JS `loadAdminDashboard()` chỉ hiển thị bản ghi thực tế (`!r.test_only`). |
| **Chặn tự tái tạo dữ liệu demo khi khởi động** | `app.py` | Trong `if __name__ == "__main__":`, chỉ gọi `ensure_demo_profiles()` khi `demo_mode_enabled()` (`TRAFFIC_AI_DEMO_MODE=1`) được bật rõ ràng, tránh tái chèn `DEMO-29D1-56789` / `DEMO-30H-89234` vào CSDL thực tế sau khi khởi động lại Flask. |
| **Kiểm thử tự động** | `tests/test_admin_features.py` | Cập nhật kiểm tra HTML trang `/admin` phải có đúng `3` thẻ `.admin-stat` và không chứa `Hồ sơ mô phỏng` / `#adminDemo`; bổ sung test `test_task40_admin_overview_excludes_demo_and_counts_real_only`. |

**Phạm vi giữ nguyên không thay đổi:**
- Không sửa thuật toán nhận diện, pipeline YOLO-A/B/C/D, CBAM, ByteTrack, CrossingGate, ViolationEngine, OCR.
- Không thay đổi cấu trúc schema database (`violations`, `camera_zones`, `admin_accounts`).
- Không sửa chức năng xác minh (`verified`), bác bỏ (`rejected`), tra cứu (`/api/violations/search`), hay xuất PDF (`/api/admin/violations/<id>/report.pdf`).
- Không thêm dữ liệu giả thay thế hồ sơ đã xóa.

---

## 2. Đối soát dữ liệu hồ sơ trước và sau khi xóa

### 2.1. Bản ghi mô phỏng đã xác minh và xóa duy nhất

Kiểm tra trực tiếp bảng `violations` trong `data/traffic_evidence.db`:

| Trường dữ liệu | Giá trị của bản ghi đã xóa |
|---|---|
| `id` | `97` |
| `demo_event_code` | `DEMO-29D1-56789` |
| `plate` | `29D1-567.89` |
| `vehicle_type` | `motorcycle` |
| `camera_id` | `DEMO-CAM-01` |
| `status` | `test_pending` |
| `test_only` | `1` (xác nhận là dữ liệu demo, không phải vi phạm thực tế) |
| `violation_time` | `2025-01-15T09:10:00Z` |
| `created_at` | `2026-11-29T06:48:49.382Z` |
| Ảnh bằng chứng riêng (`evidence_path`, `vehicle_crop_path`, `plate_crop_path`, `original_frame_path`) | `None` (không có ảnh minh chứng riêng trên đĩa; chỉ tham chiếu ảnh minh họa tĩnh dùng chung `/static/demo-illustration.svg` — giữ nguyên file tĩnh này). |

Lệnh xóa đích danh: `DELETE FROM violations WHERE id = 97 AND demo_event_code = 'DEMO-29D1-56789' AND test_only = 1` → `rowcount = 1`.

### 2.2. Đối chiếu số lượng hồ sơ trước và sau khi xóa

| Chỉ số | Trước khi xóa | Sau khi xóa | Chênh lệch |
|---|---:|---:|---:|
| Tổng số dòng trong bảng `violations` | `7` | `6` | `-1` (chỉ xóa `ID=97`) |
| Số hồ sơ mô phỏng (`test_only = 1`) | `1` (`ID=97`) | `0` | `-1` |
| **Vi phạm thực tế (`real_total` / `total`)** | **`6`** | **`6`** | **`0` (giữ nguyên)** |
| **Chờ xác minh (`pending`)** | **`6`** | **`6`** | **`0` (giữ nguyên)** |
| **Đã xác minh (`verified`)** | **`0`** | **`0`** | **`0` (giữ nguyên)** |
| Số file ảnh minh chứng thực tế trên đĩa (`results/web_outputs/evidence/`) | `19` | `19` | `0` (100% nguyên vẹn & đọc được bằng OpenCV) |

### 2.3. Xác nhận 6 hồ sơ vi phạm thực tế được giữ nguyên

| ID | Biển số | Camera | Trạng thái | `test_only` | Tình trạng minh chứng |
|---:|---|---|---|---:|---|
| `1` | `30-H89234` | `CAM-01` | `pending` | `0` | Giữ nguyên (bản ghi lịch sử) |
| `82` | `12H-019.21` | `CAM-01` | `pending` | `0` | Giữ nguyên (4/4 ảnh đọc được) |
| `83` | `UNKNOWN` | `CAM-01` | `pending` | `0` | Giữ nguyên (4/4 ảnh đọc được) |
| `84` | `UNKNOWN` | `CAM-01` | `pending` | `0` | Giữ nguyên (4/4 ảnh đọc được) |
| `85` | `UNKNOWN` | `CAM-01` | `pending` | `0` | Giữ nguyên (3/4 ảnh đọc được) |
| `86` | `UNKNOWN` | `CAM-01` | `pending` | `0` | Giữ nguyên (4/4 ảnh đọc được) |

---

## 3. Kết quả kiểm thử và Regression

### 3.1. Kiểm tra giao diện & API trực tiếp trên bản sao CSDL sau làm sạch

- Trang `GET /admin`: chứa đúng **`3` thẻ `.admin-stat`** (`Vi phạm thực tế`, `Chờ xác minh`, `Đã xác minh`), lưới `grid-template-columns:repeat(3,1fr)`, không còn `#adminDemo` hay chữ `Hồ sơ mô phỏng` trong mục `#admin`.
- `GET /api/admin/overview`:
  - `overview`: `real_total=6`, `total=6`, `pending=6`, `verified=0`, `demo=0`.
  - `violations`: trả đúng `6` hồ sơ thực tế (`IDs: 86, 85, 84, 83, 82, 1`), `0` bản ghi mô phỏng.
- Chức năng không bị ảnh hưởng:
  - Tra cứu công khai `GET /api/violations/search?plate=12H-019.21` → `200 OK` (`1` bản ghi thực tế).
  - Xuất biên bản PDF `GET /api/admin/violations/82/report.pdf` → `200 OK` (`177,773 B`, header `%PDF-1.4`).

### 3.2. Kết quả Regression Suite (`scripts/run_regression.py`)

| Chỉ số | Kết quả |
|---|---|
| Tổng số test thu thập | `384` |
| Tests run | `384` |
| **PASS** | **`381`** |
| **FAIL** | **`0`** |
| **ERROR** | **`0`** |
| **SKIP** | **`3`** (3 test ảnh chẩn đoán tùy chọn từ Task 36B) |
| Thời gian chạy | `55.284s` |
| Exit code | `0` |
| CSDL `data/traffic_evidence.db` sau regression | Không thay đổi (`SHA-256 = 98C093D3337532F1A04D06FC4CDE31253B5738C1FE483189B722ECE8E3408B23`) |

---

## 4. Kết luận

**PASS** — Trang Hồ sơ vi phạm chỉ còn đúng 3 thẻ thống kê cân đối (`Vi phạm thực tế`, `Chờ xác minh`, `Đã xác minh`), bản ghi mô phỏng `DEMO-29D1-56789` (`ID=97`) đã được xóa hoàn toàn khỏi dữ liệu nghiệp vụ và không tự tái tạo khi khởi động lại Flask, toàn bộ `6` hồ sơ thực tế và `19/19` ảnh minh chứng được giữ nguyên vẹn, và toàn bộ bộ regression `381/384 PASS (0 FAIL, 0 ERROR)` đạt yêu cầu.
