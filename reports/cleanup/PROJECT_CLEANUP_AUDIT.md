# PROJECT_CLEANUP_AUDIT — TASK 35 (GIAI ĐOẠN A & B)

**Ngày kiểm kê:** 2026-11-29  
**Trạng thái trước dọn dẹp (Baseline):**
- Tổng dung lượng (gồm `.venv`): **`5,667.28 MB`** (`34,843` tệp)
- Tổng dung lượng (trừ `.venv`): **`4,596.24 MB`** (`7,050` tệp)
- Tham chiếu tới `.codex_backups` trong toàn bộ source/test: **DUY NHẤT** `app.py:522` (`BASE_DIR / ".codex_backups" / "admin_recovery"`).
- Cơ sở dữ liệu sản xuất `data/traffic_evidence.db`: Đang tham chiếu 5 bộ video/bằng chứng thật (`id=82..86` trong `uploads/` và `results/web_outputs/evidence/`).

---

## 1. Bảng phân loại toàn bộ các thành phần chính của Project

| Đường dẫn | Dung lượng | Phân loại | Bằng chứng | Hành động |
|---|---:|---|---|---|
| `app.py`, `source/`, `templates/`, `static/`, `scripts/` | 1.79 MB | `KEEP` | Source code vận hành chính thức, giao diện web và pipeline 4 mô hình. | Giữ nguyên |
| `models/yoloA/best.pt`, `yoloB/best.pt`, `yoloC/best.pt`, `yoloD/best.pt` (và `models/`) | 159.01 MB | `KEEP` | 4 checkpoint Hybrid YOLO11n + CBAM đã nghiệm thu Task 34C (`576CABAF`, `E1A34901`, `41652FC8`, `68575DF0`). | Giữ nguyên |
| `datasets/` | 20.97 MB | `KEEP` | Chứa 7 video kiểm thử chính thức (`388, 398, 410, 420, 428, Download.mp4, Clip-12H-019.21-Vuot.mp4`). | Giữ nguyên |
| `data/` (`traffic_evidence.db`) | 0.07 MB | `KEEP` | Cơ sở dữ liệu SQLite sản xuất đang chứa 5 hồ sơ vi phạm thực (`id=82..86`) và cấu hình camera. | Giữ nguyên |
| `tests/`, `requirements.txt`, `.venv/`, `.github/`, `.vscode/` | 1,072.60 MB | `KEEP` | 375 unit/integration tests, môi trường chạy chính và khai báo dependency. | Giữ nguyên |
| `docs/`, `README.md`, `BAT_DAU_TAI_DAY_VI.md`, `training_results/`, `design_reference/` | 16.66 MB | `KEEP` | Tài liệu đồ án, kết quả huấn luyện gốc và tài liệu hướng dẫn. | Giữ nguyên |
| `reports/task33*`, `reports/task34*` (`TASK34C_FINAL_ACCEPTANCE.md`, `FINAL_HYBRID_YOLO11_CBAM_RELEASE.md`) | 135.79 MB | `KEEP` | Toàn bộ bằng chứng nghiệm thu Task 33, 34, 34B, 34C và báo cáo đóng băng cuối. | Giữ nguyên |
| `uploads/` & `results/web_outputs/` | 1,967.09 MB | `KEEP` | Chứa các video upload và ảnh bằng chứng được `data/traffic_evidence.db` (`id=82..86`) tham chiếu trực tiếp. | Giữ nguyên |
| `.venv-cuda/` | 27.20 MB | `REVIEW_REQUIRED` | Môi trường phụ không phải `.venv` chính nhưng không xóa tự động để tránh mất cấu hình CUDA dự phòng. | Giữ nguyên (chờ user duyệt) |
| `traffic_ai_patch_overlay_20261119.zip`, `HUONG_DAN_AP_PATCH.txt`, `PATCH_NOTES_VI.md` | 0.15 MB | `REVIEW_REQUIRED` | Gói patch lịch sử; không dùng ở runtime nhưng giữ để người dùng tự quyết định. | Giữ nguyên (chờ user duyệt) |
| `results/video_repair/` (`1,005.79 MB`), `results/integration_three_models/` (`207.43 MB`), `results/test_traffic_validation.mp4` (`127.16 MB`), `results/two_models/` (`124.09 MB`), `results/acceptance_20261118/` (`74.94 MB`), `results/phase4_ground_truth/` (`72.06 MB`), `results/auto_geometry_debug/` (`67.47 MB`), các thư mục `reports/task05..task32c` | ~2,140 MB | `REVIEW_REQUIRED` | Kết quả thử nghiệm & báo cáo lịch sử dung lượng lớn; theo nguyên tắc bảo tồn không xóa chỉ vì dung lượng lớn nếu chưa được người dùng duyệt riêng. | Giữ nguyên (chờ user duyệt) |
| `__pycache__/`, `source/__pycache__/`, `tests/__pycache__/`, `tests/integration_three_models/__pycache__/`, `reports/task33e_closure/__pycache__/`, `reports/task34_reliability/__pycache__/`, `reports/task34b_horizontal/__pycache__/`, `results/auto_geometry_debug/__pycache__/`, `results/phase3_yolod_validation/__pycache__/` | 2.32 MB | `SAFE_TO_DELETE` | Bytecode Python sinh tự động (`*.pyc`), không chứa dữ liệu nguồn hay báo cáo; Python tự tái tạo khi cần. | Xóa an toàn |
| 17 file log debug cũ (`results/video_repair/*/server.log`, `results/video_repair/audit/unittest.log`, `results/real_media_smoke_test_20261117_1/run.log`) | 0.12 MB | `SAFE_TO_DELETE` | Log chạy server/smoke test tạm từ ngày 15–17/11/2026, không có tham chiếu trong báo cáo cuối hoặc ứng dụng. | Xóa an toàn |

---

## 2. Rà soát chi tiết từng thư mục trong `.codex_backups/` (Liệt kê riêng từng mục)

### 2.1. Các mục `KEEP` & `REVIEW_REQUIRED` trong `.codex_backups/` (KHÔNG XÓA)

| Đường dẫn | Dung lượng | Phân loại | Bằng chứng | Hành động |
|---|---:|---|---|---|
| `.codex_backups/admin_recovery` | 0.09 MB | `KEEP` | **Được `app.py:522` (`admin_reset_command`) tham chiếu trực tiếp** làm thư mục sao lưu DB khi xoay mật khẩu Admin. | Giữ nguyên |
| `.codex_backups/20261114_yolo_c_protection` | 5.23 MB | `REVIEW_REQUIRED` | Chứa tệp trọng số độc nhất `models/yolo-B/best.pt` từ đợt bảo vệ mô hình; giữ lại chờ người dùng quyết định. | Giữ nguyên |
| `.codex_backups/20261116_yoloB_v1_retired` | 10.46 MB | `REVIEW_REQUIRED` | Chứa checkpoint v1 độc nhất (`best_v1.pt`, `last_v1.pt`); không tự ý xóa checkpoint lịch sử. | Giữ nguyên |
| `.codex_backups/20261115_phase2_before_tests` | 0.09 MB | `REVIEW_REQUIRED` | Chứa 2 bản snapshot SQLite DB độc nhất (`traffic_evidence.db`, `traffic_evidence_after_unsafe_suite.db`). | Giữ nguyên |

### 2.2. Các backup Task 12–15 trong `.codex_backups/` (`SAFE_TO_DELETE` — Liệt kê từng mục)

| Đường dẫn | Dung lượng | Phân loại | Bằng chứng | Hành động |
|---|---:|---|---|---|
| `.codex_backups/task12a_before` | 0.13 MB | `SAFE_TO_DELETE` | Bản sao trung gian cũ của `source/media_analysis.py` (23/11), đã lạc hậu 22+ task, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task12b_before` | 0.15 MB | `SAFE_TO_DELETE` | Bản sao trung gian cũ của `media_analysis.py`, `stop_line_geometry.py` (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task12c_before` | 0.43 MB | `SAFE_TO_DELETE` | Bản sao trung gian cũ của `app.py`, `media_analysis.py`, `stop_line_geometry.py`, `vehicle_zones.py` (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task13a_before` | 0.44 MB | `SAFE_TO_DELETE` | Bản sao trung gian cũ của 5 file code trước Task 13A (23/11), `0` file độc nhất, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task13b_before` | 0.46 MB | `SAFE_TO_DELETE` | Bản sao trung gian cũ của 4 file code trước Task 13B (23/11), `0` file độc nhất, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task14a_before` | 0.50 MB | `SAFE_TO_DELETE` | Bản sao trung gian cũ của 6 file code trước Task 14A (24/11), `0` file độc nhất, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task14b_before` | 0.61 MB | `SAFE_TO_DELETE` | Bản sao trung gian cũ của 6 file code trước Task 14B (24/11), `0` file độc nhất, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task14c_before` | 0.24 MB | `SAFE_TO_DELETE` | Bản sao trung gian cũ của `app.py` và bản copy `test_task14b_visual_evidence_ui.py` (đang có bản mới hơn trong `tests/`), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task14d_before` | 0.67 MB | `SAFE_TO_DELETE` | Bản sao phẳng 8 file code trước Task 14D (24/11), toàn bộ đã có bản chính thức mới hơn, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task14e_before` | 0.70 MB | `SAFE_TO_DELETE` | Bản sao phẳng 8 file code trước Task 14E (25/11), toàn bộ đã có bản chính thức mới hơn, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task14f_before` | 0.64 MB | `SAFE_TO_DELETE` | Bản sao 7 file code trước Task 14F (26/11, tên `source__*`), không còn giá trị khôi phục, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task14h_before` | 0.55 MB | `SAFE_TO_DELETE` | Bản sao 3 file code trước Task 14H (26/11), không còn giá trị khôi phục, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task14i_before` | 0.44 MB | `SAFE_TO_DELETE` | Bản sao 3 file code trước Task 14I (26/11), không còn giá trị khôi phục, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task15_checkpoint.patch` | 0.00 MB | `SAFE_TO_DELETE` | Tệp patch rỗng (`0 bytes`), không chứa nội dung. | Xóa an toàn |

### 2.3. Các backup code trung gian trước Task 12 & patch rỗng (`SAFE_TO_DELETE`)

| Đường dẫn | Dung lượng | Phân loại | Bằng chứng | Hành động |
|---|---:|---|---|---|
| `.codex_backups/20261113_pre_full_scope` | 0.07 MB | `SAFE_TO_DELETE` | Bản sao code sơ khai (13/11, 4 file), lạc hậu hoàn toàn, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261113_before_policy_fix` | 0.08 MB | `SAFE_TO_DELETE` | Bản sao code cũ (13/11, 6 file), lạc hậu hoàn toàn, `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261113_before_ai_results_fix` | 0.17 MB | `SAFE_TO_DELETE` | Bản sao code/docs cũ (13/11, 14 file, có `__pycache__`), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261114_master_prompt_baseline` | 0.20 MB | `SAFE_TO_DELETE` | Bản sao code/docs cũ (14/11, 16 file, có `__pycache__`), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261115_video_repair` | 0.15 MB | `SAFE_TO_DELETE` | Bản sao 7 file code trước sửa video (15/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261122_phase1a_before` | 0.22 MB | `SAFE_TO_DELETE` | Bản sao 3 file code trước Phase 1A (22/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261122_phase1a_rev_before` | 0.24 MB | `SAFE_TO_DELETE` | Bản sao 4 file code trước Phase 1A rev (22/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261122_phase1b_before` | 0.19 MB | `SAFE_TO_DELETE` | Bản sao 5 file code trước Phase 1B (22/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261122_phase2_before` | 0.27 MB | `SAFE_TO_DELETE` | Bản sao 7 file code trước Phase 2 (22/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261122_phase3_before` | 0.32 MB | `SAFE_TO_DELETE` | Bản sao 6 file code trước Phase 3 (22/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261122_phase4b_before` | 0.44 MB | `SAFE_TO_DELETE` | Bản sao 9 file code trước Phase 4B (22/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261123_task02_p02_before` | 0.32 MB | `SAFE_TO_DELETE` | Bản sao 7 file code trước Task 02 (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261123_task03_p01_before` | 0.27 MB | `SAFE_TO_DELETE` | Bản sao 5 file code trước Task 03 (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261123_task04_integration_before` | 0.28 MB | `SAFE_TO_DELETE` | Bản sao 4 file code trước Task 04 (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261123_task06_before` | 0.24 MB | `SAFE_TO_DELETE` | Bản sao 2 file code trước Task 06 (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261123_task06c_before` | 0.26 MB | `SAFE_TO_DELETE` | Bản sao 2 file code trước Task 06C (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/20261123_task07c_before` | 0.27 MB | `SAFE_TO_DELETE` | Bản sao 3 file code trước Task 07C (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task08b_before` | 0.42 MB | `SAFE_TO_DELETE` | Bản sao 6 file code trước Task 08B (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task10a_before` | 0.23 MB | `SAFE_TO_DELETE` | Bản sao 3 file code trước Task 10A (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task11a_before` | 0.26 MB | `SAFE_TO_DELETE` | Bản sao 3 file code trước Task 11A (23/11), `0` tham chiếu. | Xóa an toàn |
| `.codex_backups/task17_freeze_checkpoint.patch`, `task18_before.patch`, `task18_research_before.patch`, `task18A_before.patch` | 0.00 MB | `SAFE_TO_DELETE` | 4 tệp patch rỗng (`0 bytes`), không chứa nội dung. | Xóa an toàn |
