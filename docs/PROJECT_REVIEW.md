> **BẢN RÀ SOÁT LỊCH SỬ:** Các nhận định hai model, đường dẫn `source/test_two_models.py` và `source/detect_two_models.py` bên dưới thuộc snapshot cũ; các script đó không được giả định tồn tại trong project hiện tại. Xem [hợp đồng ba model](PROJECT_CONTRACT.md) và [kiểm toán hiện trạng](CURRENT_PROJECT_AUDIT_20261119.md).

# Báo cáo rà soát project

## 1. Tổng quan
Dự án đang ở giai đoạn phát triển từng phần với nền tảng AI và web kiểm thử đã có tính khả dụng nhưng chưa hoàn thiện toàn bộ chức năng vi phạm giao thông. Dựa trên code thực tế hiện có, các phần sau đã được quan sát và kiểm tra:
- Cấu trúc thư mục project có các thư mục `models`, `source`, `datasets`, `results`, `training_results` và file `app.py`.
- Hai mô hình YOLO11-A và YOLO11-B đã nạp thành công trong script `source/test_two_models.py` và `source/detect_two_models.py`.
- Đã có pipeline chạy video mẫu và ghi video kết quả.
- Flask web đã được triển khai ở mức MVP trong `app.py` và template `/templates/index.html` để upload ảnh/video, xử lý và xem video đầu vào/đầu ra.
- GPU/CPU fallback đã được kiểm tra thực tế. Trong môi trường hiện tại, PyTorch là bản CPU-only, không dùng CUDA.

## 2. Phân loại trạng thái từng hạng mục

| Hạng mục | Trạng thái | Ghi chú |
|---|---|---|
| Hai YOLO + CBAM | Đã triển khai và kiểm chứng | Có script kiểm tra nạp mô hình và xuất video mẫu. |
| Xử lý GPU và video | Đã triển khai nhưng chưa kiểm chứng đầy đủ trên CUDA | Môi trường hiện tại đang CPU-only; cần kiểm chứng khi có CUDA-enabled PyTorch. |
| Flask Web | Đã triển khai và kiểm chứng cơ bản | Dashboard upload/hiển thị/stream video cơ bản đã chạy thành công trên localhost. |
| Tiền xử lý ảnh | Đang phát triển | Chưa triển khai chính thức theo requirement. |
| ByteTrack | Chưa triển khai | Là roadmap tiếp theo. |
| Liên kết biển số với ID xe | Chưa triển khai | Cần triển khai khi pipeline vi phạm được xác định rõ hơn. |
| ROI đèn giao thông | Chưa triển khai | Cần xác định vạch dừng và ROI cụ thể. |
| Vạch dừng | Đang phát triển | Chưa có logic nghiệp vụ riêng biệt trong MVP. |
| Logic xác định vi phạm theo thời gian | Chưa triển khai | Đây là mô-đun cốt lõi của giai đoạn sau. |
| OCR | Chưa triển khai | Theo đề cương ưu tiên Tesseract; không được thúc ép đổi sang OCR khác mà không phê duyệt. |
| Lưu chứng cứ | Chưa triển khai | Là phần bắt buộc cho hệ thống sau này. |
| Cơ sở dữ liệu | Chưa triển khai | Cần xác định mô hình lưu trữ và quyền admin. |
| Camera realtime / RTSP | Chưa triển khai | Cần tích hợp ở giai đoạn sau. |
| Phân quyền | Chưa triển khai | Chưa có mô hình admin/user. |
| Kiểm thử, độ chính xác, FPS | Đã triển khai cơ bản | Cần đánh giá trong các điều kiện thực tế và so sánh CPU/GPU. |
| Báo cáo và minh chứng thực nghiệm | Đang phát triển | Có thể bổ sung thêm benchmark và minh chứng thực tế. |

## 3. Theo dõi thực trạng đã kiểm chứng

### 3.1. Hai YOLO + CBAM
- Dữ liệu model được lưu dưới `models/yolo-A/best.pt` và `models/yolo-B/best.pt`.
- `source/test_two_models.py` đã xác minh `CBAM` layer và `layers[-1].f == [17, 20, 23]` cho cả hai mô hình.
- `source/detect_two_models.py` đã xử lý video mẫu thành output video `results/two_models/test_traffic_result.mp4`.
- Đây là bằng chứng quan trọng rằng hai model đã nạp và chạy thành công trong môi trường hiện tại.

### 3.2. GPU / CUDA
- Kiểm tra thực tế cho thấy:
  - `torch.__version__ = 2.15.0+cpu`
  - `torch.cuda.is_available() == False`
  - `torch.cuda.device_count() == 0`
- GPU vật lý có sẵn là `NVIDIA GeForce GTX 1650` nhưng không có PyTorch CUDA-enabled. Vì vậy, hiện tại hệ thống phải dùng CPU fallback.
- Đây là một điểm rủi ro nếu người dùng muốn làm benchmark GPU, cần đảm bảo môi trường đúng bản PyTorch CUDA trước khi đưa ra kết luận về hiệu năng GPU.

### 3.3. Web Flask
- App hiện có trong `app.py` đã được triển khai ở mức dashboard để upload ảnh/video, phát hiện và xem video đầu vào/đầu ra.
- Giao diện đã được xây dựng trong `templates/index.html` với hai khung video, các trường điều khiển và hiển thị trạng thái hệ thống.
- Ứng dụng đã phản hồi HTTP thành công trên localhost trong quá trình kiểm tra.
- Cần lưu ý đây là web kiểm thử AI, không phải hệ thống hoàn chỉnh xác định vi phạm.

## 4. Các lỗi / rủi ro đã phát hiện

### 4.1. Môi trường GPU đang không sử dụng CUDA
- Mức độ: High
- Vấn đề: GPU vật lý có sẵn nhưng PyTorch đang chạy CPU-only.
- Hệ quả: Không thể kết luận hiệu năng GPU cho YOLO11. Các benchmark cần được làm lại khi có CUDA-enabled environment.
- Phương án tối thiểu: Cài đặt PyTorch CUDA tương ứng với driver và nền tảng Windows, sau khi đánh giá hướng dẫn chính thức và có phê duyệt rõ ràng.

### 4.2. Pipeline phát hiện vi phạm chưa được tích hợp đầy đủ
- Mức độ: High
- Vấn đề: Mô hình đang phát hiện phương tiện và biển số, nhưng logic xác định vi phạm theo thời gian, ROI đèn, vạch dừng, ID xe và tracking chưa được xây dựng đầy đủ.
- Hệ quả: Không thể công nhận hệ thống là “phát hiện vi phạm” theo nghiệp vụ hoàn chỉnh.
- Phương án tối thiểu: Giữ pipeline mục tiêu như hợp đồng kiến trúc, triển khai theo từng module và luôn kiểm thử hồi quy trên video mẫu.

### 4.3. OCR và lưu chứng cứ chưa có sẵn
- Mức độ: Medium
- Vấn đề: Đây là hạng mục bắt buộc trong đề cương nhưng chưa có module thực thi.
- Hệ quả: Không thể thực hiện lưu hồ sơ sự kiện, xác minh biển số và phản hồi sau khi phát hiện vi phạm.
- Phương án tối thiểu: giữ trong roadmap, không triển khai mơ hồ hoặc không kiểm chứng.

### 4.4. Khả năng A/B test và benchmark chưa được chuẩn hóa
- Mức độ: Medium
- Vấn đề: Cần phân biệt rõ FPS suy luận, FPS xử lý và FPS phát video. Hiện chưa có định nghĩa chuẩn và báo cáo minh chứng thống nhất trong project.
- Hệ quả: Có nguy cơ báo cáo sai hiệu suất.
- Phương án tối thiểu: thiết lập benchmark chuẩn với frame count, input resolution, inference time, processing time và VRAM (nếu có CUDA).

## 5. Đề xuất bước tiếp theo
1. Hoàn thiện quy chuẩn phát triển bằng các file `.github/copilot-instructions.md` và `.github/skills/project-code-review/SKILL.md` để đảm bảo mọi thay đổi tuân thủ nguyên tắc an toàn.
2. Duy trì pipeline mục tiêu theo `docs/PROJECT_CONTRACT.md` và không quy kết các bước chưa hoàn thành là đã triển khai.
3. Khi môi trường CUDA hợp lệ, thực hiện benchmark thực tế với:
   - FPS suy luận YOLO-A
   - FPS suy luận YOLO-B
   - FPS pipeline toàn bộ
   - VRAM sử dụng
   - Độ phân giải đầu vào
   - Tổng frame
4. Hoàn thiện web kiểm thử AI theo đúng mục tiêu đã nêu, không thêm tính năng giả hoặc nút chưa triển khai.
5. Bắt đầu triển khai các module sau theo thứ tự logic:
   - ROI đèn giao thông
   - Vạch dừng
   - Tracking phương tiện
   - Liên kết biển số với ID xe
   - Xác định vi phạm thời gian thực
   - OCR và lưu chứng cứ
6. Chỉ sau khi các module cốt lõi ổn định mới mở rộng sang lưu trữ, phân quyền và camera realtime.

## 6. Kết luận
Project đã có nền tảng tốt về YMLO11, CBAM, script kiểm thử, video mẫu, và web dashboard cơ bản. Tuy nhiên, chưa thể coi hệ thống là hoàn chỉnh vì các phần cốt lõi như logic vi phạm, tracking, ROI, OCR và lưu chứng cứ còn chưa có bằng chứng thực thi đầy đủ. Vì vậy, bước tiếp theo phải là phát triển theo lớp module, có kiểm thử, có benchmark và tuân theo hợp đồng kiến trúc đã đặt ra.
