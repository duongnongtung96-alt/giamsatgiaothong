> **BÁO CÁO TÍCH HỢP LỊCH SỬ (15–16/11/2026):** Đây là bằng chứng tại thời điểm chạy và có thể nhắc đến lỗi/path đã được xử lý về sau. Không dùng các đường dẫn legacy hoặc số test lịch sử thay cho cấu hình runtime hiện tại.

# Báo cáo kiểm tra Giai đoạn 1 — ba YOLO11 + CBAM

Ngày chạy: 2026-11-15 15:59 (Asia/Bangkok)  
Runtime: `.venv\Scripts\python.exe`, Python 3.11.9, CPU-only Torch 2.15.0+cpu, Ultralytics 8.4.208.

## 1. Phạm vi và nguyên tắc an toàn

- Không sửa `app.py`, `templates/`, `source/`, OCR production, Violation Engine production hoặc SQLite schema bằng harness.
- Không đổi `LEGACY_MODEL_MODE`, không chuyển runtime Flask sang `three_models`.
- Không xóa, di chuyển hoặc ghi đè checkpoint.
- Harness mới: [`tests/integration_three_models/run_three_models.py`](../tests/integration_three_models/run_three_models.py).
- Kết quả máy: [`results/integration_three_models/integration_results.json`](../results/integration_three_models/integration_results.json).
- Ảnh preview và ảnh annotate chỉ nằm trong `results/integration_three_models/`, không phải hồ sơ vi phạm chính thức.

## 2. Kiểm kê checkpoint và SHA256

Ba checkpoint vai trò mới thực tế nằm ở `models/yoloA/`, `models/yoloB/`, `models/yoloC/`. YOLO-C không nằm tại `models/yolo-B/best.pt`; thư mục legacy `models/yolo-B/` không tồn tại. Các file `models/yolo-A/` và `models/yolo-A/last.pt` là legacy, không được dùng cho pipeline ba model.

| Vai trò | Checkpoint thực tế | Bytes | SHA256 | Trạng thái |
|---|---|---:|---|---|
| YOLO-A | `models/yoloA/best.pt` | 5,482,315 | `576cabaf4dcc3db58b2a675999bce6552c31d5b14fe2ecc407186b03639e9cc7` | PASS |
| YOLO-B | `models/yoloB/best.pt` | 5,483,659 | `90b8f439fa2d08bd485cd4713a58161876a9a1385de337f51308cca2a93f52b1` | PASS |
| YOLO-C | `models/yoloC/best.pt` | 5,481,035 | `41652fc8a0c83e675df6f29f60e3f63746fb841c0bba65f72bfcfd6045e9077d` | PASS |

Legacy inventory cũng được hash trong JSON: `models/yolo-A/best.pt`, `models/yolo-A/last.pt`, `models/yoloA/last.pt`, `models/yoloB/last.pt`, `models/yoloC/last.pt`. Hash checkpoint không đổi trong lúc harness chạy.

## 3. Kiểm tra kiến trúc và class mapping

| Model | Kiến trúc | CBAM | Attention con | Detect head | Class mapping | Kết quả |
|---|---|---|---|---|---|---|
| YOLO-A | YOLO11n + CBAM | layer 17 | Channel + Spatial | `[17, 20, 23]` | `0=bus, 1=car, 2=motorbike, 3=truck` | PASS |
| YOLO-B | YOLO11n + CBAM | layer 17 | Channel + Spatial | `[17, 20, 23]` | `0=do, 1=unknown, 2=vang, 3=xanh` | PASS |
| YOLO-C | YOLO11n + CBAM | layer 17 | Channel + Spatial | `[17, 20, 23]` | `0=license_plate` | PASS |

Cả ba checkpoint load được trong cùng một process. Không có lỗi class mapping, CBAM, `nc` hoặc tensor NaN/Inf.

## 4. Inference độc lập trên dữ liệu thật

Mẫu được dùng:

- A/B: `uploads/3a3853806a2744fc8859b42bfb0e50b2_sample.jpg`, ảnh giao thông thật có nhiều xe và cụm đèn.
- C: `uploads/20182c6906574207ba600d442e3b2a33_1793755681747_213613169602811173_g3002204174352851322_2c57caaeb0d373e9d41277448b4be08c.jpg`, ảnh biển số thật rõ.

| Model | CPU time / single call | CPU FPS tương ứng | Output quan sát được | Tensor |
|---|---:|---:|---|---|
| YOLO-A | 2.1352 s | 0.468 | nhiều `motorbike`, `car`; ví dụ `motorbike 0.8808` | finite |
| YOLO-B | 0.1999 s | 5.004 | không có bbox ở `conf=0.22` trên mẫu traffic | finite |
| YOLO-C | 0.2307 s | 4.334 | `license_plate 0.9079`, bbox `[289.2,503.1,582.6,731.7]` | finite |

YOLO-B được xác nhận load và forward hợp lệ, nhưng chưa được xác nhận khả năng nhận diện đèn trên dữ liệu thật hiện có: 60 frame video cũng không có detection ở ngưỡng chạy `0.25`; một phép thăm dò riêng ở ngưỡng `0.001` chỉ có một output rất yếu tại một frame. Đây là **chưa đạt bằng chứng chất lượng**, không được coi là nhận diện đèn chính xác.

YOLO-C trên crop/ảnh biển số thật trả OCR qua helper hiện có:

```text
raw_ocr:          20-B1 26735
normalized_ocr:   20B1-267.35
validation_status: format_valid
agreement_count:  2
ocr_confidence:   0.17
```

Kết quả này chứng minh đường đi C → crop → OCR có thể chạy trên mẫu thật; confidence OCR thấp nên chưa phải benchmark độ chính xác.

## 5. Sơ đồ pipeline thử nghiệm

```text
video thật / frame
        |
        +--> YOLO-A (vehicle) --+--> ByteTrack ID --> stopline crossing
        |                       |                         |
        +--> YOLO-B (light) ----+--> ROI + smoother -----+--> ViolationEngine
                                                            |
                                          chỉ khi RED + ROI + crossing + stable ID
                                                            |
                                      buffer frame + vehicle crop --> YOLO-C
                                                            |
                                                      plate crop --> OCR
                                                            |
                                         test result only; không ghi SQLite production
```

Harness tái sử dụng `Detection`, `SignalStateSmoother`, `StopLineConfig`, `ViolationEngine` và `crossed_stop_line` từ `source/`. SQLite chỉ được đọc `mode=ro` để xem cấu hình `CAM-01`.

## 6. Pipeline video ba model

Input `datasets/test_videos/test_traffic.mp4`: 3840×2160, 59.94 FPS. Chạy bounded smoke trên 60 frame đầu bằng CPU.

| Hạng mục | Kết quả |
|---|---|
| A và B inference trên cùng frame | PASS, 60/60 frame |
| Tensor hữu hạn | PASS |
| ByteTrack | PASS trong smoke; nhiều ID giữ liên tục, ID dài nhất giữ 60/60 frame |
| YOLO-A detections | 467 `motorbike`, 65 `car` trong 60 frame |
| YOLO-B detections | 0 ở threshold chạy; signal downstream là UNKNOWN |
| Stopline | CHƯA ĐẠT: DB có hàng CAM-01 nhưng `stop_line_configured=0`, chỉ là tọa độ mặc định |
| Signal ROI | CHƯA ĐẠT: `signal_roi_json=NULL` |
| Violation event | 0, đúng fail-safe; không kết luận từ thiếu tín hiệu/vạch |
| YOLO-C trong gate vi phạm | 0 lần, đúng vì chưa có event hợp lệ |
| OCR trong gate vi phạm | CHƯA THỰC HIỆN; OCR độc lập ở mục 4 đã chạy |
| Database production do harness | Không ghi; SHA trước/sau harness giống nhau: `f90eee28c7a179b8ebcb2f30aa87b92c08b1c1194247d822f5d007d70d81b373` |

Hiệu năng pipeline là thời gian inference model, không phải FPS video nguồn:

| Model | Tổng CPU time / 60 frame | Trung bình / frame |
|---|---:|---:|
| YOLO-A | 3.7608 s | 62.68 ms |
| YOLO-B | 3.6398 s | 60.66 ms |
| YOLO-C | 0 s | 0 ms; không được gate gọi |
| A+B inference-stage throughput | 8.107 frame/s | Không đồng nghĩa FPS phát video |

## 7. Logic và regression

| Test | Kết quả |
|---|---|
| red + crossing + stable track tạo event | PASS ở component test |
| green/yellow/unknown không tạo event | PASS |
| thiếu track ID không tạo event | PASS |
| stopline disabled không tạo event | PASS |
| crossing directional + hysteresis | PASS |
| deduplicate cùng track | PASS |
| `pytest -q` | NOT-RUN: `.venv` không có `pytest` |
| `python -m unittest discover -s tests -p "test*.py" -v` | 35 tests: 34 PASS, 1 FAIL |

Regression fail là `test_models_are_present`: `app.py` hiện trỏ legacy `models/yolo-A/best.pt` và `models/yolo-B/best.pt`; `models/yolo-B/best.pt` không tồn tại. Script cũ `source/test_two_models.py` cũng fail cùng nguyên nhân. Đây là bằng chứng production vẫn ở luồng legacy, không phải lý do để sửa production trong Giai đoạn 1.

## 8. Vấn đề, rủi ro và giới hạn

### High — Production path/class contract vẫn là legacy

- Vị trí: `app.py` `MODEL_A_PATH`/`MODEL_B_PATH`, `source/model_config.py`.
- Bằng chứng: app dùng `models/yolo-A` + `models/yolo-B`; checkpoint mới nằm `models/yoloA` + `models/yoloB` + `models/yoloC`; regression fail vì thiếu `models/yolo-B`.
- Ảnh hưởng: tích hợp Flask ngay sẽ không tự dùng ba checkpoint mới và có nguy cơ nhầm YOLO-C plate với model cũ.
- Sửa tối thiểu ở giai đoạn sau: thêm adapter/config test-only đã được phê duyệt, map rõ ba role; không đổi alias legacy hoặc ghi đè checkpoint.

### High — YOLO-B chưa có bằng chứng detection đèn trên sample/video hiện có

- Class mapping và load pass, nhưng output thực tế không có detection tin cậy.
- Ảnh hưởng: tín hiệu phải giữ UNKNOWN; không thể bật kết luận vi phạm.
- Sửa tối thiểu: bổ sung tập validation đèn có nhãn, crop/ROI đại diện camera, kiểm tra threshold và calibration; không hạ threshold để làm đẹp demo.

### High — ROI/vạch dừng chưa được cấu hình

- `CAM-01` có `stop_line_configured=0`, `signal_roi_json=NULL`.
- Ảnh hưởng: không thể xác minh giao cắt đúng hướng hoặc thời điểm đèn đỏ; end-to-end là **CHƯA ĐẠT/CHƯA THỰC HIỆN**.
- Sửa tối thiểu: cấu hình test-only cho đúng video/camera, có tọa độ tham chiếu và hướng; chạy lại trên video thật.

### Medium — OCR mới là smoke, không phải accuracy benchmark

- C nhận đúng một crop biển số rõ với output hợp lệ nhưng confidence 0.17.
- Cần tập biển số Việt Nam độc lập có ground truth để đo precision/recall và tỷ lệ UNKNOWN.

### Medium — Regression test có side effect SQLite

- Harness ba-model không ghi DB, nhưng regression suite gọi các đường code `initialize_evidence_db()` và làm hash DB đổi từ `f90eee...` trước regression thành `E6D76BAF07321EEDEF3E42A38AB76A2EF5DAC4117A2D8AF688BA7A7269DFC33A` sau regression.
- Không tìm thấy bản sao DB trong `.codex_backups`, Git hoặc workspace để khôi phục byte-for-byte. Đây là lỗi an toàn còn mở: cần restore từ backup chính thức trước khi coi workspace sạch.

## 9. Kết luận chuyển giai đoạn

Không đề xuất tích hợp Flask production ở thời điểm này.

Đã đạt: load cả ba model, kiến trúc/CBAM/class mapping, tensor finite, A+B cùng frame, ByteTrack smoke, logic fail-safe, C detection/OCR độc lập, không ghi DB trong harness.

Chưa đạt: YOLO-B nhận diện đèn trên dữ liệu thật, ROI/vạch dừng, event gate C trong video, OCR gắn với một track vi phạm thật, full-video validation, pytest baseline và trạng thái nguyên vẹn SQLite sau regression.

## 10. Bước tiếp theo được đề xuất

1. Restore `data/traffic_evidence.db` từ backup chính thức, sau đó kiểm tra SHA256.
2. Bổ sung validation set đèn có nhãn và xác định vì sao YOLO-B không phát hiện trên video/crop hiện tại.
3. Tạo cấu hình ROI/vạch dừng test-only cho đúng video, không ghi vào production DB.
4. Chạy lại full clip, kiểm tra nhiều cụm đèn/nhiều xe và gate C chỉ khi có event hợp lệ.
5. Chỉ sau khi các gate trên pass mới lập kế hoạch adapter ba model cho Flask; giữ legacy runtime nguyên vẹn trong lúc đánh giá.
