# 09 – REAL TESTING & ACCEPTANCE AUDIT

Tài liệu này phân biệt rạch ròi 3 loại kiểm chứng: **(A) Kiểm thử phần mềm tự động (`unittest`)**, **(B) Kiểm thử video E2E trên 5 video chính thức**, và **(C) Đánh giá mô hình độc lập trên tập test huấn luyện** (xem thêm `10_DATASET_TRAINING_AUDIT.md`).

---

## 1. Kiểm thử phần mềm tự động (`tests/` — 41 file `test_*.py`, tổng 378 test cases)

### 1.1. Phân loại các nhóm test thực tế trong `tests/`

| Nhóm kiểm thử | Số file | Số test | File tiêu biểu |
|---|---:|---:|---|
| Model Runtime, CBAM & Class Mapping | 2 | 31 | `test_three_model_runtime.py` (27), `test_app_basic.py` (4) |
| Tracking, ByteTrack & Vehicle Zones | 2 | 32 | `test_vehicle_tracking.py` (23), `test_camera_config.py` (9) |
| Violation Logic, CrossingGate & State Machine | 3 | 28 | `test_violation_logic.py` (9), `test_task14f_crossing_gate.py` (16), `test_task30_event_state_machine.py` (3) |
| AutoGeometry, YOLO-D Stop-line & Spatial Intelligence | 12 | 137 | `test_media_analysis_context.py` (26), `test_task14a_autogeometry_closure.py` (17), `test_task12c_geometry_integration.py` (15), `test_task12b_signal_stopline.py` (14), `test_task13b_spatial_runtime_audit.py` (12), `test_task13a_spatial_intelligence.py` (10), `test_task14e_scope_stopline_ui.py` (10), `test_task12a_lane_corridor.py` (9), `test_task08b_autogeometry_fixes.py` (8), `test_stop_line_geometry.py` (5), `test_task31_monitoring_region.py` (3), `test_critical_image_geometry.py` (2), `test_task32c_recovery.py` (4), `test_task31d_closure.py` (2) |
| Traffic Light Stability, Right-Arrow & OCR / Plate Validator | 4 | 23 | `test_plate_validator.py` (8), `test_task33f_visual_reconciliation.py` (6), `test_task33c_admin_upload_and_ocr.py` (5), `test_task33e_multi_aspect_and_ocr.py` (4), `test_task18a_signal_stability.py` (4) |
| Pipeline Integration & Video Delivery | 3 | 47 | `test_phase4b_pipeline.py` (20), `test_pipeline_components.py` (16), `test_video_delivery.py` (11) |
| Database, Evidence Persistence, Live Camera & Admin RBAC / Business Flow | 6 | 52 | `test_admin_features.py` (15), `test_temporal_evidence.py` (14), `test_task10a_live_camera_backend.py` (10), `test_task11a_violation_evidence_backend.py` (7), `test_evidence_persistence.py` (3), `test_task36_business_flow.py` (3) |
| UI Closure & Blockers (Task 14/18) | 5 | 17 | `test_task14i_recovery.py` (7), `test_task14d_blockers.py` (4), `test_task18_runtime_ui_closure.py` (4), `test_task14b_visual_evidence_ui.py` (3), `test_task14g_upload_geometry_review.py` (3), `test_task14h_blockers.py` (3) |

### 1.2. Kết quả chạy thực tế đã xác minh (lệnh `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"`)

- **Môi trường:** Windows, Python 3.11 (`.venv`), CPU inference (`torch==2.15.0`, `ultralytics==8.4.208`).
- **Trước cleanup Task 36 (2026-12-03 23:32):** **378 PASS, 0 FAIL, 0 ERROR, 0 SKIP** (`38.090s`).
- **Sau cleanup Task 36B (2026-12-03 23:44):** **375 PASS, 0 FAIL, 0 ERROR, 3 SKIP** (`24.779s`).
  - 3 test bị `SKIP` đều có lý do rõ ràng (ảnh chẩn đoán cũ trong `uploads/` đã được dọn ở Task 36): `test_critical_image_geometry.py:L55`, `test_task31_monitoring_region.py:L58`, `test_task32c_recovery.py:L49`.

---

## 2. Kết quả kiểm thử E2E trên 5 video thực tế (cấu hình 4 checkpoint hiện hành)

Nguồn bằng chứng gốc: `reports/hotfix_audit/audit_after_fix.json` (chạy ngày 2026-12-01 sau Hotfix với `YOLO-A=AF0D6110`, `YOLO-B=E1A34901`, `YOLO-C=41652FC8`, `YOLO-D=68575DF0`, `persist_events=False`, CPU):

| Video kiểm thử | Decision State | Stop-line (px) | Signal ROI (px) | Hướng | Thời gian xử lý (CPU) | Vi phạm phát hiện | Frame crossing | OCR thực tế | Trạng thái |
|---|---|---|---|---|---:|---:|---:|---|---|
| `388` (`1795532625388...mp4`) | `AUTO_CONFIRMED` | `[219, 636, 867, 636]` | `[588, 22, 715, 74]` | `up` | `62.2s` | `1` (`car`, `red`) | `14` | `UNKNOWN` (`raw='WS'`, biển quá nhỏ/mờ) | **VERIFIED** |
| `398` (`1795532625398...mp4`) | `AUTO_CONFIRMED` | `[260, 675, 813, 675]` | `[1040, 203, 1098, 354]` | `up` | `43.9s` | `1` (`car`, `red`) | `67` | `UNKNOWN` (`raw='183'`, biển xa/nghiêng) | **VERIFIED** |
| `410` (`1795532625410...mp4`) | `AUTO_CONFIRMED` | `[627, 642, 1049, 642]` | `[689, 2, 815, 57]` | `up` | `49.8s` | `1` (`car`, `red`) | `70` | `UNKNOWN` (`raw='TAPLAI'`, chữ "TẬP LÁI" sau xe) | **VERIFIED** |
| `428` (`1795532625428...mp4`) | `AUTO_CONFIRMED` | `[418, 680, 1119, 680]` | `[566, 0, 624, 104]` | `up` | `40.0s` | `1` (`car`, `red`) | `9` | `UNKNOWN` (`raw='8'`, biển mờ/xa) | **VERIFIED** |
| `12H` (`Clip-12H-019.21-Vuot.mp4`) | `AUTO_CONFIRMED` | `[622, 583, 1063, 583]` | `[1181, 215, 1290, 434]` | `up` | `87.8s` | `1` (`car`, `red`) | `179` | **`12H-019.21`** (`raw='12H-019 21'`, `conf=0.615`, exact match) | **VERIFIED** |

**Lưu ý trung thực cho báo cáo:** Trên 4 video CCTV độ phân giải thấp (`388`, `398`, `410`, `428`), hệ thống phát hiện đúng 4/4 vi phạm nhưng **không đọc được biển số hợp lệ** (trả về `UNKNOWN` theo cơ chế fail-closed để tránh đọc sai). Trên video demo HD `1572×1080` (`Clip-12H-019.21-Vuot.mp4`), hệ thống nhận diện chính xác tuyệt đối biển **`12H-019.21`**.

---

## 3. Nghiệm thu giao diện Web & Live Browser (Task 36)
- Đã kiểm chứng trực tiếp trên Chrome thực tế tại `http://127.0.0.1:5000/` (ngày 2026-11-29):
  - Tra cứu `Ô tô` + `12H-019.21` và `12h01921` trả đúng `Mã bản ghi: 82` (`Chờ xác minh`), ẩn nút Admin & ẩn metadata nội bộ cho khách.
  - Sai loại xe (`Xe máy` + `12H-019.21`) trả trạng thái không tìm thấy.
  - Không còn hiển thị dòng `Corridor / Track`; `0` lỗi console, `0` lỗi network.
  - Đường dẫn `/admin` chuyển hướng yêu cầu đăng nhập Admin đúng RBAC.
