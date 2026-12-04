> **BÁO CÁO LỊCH SỬ (15/11/2026):** Các đường dẫn model, lỗi legacy và kết quả trong tài liệu phản ánh snapshot ngày chạy, không mô tả mặc định runtime hiện tại. Xem [PROJECT_CONTRACT](PROJECT_CONTRACT.md) và [CURRENT_PROJECT_AUDIT](CURRENT_PROJECT_AUDIT_20261119.md).

# Giai đoạn 2 — báo cáo khắc phục blocker trước tích hợp Flask

Ngày chạy: 2026-11-15 (Asia/Bangkok)  
Runtime: `.venv\Scripts\python.exe`, Python 3.11.9, CPU-only Torch 2.15.0+cpu, Ultralytics 8.4.208.

Phạm vi được giữ nguyên: không sửa `app.py`, templates, giao diện, checkpoint, runtime Flask hoặc schema production. Thay đổi chỉ nằm ở test support, cấu hình test-only và harness độc lập.

## 1. SQLite và điều tra regression

Production DB được mở bằng SQLite URI `mode=ro`, không dùng kết nối ghi. Trạng thái hiện tại sau khi khôi phục về backup đã xác minh:

| Hạng mục | Kết quả |
|---|---|
| File | `data/traffic_evidence.db` |
| SHA256 hiện tại | `e6d76baf07321eedef3e42a38ab76a2ef5dac4117a2d8af688ba7a7269dfc33a` |
| Kích thước | 45,056 bytes |
| `PRAGMA integrity_check` | `ok` |
| Bảng | `admin_accounts`, `camera_zones`, `violations` |
| Số bản ghi | `admin_accounts=1`, `camera_zones=130`, `violations=3` |

Các trường quan trọng gồm tài khoản Admin đã hash mật khẩu; vùng camera có `stop_line_*`, `stop_line_configured`, `signal_roi_json`, `lane_roi_json`, kích thước tham chiếu; violations có trạng thái, light state, confidence, session/frame/track và đường dẫn chứng cứ.

Backup nguyên trạng được tạo và hash byte-for-byte trùng production trước chẩn đoán:

- `.codex_backups/20261115_phase2_before_tests/traffic_evidence.db`: `e6d76b...dfc33a`
- `.codex_backups/20261115_phase2_before_tests/traffic_evidence_after_unsafe_suite.db`: bản lưu để audit sau lần chạy baseline không an toàn, `2e38df...7d64`

Baseline cũ tái hiện được: chạy suite khi chưa cô lập DB làm hash đổi `e6d76b...` → `2e38df...`; `camera_zones` tăng 130 → 132, còn `violations=3` và `admin_accounts=1` không đổi. Nguyên nhân chính xác là `get_camera_zone()` gọi `initialize_evidence_db()`, trong khi `INSERT OR IGNORE` seed `CAM-01` không có unique constraint trên `camera_id`; mỗi lần khởi tạo có thể thêm một dòng zone trùng.

Backup đã xác minh được dùng để hoàn tác đúng hai dòng do lần chạy chẩn đoán tạo ra. Không có backup xác minh nào của hash lịch sử `f90eee...`, nên không tuyên bố đã khôi phục trạng thái lịch sử đó.

Các test gọi DB ghi nay chạy trên temporary DB độc lập qua `tests/_test_support.py`; production DB không bị ghi trong lần suite cuối.

## 2. Regression suite

Test thất bại là `test_models_are_present` trong `tests/test_app_basic.py`. Test phụ thuộc gián tiếp vào `app_module.MODEL_B_PATH`, vốn vẫn trỏ legacy `models/yolo-B/best.pt` và file đó không tồn tại.

Đã xác minh checkpoint mới:

- `models/yoloB/best.pt` — YOLO-B, SHA256 `90b8f439...a93f52b1`
- `models/yoloC/best.pt` — YOLO-C, SHA256 `41652fc8...5e9077d`

Đã chuẩn hóa mapping test-only tại `tests/model_paths.py`. Test vẫn kiểm tra app giữ nguyên hai legacy path để rollback; nó không redirect runtime sang ba model mới.

Lệnh yêu cầu:

```text
.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py" -v
```

Kết quả cuối: **35/35 PASS**, exit code 0. Hash trước/sau suite cuối đều là `e6d76b...dfc33a`; production DB **UNCHANGED**.

## 3. YOLO-B trên frame thật

Frame video thật cho thấy đèn tín hiệu rõ ràng ở cụm treo phía trên; video là 3840×2160, 59.94 FPS. Đã xuất frame 0/15/30/45/59 và contact sheet tại `results/integration_three_models/yolo_b_diagnostics/`.

Crop thủ công đã xác minh trên frame 0: `[1800, 600, 2400, 1000]`, kích thước 600×400, nhìn rõ cụm đỏ/vàng/xanh. Ảnh có khung crop và crop đầu vào được lưu cùng thư mục diagnostics.

Inference YOLO-B với `conf=0.001` để không bỏ sót ứng viên, nhưng chỉ confidence ≥0.25 mới được coi là đáng tin:

| Input | imgsz | Kết quả |
|---|---:|---|
| Toàn frame | 640 | 1 box `xanh`, conf `0.001096`, `[3079.54,904.82,3129.24,1399.44]`; sai vùng và không đáng tin |
| Toàn frame | 960 | Không có box |
| Toàn frame | 1280 | Không có box |
| Crop đèn thủ công | 640 | Không có box |
| Crop đèn thủ công | 960 | Không có box |
| Crop đèn thủ công | 1280 | Không có box |

Ảnh annotate và dữ liệu đầy đủ nằm ở `results/integration_three_models/yolo_b_imgsize_and_crop_results.json` và các file `yolo_b_*_annotated.jpg`. Kết luận: YOLO-B **không có detection tin cậy trên frame thật**. Crop vẫn không phát hiện nên không đủ căn cứ quy lỗi cho kích thước ảnh; chất lượng ngoài dataset là **CHƯA XÁC ĐỊNH/CHƯA ĐẠT**, cần validation set có nhãn từ đúng camera, ROI/crop đại diện và ground truth theo từng trạng thái đèn. Không sửa checkpoint, không train lại, không hạ threshold để làm bằng chứng.

## 4. Harness ba model và logic

Harness vẫn độc lập tại `tests/integration_three_models/run_three_models.py`. Có thể truyền JSON thử nghiệm bằng `--config`; config mẫu tại `tests/integration_three_models/configs/sample_traffic_roi.json` chỉ cung cấp ROI test-only và giữ stopline disabled vì chưa có ground truth vượt đỏ xác minh. Harness chỉ đọc production DB bằng `mode=ro` và không ghi hồ sơ vi phạm.

Lần chạy cuối với 60 frame:

- Ba checkpoint load, kiến trúc YOLO11n + CBAM, class mapping và tensor finite: **PASS**.
- A+B chạy trên cùng frame: **PASS**.
- ByteTrack continuity: **PASS**.
- Signal smoothing, track ID, directional crossing, deduplication, fail-safe green/yellow/unknown, stopline disabled và C-gate synthetic: **PASS**.
- `signal_class_counts`: YOLO-A có 467 motorbike/65 car; YOLO-B có 0 detection.
- Violation events thực tế: 0; YOLO-C gate calls: 0.
- YOLO-C độc lập trên crop biển số thật: detection `license_plate` conf `0.9079`; OCR smoke trả format hợp lệ nhưng confidence chỉ `0.17`, chưa phải benchmark.

Do không có video vượt đỏ được xác minh và không có ground truth đi kèm, video end-to-end được ghi **NOT RUN**. Unit/component logic là bằng chứng duy nhất cho gate quyết định; không tạo violation profile giả trong production.

## 5. Hiệu năng CPU

Trên 60 frame của `datasets/test_videos/test_traffic.mp4`, lần chạy cuối đo được:

| Model | Tổng CPU time | Trung bình/frame |
|---|---:|---:|
| YOLO-A | 6.8003 s | 113.34 ms |
| YOLO-B | 7.0402 s | 117.34 ms |
| YOLO-C | 0 s | 0 ms — không được gate gọi |

Throughput model-stage là **4.335 frame/s**, trong khi video nguồn là 59.94 FPS. Đây không phải FPS phát video và cho thấy CPU hiện chưa đáp ứng realtime.

## 6. PASS / FAIL / NOT RUN

| Hạng mục | Trạng thái |
|---|---|
| SQLite integrity + inventory read-only | PASS |
| Backup byte-for-byte và DB không đổi sau suite/harness cuối | PASS |
| Regression unittest | PASS — 35/35 |
| Ba model load/architecture/class/tensor | PASS |
| YOLO-A + ByteTrack smoke | PASS |
| Signal smoothing / crossing / fail-safe / synthetic C gate | PASS |
| YOLO-C độc lập + OCR smoke | PASS có giới hạn, chưa là accuracy benchmark |
| YOLO-B detection tin cậy trên frame/crop thật | FAIL / chưa đạt |
| Video end-to-end red-light có ground truth | NOT RUN |
| YOLO-C/OCR qua violation event thật | NOT RUN |
| Full-video accuracy benchmark | NOT RUN |
| `pytest` | NOT RUN; môi trường không có pytest |

## 7. Blocker trước tích hợp Flask

Chưa đủ điều kiện tích hợp production. Blocker còn lại:

1. YOLO-B cần được xác nhận trên dữ liệu thật của camera: nhãn đỏ/vàng/xanh/unknown, crop/ROI đại diện, nhiều điều kiện sáng và split validation độc lập.
2. Cần video vượt đỏ có ground truth, stopline và signal ROI được xác minh test-only để chạy được C-gate → plate crop → OCR trên event thật.
3. CPU throughput 4.335 FPS thấp hơn rất xa 59.94 FPS; cần quyết định mục tiêu realtime, sampling hoặc GPU trước khi triển khai.
4. Lỗi seed lặp `camera_zones` trong `initialize_evidence_db()` vẫn tồn tại ở production và chưa sửa theo phạm vi Giai đoạn 2; cần một thay đổi production riêng có migration/kiểm thử và phê duyệt.
5. Runtime Flask vẫn là legacy hai model theo chủ ý; adapter ba model chưa được tích hợp và chưa được nghiệm thu.

Kết luận: Giai đoạn 2 đã khóa được regression test và bảo vệ DB trong kiểm thử, nhưng chỉ đủ để tiếp tục thu thập dữ liệu/validation. Không tuyên bố hoàn thiện pipeline hoặc nghiệm thu production.
