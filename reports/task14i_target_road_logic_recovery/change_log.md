# TASK 14I — Change Log

## Backup trước khi chỉnh sửa
- Đã lưu bản sao mục tiêu tại `.codex_backups/task14i_before/` gồm: `app.py`, `source__spatial_intelligence.py`, `templates__index.html`.
- Không sửa `models/**/*.pt`, `data/traffic_evidence.db`, DB schema, hay `source/plate_validator.py`.

## Danh sách file đã sửa / thêm

| File | Loại thay đổi | Tóm tắt kỹ thuật |
|---|---|---|
| `app.py` | Sửa | 1. Thêm `_filter_unconfirmed_signal_detections()` (lọc mọi box YOLO-B có `cy > 0.58 * H` hoặc tâm nằm trong bbox phương tiện YOLO-A khi `signal_roi_confirmed=False`) và gọi trước bước tính `raw_signal_state`, `display_signal_state` và vẽ nhãn đèn.<br>2. Ẩn hoàn toàn khung vàng xe bình thường trên video tracked thường (`use_tracking=True` và `show_debug_overlay=False`) ở cả nhánh untracked lẫn nhánh tracked non-violating; chỉ vẽ khung đỏ `Vượt đèn đỏ` + nhãn vàng `Loại: ...` + inset biển số cho phương tiện đã được xác nhận vi phạm (`already_recorded=True`). |
| `source/spatial_intelligence.py` | Sửa | Đặt `pad_x = 0.0` và `pad_y = 0.0` trong `compute_post_line_violation_region()` để Zone 3 (`Vùng vi phạm`) bị cắt chặt hoàn toàn bên trong `corridor_polygon`, không tràn ra lề đường hoặc làn ngược chiều. |
| `templates/index.html` | Sửa | 1. Trong `openGeometryReviewUI(job)`: thêm `if (!adminView) { panel.hidden = true; return; }` để người dùng public không bao giờ bị mở khung Geometry Review bắt buộc.<br>2. Chuẩn hóa thông báo cho người dùng public khi thiếu dữ liệu hình học: `"Không đủ dữ liệu để xác minh vi phạm trên video này."` (giữ nguyên toàn bộ API và Geometry Review cho Admin / Live Camera). |
| `tests/test_task14i_recovery.py` | Thêm mới | 5 unit tests kiểm chứng: (1) lọc đèn hậu / mặt đường của YOLO-B khi chưa confirm ROI, (2) không can thiệp khi đã confirm Signal ROI, (3) Zone 3 nằm gọn 100% trong corridor, (4) HTML public ẩn Geometry Review và hiện đúng thông báo tiếng Việt, (5) video tracked thường không vẽ box vàng cho xe không vi phạm trong khi debug mode vẫn vẽ. |
| `reports/task14i_target_road_logic_recovery/*` | Báo cáo & bằng chứng | 11 tài liệu nghiệm thu theo yêu cầu (`task14i_report.md`, `known_good_logic_comparison.md`, `model_class_mapping_audit.md`, 6 file CSV, `before_after_visuals/`, `change_log.md`, `final_test_results.txt`). |

## Kết quả hồi quy sau thay đổi
- Chạy qua `scripts/run_regression.py`: **336/336 PASS**, Failed: 0, Errors: 0, Skipped: 0, `ACTUAL_EXIT_CODE: 0` (21.737s).
