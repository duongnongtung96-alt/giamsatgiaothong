# Quy tắc phát triển project giám sát vượt đèn đỏ

## Kiến trúc hiện hành
Project hiện dùng **ba model YOLO11 + CBAM** tách vai trò:
- YOLO-A: `models/yoloA/best.pt`, class `bus`, `car`, `motorbike`, `truck`.
- YOLO-B V2: `models/yoloB/best.pt`, class `green`, `red`, `yellow`.
- YOLO-C: `models/yoloC/best.pt`, class `license_plate`.

Runtime mặc định là `three_models`. Nhánh legacy chỉ giữ để tương thích, không thay thế runtime ba model. Không đổi vai trò, class mapping, CBAM hoặc checkpoint; không thay `best.pt` bằng `last.pt`.

## Nguyên tắc bắt buộc
1. Đọc file, caller/callee và test liên quan trước khi sửa.
2. Tiếp tục trên cấu trúc project hiện tại; không viết lại từ đầu, không tạo pipeline sản xuất song song.
3. Thay đổi tối thiểu, giữ API và chức năng cũ nếu không có lý do kỹ thuật chứng minh cần đổi.
4. Không xóa/ghi đè checkpoint, dữ liệu, database thật, evidence hoặc kết quả huấn luyện.
5. Không tạo hồ sơ vi phạm giả để chứng minh hệ thống; test database phải độc lập.
6. Không khẳng định test/model/camera/CUDA đã đạt nếu chưa chạy đúng điều kiện và có log.
7. Không nâng cấp/hạ cấp dependency hoặc thay kiến trúc model tùy tiện.
8. Kiểm tra diff, tương thích liên module, regression và đường rollback sau mỗi nhóm sửa.

## Quy tắc nghiệp vụ trọng yếu
- Điểm tham chiếu cho lane/crossing là bottom-center của bounding box, nhất quán giữa `VehicleZoneFilter` và `ViolationEngine`.
- Chỉ ghi vi phạm khi track ổn định, nằm trong lane/hướng được phép, cắt đoạn stop-line hữu hạn và tín hiệu xác nhận là RED tại thời điểm crossing.
- RED lúc crossing rồi GREEN trước frame xác nhận vẫn là vi phạm; GREEN lúc crossing rồi RED sau đó không phải vi phạm; UNKNOWN/transition lúc crossing là inconclusive.
- Không kết luận từ việc xe đang ở trong giao lộ; không tạo bản ghi lặp; không ghép biển số với xe bằng chuỗi OCR.
- Video upload phải độc lập với cấu hình camera; hình học chưa xác minh thì không ghi hồ sơ. Camera trực tiếp mới dùng calibration lưu theo camera và chỉ Admin được cấu hình.
- Public chỉ tra cứu dữ liệu được phép; mọi endpoint nhạy cảm phải kiểm tra quyền ở backend, không chỉ ẩn nút UI.

## Quy trình kiểm thử và báo cáo
- Chạy syntax/import/unit/regression/integration phù hợp; ghi đúng PASS/FAIL/ERROR/SKIP và lệnh đã chạy.
- Synthetic tests chỉ xác minh logic/hợp đồng code, không chứng minh độ chính xác AI.
- Khi thiếu Flask/Ultralytics, GPU, camera, Tesseract hoặc ground-truth video, ghi rõ NOT RUN/NOT VERIFIED và lý do.
- Chỉ đánh dấu COMPLETE khi có code, kiểm thử, đầu ra và bằng chứng; nếu chưa đủ thì PARTIAL/BLOCKED.

Hợp đồng kỹ thuật chi tiết và hiện hành ở `docs/PROJECT_CONTRACT.md`; trạng thái mới nhất ở `docs/CURRENT_PROJECT_AUDIT_20261119.md`.
