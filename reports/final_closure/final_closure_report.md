# FINAL CLOSURE — BÁO CÁO BÀN GIAO ĐÓNG BĂNG HỆ THỐNG (28/11/2026)

**Hệ thống:** Nhận dạng phương tiện vi phạm vượt đèn đỏ & biển số xe (Đồ án tốt nghiệp H02)  
**Regression cuối cùng (`scripts/run_regression.py`):** **338/338 PASS** (`Failed: 0`, `Errors: 0`, `Skipped: 0`, **`ACTUAL_EXIT_CODE: 0`**, 27.460s)

---

## 1. Kết quả Public Auto Upload trên đủ 7 video chính thức (`POST /api/upload`, 0 lần gọi Confirm API)

| Video | Trạng thái AutoGeometry | Violation Ready | Stop-line (Auto) | Red Frames | Confirmed Violations | Evidence (`Veh / Plate / Orig / Ann`) | OCR |
|---|---|---|---|---|---|---|---|
| **`388`** | **`AUTO_CONFIRMED`** | `True` | `[215, 636, 866, 636]` | `113` | **`1`** (`car`, `f014`) | `1 / 1 / 1 / 1` | `UNKNOWN` |
| **`398`** | **`AUTO_CONFIRMED`** | `True` | `[273, 675, 813, 675]` | `142` | **`1`** (`car`, `f070 / 2.505s`) | `1 / 1 / 1 / 1` | `UNKNOWN` |
| **`410`** | **`AUTO_CONFIRMED`** | `True` | `[632, 642, 1052, 642]` | `121` | **`1`** (`car`, `f070`) | `1 / 0* / 1 / 1` (*từ chối `TẬP LÁI`*) | `UNKNOWN` |
| **`428`** | **`AUTO_CONFIRMED`** | `True` | `[452, 680, 1120, 680]` | `103` | **`1`** (`car`, `f013`) | `1 / 1 / 1 / 1` | `UNKNOWN` |
| **`420`** | `NEEDS_CONFIRMATION` | `False` | `None` | `0` | `0` (giữ an toàn) | `0 / 0 / 0 / 0` | — |
| **`cctv_6s_h264.mp4`** | `NEEDS_CONFIRMATION` | `False` | `[443, 422, 676, 422]` (candidate) | `0` | `0` (giữ an toàn) | `0 / 0 / 0 / 0` | — |
| **`Download.mp4` (âm tính)** | `NEEDS_CONFIRMATION` | `False` | `None` | `0` | **`0` (0 FP)** | `0 / 0 / 0 / 0` | — |

---

## 2. Nguyên nhân cụ thể cho 2 video giữ trạng thái `NEEDS_CONFIRMATION`

1. **`420` (`420_geometry_overlay.jpg`):** Xe máy và ô tô tối màu dừng/di chuyển đè trực tiếp lên vạch sơn trắng mờ ở phần đường dưới (`y ≈ 675`), khiến nền trung vị không có vạch sơn liền đạt `solidity >= 0.85`. Hệ thống giữ an toàn `NEEDS_CONFIRMATION` (không bịa vạch dừng). Khi cấu hình cố định qua `Camera giao thông`, `420` phát hiện chính xác `1` vi phạm (`car`, `red: 130`).
2. **`cctv_6s_h264.mp4` (`cctv_6s_geometry_overlay.jpg`):** Mặt đường bê tông sáng có bóng râm cột/cây đổ ngang mạnh tại `y = 422` nằm phía trên vạch dừng thật (`y = 475`), gây nhiễu tương phản ngang. Cổng an toàn của AutoGeometry giữ trạng thái `NEEDS_CONFIRMATION` thay vì tạo vi phạm trên bóng râm. Khi cấu hình cố định qua `Camera giao thông`, `cctv_6s_h264.mp4` phát hiện chính xác `1` vi phạm (`motorcycle`, `red: 95`).

---

## 3. Kiểm tra hình học thực tế (Stop-line & Violation Region)

- **`398_geometry_overlay.jpg`:** `Road ROI` phủ đúng mặt đường, `Target Lane (up)` bám đúng làn tiếp cận, `Stop-line (273,675)-(813,675)` có 2 đầu mút nằm trùng vạch sơn trắng thực tế, `Violation Region (Zone 3)` nằm ngay phía sau vạch theo chiều xe đi lên, `Associated Signal` khóa đúng cụm đèn cột bên phải.
- **`388, 410, 428`:** Stop-line tự động lần lượt ở `y = 636, 642, 680`, cắt đúng target lane và loại bỏ hoàn toàn phương tiện ở làn đối diện / xe dừng trước vạch.

---

## 4. Trạng thái kiểm thử Chrome / Web UI, Evidence & Regression

- **Chrome trực tiếp (Live Browser Click-Through):** **`NOT VERIFIED`** — máy chủ hiện chưa bật `DevToolsActivePort` trên Google Chrome nên browser automation không thể kết nối. Toàn bộ hợp đồng HTML/JS, RBAC (`Customer` không cấu hình camera, `Admin` cấu hình tại `Camera giao thông`), ẩn Geometry Review trên tab `Nhận diện AI`, đổi tên `Hồ sơ vi phạm`, tách hồ sơ `DEMO`, và `GET /api/admin/violations/<id>/report.pdf` đã được kiểm chứng tự động qua Flask `test_client()` và unit tests.
- **Evidence & OCR:** 4/4 video `AUTO_CONFIRMED` đều có đầy đủ `vehicle_crop`, `original_frame`, `annotated_frame`, `track_id`, `timestamp`; 3/4 có `plate_crop` đúng xe vi phạm (`410` từ chối đúng `TẬP LÁI`); OCR giữ trung thực `UNKNOWN` khi biển số quá nhỏ/mờ (không đoán bừa ký tự sai).
- **Full Regression cuối cùng:** Chạy một lần duy nhất qua `scripts/run_regression.py` → **`338/338 PASS`**, `Failed: 0`, `Errors: 0`, **`ACTUAL_EXIT_CODE: 0`** (`final_test_results.txt`).
