# 08 – DATABASE FORENSIC AUDIT (`data/traffic_evidence.db`)

Toàn bộ lược đồ dưới đây được đọc trực tiếp từ `sqlite_master`, `PRAGMA table_info`, `PRAGMA foreign_key_list` và `PRAGMA index_list` của `data/traffic_evidence.db`.

---

## 1. Tổng quan thực tế

- **Hệ quản trị CSDL:** SQLite 3 (`data/traffic_evidence.db`, đường dẫn có thể đổi qua biến môi trường `TRAFFIC_AI_DB_PATH`).
- **Số bảng nghiệp vụ thực tế:** **3 bảng** (`violations`, `camera_zones`, `admin_accounts`) + 1 bảng hệ thống `sqlite_sequence`.
- **Các thực thể KHÔNG có bảng riêng:** Không có bảng riêng `users`/`customers`, `vehicles`, `license_plates`, `evidences`, hay `processing_history` — thông tin phương tiện, biển số và đường dẫn 4 ảnh bằng chứng được lưu phi chuẩn hóa (denormalized) trực tiếp trong các cột và cột JSON `raw_metadata` của bảng `violations`; lịch sử upload job được giữ tạm trong RAM (`JOB_STATUS` tại `app.py:L155`), không lưu bảng DB.
- **Ràng buộc khóa ngoại (Foreign Keys):** **`0` khóa ngoại vật lý** (`PRAGMA foreign_key_list` trả rỗng cho cả 3 bảng). Liên kết `violations.camera_id` → `camera_zones.camera_id` là **quan hệ logic ở tầng ứng dụng**.

---

## 2. Sơ đồ ERD thực tế

```mermaid
erDiagram
    admin_accounts {
        TEXT username PK
        TEXT password_hash "NOT NULL (Werkzeug hash)"
        TEXT role "NOT NULL DEFAULT 'admin'"
        INTEGER is_active "NOT NULL DEFAULT 1"
        TEXT created_at "NOT NULL UTC ISO"
        TEXT last_login_at
    }

    camera_zones {
        INTEGER id PK "AUTOINCREMENT"
        TEXT camera_id "NOT NULL (versioned rows)"
        REAL stop_line_ratio "NOT NULL DEFAULT 0.74"
        INTEGER stop_line_x1 "NOT NULL DEFAULT 0"
        INTEGER stop_line_x2 "NOT NULL DEFAULT 0"
        INTEGER stop_line_y1
        INTEGER stop_line_y2
        INTEGER stop_line_configured "NOT NULL DEFAULT 0"
        TEXT direction "DEFAULT 'straight'"
        TEXT allowed_direction
        TEXT location
        TEXT signal_roi_json
        TEXT lane_roi_json
        TEXT direction_vector_json
        TEXT vehicle_detection_roi_json
        INTEGER reference_width
        INTEGER reference_height
        TEXT established_at "NOT NULL UTC ISO"
    }

    violations {
        INTEGER id PK "AUTOINCREMENT"
        TEXT plate
        TEXT vehicle_type
        TEXT camera_id "Logical ref -> camera_zones.camera_id"
        TEXT location
        TEXT violation_time
        TEXT reason
        TEXT light_state
        REAL confidence
        TEXT source_path
        TEXT result_path
        TEXT status "DEFAULT 'pending'"
        TEXT raw_metadata "JSON metadata + original_frame_path + ocr"
        TEXT created_at "NOT NULL UTC ISO"
        TEXT session_id
        INTEGER frame_index
        REAL source_timestamp_seconds
        INTEGER track_id
        TEXT evidence_path
        TEXT vehicle_crop_path
        TEXT plate_crop_path
        INTEGER test_only "NOT NULL DEFAULT 0"
        TEXT demo_event_code "UNIQUE partial index"
        REAL crossing_timestamp_seconds
        REAL confirmation_timestamp_seconds
        INTEGER crossing_frame_index
        INTEGER confirmation_frame_index
    }

    camera_zones ||--o{ violations : "logical link on camera_id (no SQL FK)"
```

---

## 3. Data Dictionary chi tiết từng bảng

### 3.1. Bảng `violations` (27 cột — hiện có `8` dòng trong DB production)
- **Primary Key:** `id INTEGER PRIMARY KEY AUTOINCREMENT`
- **Indexes:** `idx_demo_event_code` (`CREATE UNIQUE INDEX idx_demo_event_code ON violations(demo_event_code) WHERE demo_event_code IS NOT NULL`)
- **Nhóm cột chính:**
  - Định danh phương tiện & hành vi: `plate` (TEXT), `vehicle_type` (TEXT), `reason` (TEXT), `light_state` (TEXT), `confidence` (REAL).
  - Nguồn & thời gian: `camera_id` (TEXT), `location` (TEXT), `violation_time` (TEXT), `created_at` (TEXT NOT NULL), `session_id` (TEXT), `track_id` (INTEGER), `frame_index` (INTEGER), `source_timestamp_seconds` (REAL), `crossing_timestamp_seconds` (REAL), `confirmation_timestamp_seconds` (REAL), `crossing_frame_index` (INTEGER), `confirmation_frame_index` (INTEGER).
  - Bằng chứng & tệp liên kết: `source_path` (TEXT), `result_path` (TEXT), `evidence_path` (TEXT), `vehicle_crop_path` (TEXT), `plate_crop_path` (TEXT), `raw_metadata` (TEXT JSON — lưu thêm `original_frame_path`, `raw_ocr`, `ocr_confidence`, `stop_line_coords`, `corridor_id`, `vehicle_journey_id`...).
  - Vòng đời & mô phỏng: `status` (TEXT DEFAULT `'pending'`: `pending`, `verified`, `rejected`, `processed`, `test_pending`), `test_only` (INTEGER NOT NULL DEFAULT `0`), `demo_event_code` (TEXT).

### 3.2. Bảng `camera_zones` (18 cột — hiện có `131` dòng phiên bản cấu hình)
- **Primary Key:** `id INTEGER PRIMARY KEY AUTOINCREMENT`
- **Cơ chế phiên bản hóa:** Mỗi lần Admin lưu cấu hình cho `camera_id` sẽ chèn thêm dòng mới kèm `established_at`; `CameraConfigService` truy vấn bản ghi mới nhất theo `ORDER BY id DESC LIMIT 1`.
- **Các cột hình học JSON:** `signal_roi_json`, `lane_roi_json`, `direction_vector_json`, `vehicle_detection_roi_json`, cùng `stop_line_x1/y1/x2/y2`, `stop_line_ratio`, `stop_line_configured`, `allowed_direction`, `reference_width`, `reference_height`, `location`.

### 3.3. Bảng `admin_accounts` (6 cột — hiện có `1` tài khoản nội bộ; không xuất tên/mật khẩu thực)
- **Primary Key:** `username TEXT PRIMARY KEY` (index tự động `sqlite_autoindex_admin_accounts_1`)
- **Cột:** `username`, `password_hash` (NOT NULL, hàm băm `werkzeug.security.generate_password_hash`), `role` (NOT NULL DEFAULT `'admin'`), `is_active` (NOT NULL DEFAULT `1`), `created_at` (NOT NULL), `last_login_at`.
