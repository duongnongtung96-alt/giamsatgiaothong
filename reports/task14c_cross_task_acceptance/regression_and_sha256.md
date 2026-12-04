# TASK 14C — FULL REGRESSION & SHA-256 INTEGRITY VERIFICATION

## 1. Kết quả chạy hồi quy toàn phần (ONE Final Full Regression)

- **Lệnh thực thi:** `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
- **Log gốc đầy đủ:** `reports/task14c_cross_task_acceptance/test_results.txt`
- **Tổng số test:** **`295` tests** (tăng +1 so với Task 14B nhờ bổ sung `test_live_camera_processor_evidence_parity` kiểm chứng bản vá đồng bộ bằng chứng cho Live Camera).
- **Kết quả:** **`295 / 295 PASS` (`OK`)**, `0 failures`, `0 errors`, `FULL_REGRESSION_EXIT=0`.
- **Thời gian chạy:** `24.325s`.

### Các nhóm kiểm thử chính đã đi qua thành công
- `tests/test_task14a_autogeometry_closure.py` — 4-zone AutoGeometry, Zone 3 polygon gate, spatial binding, signal ROI padding (`PASS`).
- `tests/test_task14b_visual_evidence_ui.py` — Visual annotation (`Vượt đèn đỏ`, `Loại: ...`, `OCR: ...` / `UNKNOWN`), evidence persistence & reload, HTTP 4-image decode, Guest/Admin RBAC, và **`test_live_camera_processor_evidence_parity`** (`3/3 PASS`).
- `tests/test_admin_features.py`, `tests/test_camera_config.py`, `tests/test_evidence_persistence.py`, `tests/test_violation_logic.py`, `tests/test_video_delivery.py` cùng toàn bộ bộ kiểm thử Task 08–13 (`PASS`).

## 2. Xác minh toàn vẹn SHA-256 (Baseline Task 14C → Final)

- **Log gốc đầy đủ:** `reports/task14c_cross_task_acceptance/sha256_verification.txt`
- **Backup trước sửa:** `.codex_backups/task14c_before/app.py` (`BACKUP_MATCH = True`, khớp 100% SHA-256 trước chỉnh sửa).

### Tóm tắt trạng thái 28 tệp theo dõi

| Nhóm tệp | Số lượng | Trạng thái | Ghi chú |
| :--- | :---: | :--- | :--- |
| Checkpoints YOLO (`models/**/*.pt`: YOLO-A, B, C, D) | 13 | **MATCH (UNCHANGED)** | 100% bất biến xuyên suốt Task 14A/14B/14C |
| Production Database (`data/traffic_evidence.db`) | 1 | **MATCH (UNCHANGED)** | `c47072a2f0a9994d6aa2807944dc9ed4779773c6cae542e3e32f13a2f906bba7` — 0 byte thay đổi |
| Các module lõi bảo vệ (`source/*.py`, `templates/index.html`) | 13 | **MATCH (UNCHANGED)** | Giữ nguyên 100% sau Task 14A/14B (`spatial_intelligence.py`, `media_analysis.py`, `violation_engine.py`, `violation_record_service.py`, `plate_validator.py`, `camera_config_service.py`, `templates/index.html`, ...) |
| Tệp sửa trong phạm vi Task 14C (`app.py`) | 1 | **MODIFIED (EXPECTED)** | `2561ea4157c9...` → `6e43cfc81201...` (`+21/-1` dòng tại `_live_camera_processor` để đồng bộ `original_frame_path` & `corridor_id`/`stop_line_id`/`signal_cluster_id`) |
| Thay đổi ngoài dự kiến (`unexpected_modifications`) | 0 | **CLEAN (0)** | Không có bất kỳ chỉnh sửa ngoài phạm vi nào |

### Bảng đối chiếu SHA-256 trọng yếu

| Tệp | SHA-256 Trước Task 14C | SHA-256 Sau Task 14C | Kết quả |
| :--- | :--- | :--- | :--- |
| `app.py` | `2561ea4157c93102c8f8b548e36a969eef52b8e7c18f7fa22879c3fbf8252972` | `6e43cfc8120148f9169ed4176ed82bc4a3f0e633c6c4f767ca79e53822044409` | MODIFIED (EXPECTED) |
| `data/traffic_evidence.db` | `c47072a2f0a9994d6aa2807944dc9ed4779773c6cae542e3e32f13a2f906bba7` | `c47072a2f0a9994d6aa2807944dc9ed4779773c6cae542e3e32f13a2f906bba7` | MATCH |
| `source/violation_record_service.py` | `ffb3602f7bbd643ce7decc8eb6bae71e9f7dfe850d8d70d2a01b18448de5de2d` | `ffb3602f7bbd643ce7decc8eb6bae71e9f7dfe850d8d70d2a01b18448de5de2d` | MATCH |
| `source/spatial_intelligence.py` | `7c43038c7ce9712c62f390d02884230885bc3611f077b3aac094329ae1052e4b` | `7c43038c7ce9712c62f390d02884230885bc3611f077b3aac094329ae1052e4b` | MATCH |
| `source/media_analysis.py` | `5244fa1fe798d53483be62dbaf3f2bc76456ba1c1c692d99b0f6b92b7438bd9c` | `5244fa1fe798d53483be62dbaf3f2bc76456ba1c1c692d99b0f6b92b7438bd9c` | MATCH |
| `source/violation_engine.py` | `10143ef6b07a2b362077dad2c676423ff386c43b8ff656b90816d8bf5f892421` | `10143ef6b07a2b362077dad2c676423ff386c43b8ff656b90816d8bf5f892421` | MATCH |
| `templates/index.html` | `85aef892398c435af14783c901782e487387a647b54f5d4040b320e0f6d8fe53` | `85aef892398c435af14783c901782e487387a647b54f5d4040b320e0f6d8fe53` | MATCH |
