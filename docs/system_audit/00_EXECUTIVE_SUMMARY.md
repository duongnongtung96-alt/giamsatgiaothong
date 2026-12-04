# 00 – EXECUTIVE SUMMARY (FORENSIC AUDIT)

**Dự án:** Hệ thống AI giám sát giao thông phát hiện phương tiện vượt đèn đỏ sử dụng Hybrid YOLO11 + CBAM  
**Ngày kiểm toán:** 2026-12-03  
**Chế độ kiểm toán:** READ-ONLY FORENSIC AUDIT (không sửa code, không sửa checkpoint, không sửa CSDL)  
**Nguyên tắc:** `ACCURACY > COMPLETENESS > PRESENTATION` — mọi kết luận trích xuất trực tiếp từ source code, checkpoint thực tế, SQLite schema, test suite và log huấn luyện.

---

## 1. Bảng tổng hợp trạng thái chức năng thực tế

| Nhóm chức năng | Trạng thái | Bằng chứng chính |
|---|---|---|
| 4 mô hình Hybrid YOLO11n + CBAM (Layer 17) | **VERIFIED** | `source/model_config.py:L83-L289`, `app.py:L800-L863`, `load_models()` PASS 4/4 |
| Phát hiện phương tiện (YOLO-A 50K) | **VERIFIED** | `models/yoloA/best.pt` (`AF0D61101F345B00`), `nc=4`, `6.50 GFLOPs` |
| Phát hiện & làm mượt đèn giao thông (YOLO-B V2 + SignalStateSmoother + Right-Arrow) | **VERIFIED** | `models/yoloB/best.pt` (`E1A3490112B73544`), `source/signal_aspects.py`, `source/violation_engine.py:L500-L573` |
| Phân đoạn vạch dừng (YOLO-D) + Fallback OpenCV | **VERIFIED** | `models/yoloD/best.pt` (`68575DF006A5D0A6`), `source/stop_line_geometry.py`, `source/stop_line_background.py` |
| Theo dõi phương tiện (ByteTrack + VehicleTrackLedger) | **VERIFIED** | `source/vehicle_zones.py:L458`, `source/track_ledger.py:L52` |
| Xác nhận vi phạm vượt đèn đỏ (ViolationEngine + CrossingGate) | **VERIFIED** | `source/violation_engine.py:L178-L497`, `source/crossing_gate.py:L111-L355`, `app.py:L3870-L4120` |
| Phát hiện biển số (YOLO-C) & Tesseract OCR (chỉ kích hoạt khi vi phạm được xác nhận) | **VERIFIED** | `models/yoloC/best.pt` (`41652FC8A0C83E67`), `app.py:L1700`, `L2292`, `L3979-L4000`, `source/plate_validator.py` |
| AutoGeometry cho video upload & hiệu chỉnh thủ công cho Live Camera | **VERIFIED** | `source/media_analysis.py:L2352`, `source/camera_config_service.py:L474` |
| Lưu trữ SQLite & bộ 4 ảnh bằng chứng nguyên tử | **VERIFIED** | `data/traffic_evidence.db` (3 bảng chính), `source/violation_record_service.py:L203` |
| Tách biệt Upload phân tích AI (không ghi DB) với Live Camera (ghi DB chính thức) | **VERIFIED** | `app.py:L6313` (`persist_events=False`), `app.py:L4462` (`record_violation`), `tests/test_task36_business_flow.py` |
| Giao diện Web (Tra cứu, Nhận diện AI, Camera, Hồ sơ Admin, Xuất PDF) | **VERIFIED** | `templates/index.html`, `app.py:L6357-L7247` (30 routes + 4 CLI commands) |
| Giám sát Live Camera RTSP thực tế ngoài hiện trường | **CONFIGURATION_DEPENDENT** | `source/live_camera.py:L16`, `app.py:L6909-L6975` (đã test bằng unit/mock & webcam cục bộ; chưa kiểm thử RTSP giao thông thực địa 24/7) |
| Triển khai GPU CUDA & Cloudflare trực tiếp | **CONFIGURATION_DEPENDENT / NOT_IMPLEMENTED** | Môi trường hiện tại chạy `device=cpu`; chưa có `Dockerfile`, `gunicorn.conf.py`, `wrangler.toml` |
| Nộp phạt trực tuyến & phản hồi trực tuyến | **NOT_IMPLEMENTED** | Nút `#payButton` luôn `disabled` (`templates/index.html:L332`), `#feedbackButton` chỉ mở hộp thoại thông báo (`L261`) |

---

## 2. Những phát hiện kiểm toán trọng yếu cho báo cáo tốt nghiệp

1. **Hệ thống không "cứ vượt vạch là phạt":** Một sự kiện chỉ được xác nhận `VIOLATION_CONFIRMED` khi thỏa đồng thời: (a) `spatial_allows_violation` (nằm trong làn hợp lệ đã liên kết đèn & vạch dừng), (b) `ViolationEngine.evaluate()` xác nhận đáy-giữa bbox cắt qua đoạn vạch dừng hữu hạn theo chiều cho phép với `crossing_signal == "red"` đóng băng tại thời điểm cắt vạch (có kiểm tra nhất quán qua khoảng trống frame & vùng `post_line_violation_region`), (c) `CrossingGate` xác nhận track đi từ `pre -> post` với tối thiểu `min_pre_observations=2` frame trước vạch và đèn `red`, và (d) `decide_event_vehicle()` không loại bỏ phương tiện phi cơ giới.
2. **YOLO-C và OCR không chạy trên mọi frame video:** Trong luồng video/camera (`app.py:L3979-L4000`), `resolve_violation_plate_from_crops()` (gọi YOLO-C + Tesseract OCR) **chỉ được kích hoạt khi `should_violate == True`** để tối ưu tốc độ và tránh đọc nhầm biển số xe không vi phạm.
3. **AutoGeometry chỉ áp dụng cho video/ảnh upload; Live Camera bắt buộc Admin hiệu chỉnh tay:** `estimate_upload_context()` (`source/media_analysis.py:L2352`) dành riêng cho upload; Live Camera (`source/camera_config_service.py`) tải cấu hình theo `camera_id` từ bảng `camera_zones`.
4. **CSDL SQLite gồm đúng 3 bảng nghiệp vụ** (`violations`, `camera_zones`, `admin_accounts`) + `sqlite_sequence` nội bộ, **không khai báo Foreign Key vật lý** — liên kết giữa `violations.camera_id` và `camera_zones.camera_id` là **quan hệ logic** ở tầng code.
5. **Trạng thái kiểm thử tự động thực tế:** Bộ kiểm thử gồm **378 test cases** trong 41 file `test_*.py`; lần chạy gần nhất đạt **375 PASS, 3 SKIP, 0 FAIL, 0 ERROR** (`24.779s`, 3 test bỏ qua do ảnh chẩn đoán tùy chọn trong `uploads/` đã được dọn ở Task 36).

---

## 3. Danh mục 15 tài liệu kiểm toán trong `docs/system_audit/`

1. `00_EXECUTIVE_SUMMARY.md` — Tóm tắt điều hành & bảng phân loại trạng thái
2. `01_PROJECT_STRUCTURE.md` — Cấu trúc thư mục & chi tiết 17 module cốt lõi
3. `02_SYSTEM_ARCHITECTURE.md` — Kiến trúc tổng thể & luồng thực thi thực tế
4. `03_AI_MODELS_AUDIT.md` — Kiểm toán 4 mô hình YOLO-A/B/C/D, CBAM & OCR
5. `04_VEHICLE_TRACKING_AUDIT.md` — Kiểm toán ByteTrack, VehicleTrackLedger & vòng đời Track ID
6. `05_VIOLATION_LOGIC_AUDIT.md` — Truy vết CrossingGate, ViolationEngine, vòng đời sự kiện & vẽ bbox
7. `06_GEOMETRY_AUDIT.md` — Kiểm toán ROI, AutoGeometry (Upload) vs Camera Zone (Live)
8. `07_BACKEND_FRONTEND_API_AUDIT.md` — Toàn bộ 30 Flask routes, 4 CLI commands & giao diện Web
9. `08_DATABASE_AUDIT.md` — Schema thực tế 3 bảng SQLite, ERD & Data Dictionary
10. `09_TESTING_ACCEPTANCE_AUDIT.md` — Đối chiếu bộ test thực tế & kết quả nghiệm thu 5 video
11. `10_DATASET_TRAINING_AUDIT.md` — Thông số huấn luyện & metrics từ log gốc (kèm `NOT_AVAILABLE`)
12. `11_SYSTEM_LIMITATIONS.md` — Giới hạn hiệu năng, môi trường, dữ liệu & năng lực thực tế
13. `12_REPORT_DIAGRAM_SPECIFICATION.md` — Đặc tả đầy đủ Use Case & các sơ đồ UML/DFD/ERD cho báo cáo
14. `13_EVIDENCE_TRACEABILITY.md` — Ma trận truy vết bằng chứng (`AUDIT-ID` → File → Line → Confidence)
15. `14_UNVERIFIED_ITEMS.md` — Danh sách hạng mục thiếu bằng chứng hoặc chưa kiểm chứng độc lập
