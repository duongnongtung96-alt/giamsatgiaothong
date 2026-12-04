# BÁO CÁO HOÀN THÀNH — TASK 11A: VIOLATION RECORD & EVIDENCE MANAGEMENT BACKEND
## Hoàn thiện backend quản lý vòng đời hồ sơ vi phạm và bằng chứng (Không làm giao diện)

- **Ngày hoàn thành:** 23/11/2026  
- **Backup trước sửa:** `.codex_backups/task11a_before/` (`3` tệp)  
- **Phạm vi triển khai:**
  - **Tạo mới 1 module backend:** [source/violation_record_service.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/source/violation_record_service.py) (`ViolationRecordService`, `StagedEvidenceBundle`, `write_evidence_image_atomic`, `verify_readable_image`, `compute_event_dedup_key`).
  - **Cập nhật 1 tệp production:** [app.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/app.py) (nối `VIOLATION_RECORD_SERVICE` vào `record_violation`, `_violation_row_to_dict`, `write_evidence_image`, `_live_camera_processor`, `process_video`, và các route `/api/admin/violations*`).
  - **Tạo mới 1 bộ test tích hợp:** [tests/test_task11a_violation_evidence_backend.py](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/tests/test_task11a_violation_evidence_backend.py) (phủ đủ `15` kịch bản bắt buộc Mục 8 + tích hợp thực tế Mục 9 trên DB tạm và thư mục evidence tạm).
- **Bảo vệ dữ liệu & chống hồi quy:**
  - **KHÔNG** sửa giao diện (`templates/index.html`), **KHÔNG** sửa YOLO checkpoints, **KHÔNG** sửa DB production (`data/traffic_evidence.db`) hay thay đổi schema DB production, **KHÔNG** sửa Validator (`source/plate_validator.py`), AutoGeometry (`source/media_analysis.py`), hay Task 10A (`source/camera_config_service.py`).
  - **SHA-256:** **`40/40` tệp bảo vệ MATCH**, `0` sai lệch ngoài kế hoạch, `1/1` tệp sửa theo kế hoạch (`app.py`) — [sha256_verification.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/sha256_verification.txt).
  - **Full Regression + Tests mới:** **`215/215 PASS`** (`208/208` mốc tích hợp Task 10A + `7` test tích hợp mới phủ toàn bộ `15` kịch bản bắt buộc & Mục 9, exit code `0`) — [test_results.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/test_results.txt).

---

## 1. Kết quả kiểm chứng theo từng tiêu chí hoàn thành (Mục 12)

| Tiêu chí | Bằng chứng xác minh thực tế | Trạng thái |
|---|---|---|
| **1. Ghi hồ sơ thật vào DB tạm & lưu đầy đủ thông tin** | Tái sử dụng trực tiếp bảng `violations` (không đổi schema); lưu đủ `camera_id`, `track_id`, `vehicle_type`, `plate`, `raw_ocr`, `plate_classification`, `plate_reason_code`, `violation_time`, `light_state`/`signal_state_at_crossing`, `stop_line_coords`, `geometry_source`, `status`, `evidence_path`/`vehicle_crop_path`/`plate_crop_path`, `created_at`, `updated_at`. | **PASS** |
| **2. Evidence thực sự tồn tại & giải mã được bằng OpenCV** | Ghi atomic qua `.tmp` + `cv2.imdecode` + `os.replace()`. Kiểm tra vật lý bằng OpenCV cả required (`evidence_path`, `vehicle_crop_path`) lẫn optional (`plate_crop_path`). Tên file duy nhất `{camera}_{entity}_frame_{frame}_{nonce}.jpg` chống ghi đè. Chặn file thiếu/rỗng/hỏng (`ValueError`, `0` dòng DB). | **PASS** |
| **3. Chống ghi trùng P0 (cùng track, re-run, reconnect, retry, đồng thời)** | `threading.RLock()` + SQLite `BEGIN IMMEDIATE` + 3 lớp dedup (`vehicle_journey_id`, `track_id`, và `event_dedup_key` xuyên session theo `camera_id`, không phụ thuộc biển số). Đã kiểm chứng: gửi lại cùng session (`1` dòng), camera reconnect đổi `session_id` (`1` dòng), retry sau `OperationalError` (`1` dòng), `4` thread gửi đồng thời (`1` dòng, `3` duplicate), và chạy lại video `cctv_6s_h264.mp4` 2 lần khác `session_id` (`run1=1`, `run2=0` mới). | **PASS** |
| **4. Nhất quán DB ↔ Filesystem & Đối soát/Phục hồi** | Compensation tự xóa file staged khi DB thất bại hoặc event trùng lặp; `reconcile_evidence()` đối soát toàn bộ hồ sơ thật với đĩa bằng OpenCV, gắn cờ `missing_evidence`/`corrupt_evidence`, dọn `.tmp` mồ côi mà **tuyệt đối không xóa** file đang được hồ sơ tham chiếu; chặn duyệt `verified` khi hồ sơ thiếu evidence (`400`); xóa hồ sơ chỉ xóa file không còn tham chiếu. | **PASS** |
| **5. OCR `UNKNOWN` an toàn & vòng đời trạng thái** | OCR lỗi/rác (`???garbage???` hoặc crop CCTV siêu nhỏ trên `cctv_6s_h264.mp4`) được lưu chuẩn là `UNKNOWN`, giữ nguyên `raw_ocr`, không biến thành biển số giả. Hỗ trợ đầy đủ `ai_detected`, `pending`, `verified`, `rejected`, `processed`; pipeline AI luôn ghi `pending` và không tự xác minh. | **PASS** |
| **6. API truy xuất, lọc & phân quyền Backend** | Bổ sung `GET /api/admin/violations` (lọc theo `plate`, `camera_id`, `status`, `start_time`, `end_time`), `GET /api/admin/violations/<id>`, `GET /api/admin/violations/<id>/evidence`, `POST /api/admin/violations/reconcile`, nâng cấp `review` & `DELETE`. Guest/Customer nhận **`403`** trên mọi API Admin; Public `/api/violations*` ẩn hồ sơ chưa duyệt và cắt sạch đường dẫn nội bộ/OS path. | **PASS** |
| **7. Cô lập Camera A/B & không làm hỏng Task 10A / Upload** | `CAM-A` và `CAM-B` cùng `track_id=55` tại cùng timestamp tạo `2` hồ sơ riêng biệt; toàn bộ test Task 10A (`test_task10a_live_camera_backend.py`) và Task 08B (`test_task08b_autogeometry_fixes.py`) tiếp tục `PASS` 100%. | **PASS** |
| **8. Kiểm thử tích hợp thực tế (Mục 9 — ViolationEngine & Video thật)** | • `ViolationEngine → ViolationRecordService → Evidence Storage → SQLite → Retrieval API`: `1` crossing, `1` DB row, evidence OpenCV hợp lệ.<br>• Video thật trên DB tạm: `cctv_6s_h264.mp4` unconfirmed (`0` violation / `0` DB rows), `giao_thong_nga_tu.mp4` unconfirmed (`0` violation / `0` DB rows), `cctv_6s_h264.mp4` Admin-confirmed Run 1 (`1` violation, `1` DB row, `plate=UNKNOWN`, `evidence_ok=True`, `vehicle_ok=True`, `plate_ok=True`, reconcile `1/1` healthy) → Re-Run 2 khác `session_id` (`0` dòng mới, tổng vẫn `1` dòng DB — không false positive, không ghi trùng). | **PASS** |

---

## 2. Danh mục 9 deliverables bắt buộc (`reports/task11a_violation_evidence_backend/`)

1. [task11a_report.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/task11a_report.md)
2. [change_log.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/change_log.md)
3. [test_results.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/test_results.txt)
4. [violation_persistence_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/violation_persistence_results.csv)
5. [evidence_integrity_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/evidence_integrity_results.csv)
6. [dedup_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/dedup_results.csv)
7. [retrieval_api_results.csv](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/retrieval_api_results.csv)
8. [sha256_verification.txt](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/sha256_verification.txt)
9. [rollback_instructions.md](file:///d:/ADMIN/Documents/Nhận%20dạng%20biển%20số%20xe%20vi%20phạm%20vượt%20đèn%20đỏ/reports/task11a_violation_evidence_backend/rollback_instructions.md)

**Điều kiện dừng:** Task 11A dừng hoàn toàn tại đây; không làm giao diện, không sửa YOLO, không tự chuyển sang Task 11B.
