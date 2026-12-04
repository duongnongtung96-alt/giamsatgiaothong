# 14 – UNVERIFIED, NOT_AVAILABLE & CONFIGURATION-DEPENDENT ITEMS

Theo quy tắc **`ACCURACY > COMPLETENESS > PRESENTATION`**, tài liệu này liệt kê minh bạch toàn bộ những nội dung **chưa có đủ bằng chứng gốc trong project** hoặc **chưa được kiểm chứng độc lập**, để tránh viết sai sự thật trong báo cáo tốt nghiệp.

---

## 1. Hạng mục thiếu dữ liệu gốc trong repo (`NOT_AVAILABLE`)

| Hạng mục | Chi tiết thiếu bằng chứng | Ghi chú cho báo cáo tốt nghiệp |
|---|---|---|
| **Metrics huấn luyện bản Baseline YOLO11n (không CBAM)** | Không tìm thấy `results.csv` hay JSON đánh giá của mô hình Baseline (YOLO11n gốc không CBAM) cho cả 4 model A/B/C/D trong `training_results/`. | Nếu viết bảng so sánh Baseline vs Hybrid CBAM, cần lấy thêm file log gốc từ Google Drive/Colab trước khi trích dẫn. |
| **Log huấn luyện gốc của YOLO-B V2 đang active (`E1A34901`)** | Trong repo chỉ có `model_info.json` (mô tả kiến trúc/SHA-256) của bản V2, không có `results.csv` hay số lượng ảnh train của V2. Log 35K trong `training_results/yoloB/YOLOB_FINAL_35K/` thuộc bản 35K (`1501A053`, đã rollback). | Phải nêu rõ số liệu `mAP50=0.9031` thuộc thí nghiệm 35K, và giải thích lý do vận hành bản V2 thực tế để tránh FP biển báo. |
| **Log huấn luyện gốc của YOLO-C đang active (`41652FC8`)** | `training_results/yoloC/results.csv` (`mAP50=0.98857`) và `models/yoloC/args.yaml` thuộc bản 40K (`083A8FF9`, đã rollback vì làm hụt OCR clip `12H`). Không có `results.csv` riêng cho checkpoint `41652FC8`. | Nêu rõ checkpoint `41652FC8` được chọn qua đối chứng E2E OCR thực tế (`12H-019.21`). |
| **Phân bố chi tiết từng lớp (`class distribution`) & Thời lượng huấn luyện (`training duration`)** | Không tìm thấy trong `args.yaml`, `results.csv` hay `training_metadata.json` của YOLO-A/B/C/D. | Ghi rõ là không có trong log lưu cục bộ hoặc bổ sung từ notebook Colab gốc. |
| **Quy mô chính xác tập dữ liệu YOLO-D & YOLO-C** | `data_721.yaml` (YOLO-D) và `FINAL_40K/data.yaml` (YOLO-C) nằm tại `/content/...` trên Colab, không có trong máy cục bộ. | Không tự bịa số lượng ảnh train/val/test chính xác khi chưa mở lại file trên Drive. |

---

## 2. Hạng mục phụ thuộc môi trường / chưa kiểm chứng thực địa (`CONFIGURATION_DEPENDENT` / `UNVERIFIED`)

| Hạng mục | Trạng thái | Lý do chưa kiểm chứng độc lập |
|---|---|---|
| **Hiệu năng & FPS trên GPU CUDA thực tế** | `CONFIGURATION_DEPENDENT` | Môi trường kiểm toán chạy trên CPU (`get_runtime_device() == "cpu"`). Chưa có log đo FPS realtime (30 FPS) trên GPU NVIDIA thực tế. |
| **Giám sát Live Camera RTSP giao thông thực địa 24/7** | `UNVERIFIED` | Chỉ mới kiểm thử qua mock trong `test_task10a_live_camera_backend.py`; chưa đo độ ổn định reconnect RTSP, rò rỉ bộ nhớ hoặc độ trễ luồng MJPEG trên IP camera giao thông thật. |
| **Độ chính xác nhận diện ban đêm / mưa / sương mù / đông xe che khuất kéo dài** | `UNVERIFIED` | 5 video kiểm thử chính thức (`388`, `398`, `410`, `428`, `12H`) chủ yếu là điều kiện ban ngày/ánh sáng tương đối rõ; chưa có bộ video chuẩn hóa cho ban đêm, mưa lớn hoặc nhiều xe vượt đèn đỏ cùng lúc. |
| **3 bài test bị `SKIP` sau cleanup Task 36** | `UNVERIFIED` (sau cleanup) | `test_critical_image_geometry.py:L55`, `test_task31_monitoring_region.py:L58`, `test_task32c_recovery.py:L49` đều đã PASS trước khi dọn ảnh chẩn đoán trong `uploads/`, và tự bỏ qua sạch sau cleanup (`0 FAIL, 0 ERROR`). |
| **Báo cáo lịch sử trong `docs/` và `reports/` (Task 04–34)** | `DOCUMENTED_BUT_NOT_INDEPENDENTLY_VERIFIED` | Các kết quả đo cũ trước ngày 2026-12-01 phản ánh phiên bản checkpoint cũ (ví dụ YOLO-A cũ `576CABAF`), không dùng thay cho kết quả sau Hotfix 2026-12-01. |

---

## 3. Chức năng giao diện chưa triển khai (`NOT_IMPLEMENTED`)

- **Nộp phạt trực tuyến (`#payButton`):** Luôn ở trạng thái `disabled` (`templates/index.html:L332`), chỉ có modal chuyển hướng tĩnh tới `https://dichvucong.gov.vn/` chưa tích hợp cổng thanh toán hay tra cứu quyết định xử phạt.
- **Gửi phản hồi / Kháng nghị trực tuyến (`#feedbackButton`):** Chỉ hiện thông báo văn bản tĩnh (`templates/index.html:L261`), không có API hay bảng CSDL lưu khiếu nại.
- **Tài khoản người dân / đa luồng camera song song / tệp triển khai Cloud (`Dockerfile`, `wrangler.toml`, `gunicorn.conf.py`):** Chưa được xây dựng trong mã nguồn hiện tại.
