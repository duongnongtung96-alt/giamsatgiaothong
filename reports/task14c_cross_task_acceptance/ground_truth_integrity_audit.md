# TASK 14C — GROUND TRUTH INTEGRITY AUDIT

## 1. Kết luận phân loại chính thức

> **PHÂN LOẠI BẮT BUỘC:** Cả hai tập tọa độ tham chiếu `reports/task14a_autogeometry_closure/manual_ground_truth.json` (4 video Task 14A) và `reports/task14b_visual_evidence_closure/manual_ground_truth_7videos.json` (7 video chính thức Task 14B) **KHÔNG PHẢI** ground truth thủ công độc lập do con người ký xác nhận (*independent human-annotated ground truth*).
>
> Trạng thái khoa học chính xác của hai tệp này là: **`AI-assisted provisional ground truth`** (tọa độ tham chiếu tạm thời có hỗ trợ của AI).

## 2. Bằng chứng kiểm toán nguồn gốc dữ liệu

1. **Quy trình tạo tọa độ:**
   - Trong Task 14A và Task 14B, tác nhân AI đã trích xuất contact sheet có lưới tọa độ pixel (`x`, `y`) từ các khung hình đại diện của video, tự quan sát trực quan hình ảnh và nhập tọa độ `road_roi`, `lane_roi`, `signal_roi`, `stop_line` vào tệp JSON.
   - Chưa có chuyên gia hoặc người chấm độc lập bên ngoài vẽ lại vùng trên công cụ gán nhãn (như LabelMe/CVAT) và ký xác nhận độc lập.
2. **Dấu hiệu phụ thuộc vào đầu ra mô hình trên video `1795532625428`:**
   - Trong lần gán nhãn ban đầu trên contact sheet 3 ô ghép ngang của video `1795532625428_213613169602811173_4786259612591525823.mp4`, tọa độ `signal_roi` bị đọc lệch ngang thành `[625, 0, 682, 102]`.
   - Sau khi kiểm tra đối chiếu với phát hiện toàn khung hình của YOLO-B (`[579, 0, 612, 88]`) và xác nhận lại vị trí cột đèn thực tế trên khung gốc `1280x720`, tọa độ đã được hiệu chỉnh thành `[570, 0, 625, 100]`.
   - Việc điều chỉnh dựa trên kiểm tra chéo với phát hiện của mô hình là hợp lệ về mặt sửa lỗi đọc lưới ảnh, nhưng **làm mất tính độc lập tuyệt đối** của một bộ benchmark ground truth học thuật nếu không được công bố minh bạch.
3. **Giá trị sử dụng thực tế trong báo cáo khóa luận:**
   - **Được phép dùng cho:**
     - Mô phỏng bước **Admin xác nhận hình học (`ADMIN_CONFIRMED`)** trên giao diện cấu hình camera/upload (vì ngoài thực tế Admin cũng kéo vẽ stop-line và signal ROI trực tiếp trên khung hình camera).
     - Kiểm thử hồi quy kỹ thuật và đánh giá định hướng sai số ước lượng (`IoU`, sai số `y` của stop-line).
   - **KHÔNG được phép tuyên bố là:**
     - *"Ground truth chuẩn do con người gán nhãn độc lập"* trong phần thực nghiệm định lượng của luận văn trước khi có vòng rà soát/ký duyệt thủ công của sinh viên/giảng viên hướng dẫn.

## 3. Kiểm tra tính toàn vẹn 7 video chính thức (`datasets/test_videos/`)

- Tổng số tệp video trong `datasets/test_videos/`: **7 tệp duy nhất** (0 trùng lặp SHA-256, 0 thiếu).
- Các chỉ số kỹ thuật đo trực tiếp từ luồng video (độ phân giải, FPS, số frame, thời lượng, độ rộng viền đen pillarbox trái/phải `126–146 px` trên 5 video Đắk Lắk) là **dữ liệu đo máy xác định (deterministic)**, độc lập hoàn toàn với ground truth hình học.

## 4. Khuyến nghị trước khi nộp khóa luận (07/12/2026)

1. Mở các ảnh overlay trong `reports/task14b_visual_evidence_closure/overlay_examples/` và đối chiếu bằng mắt người trực tiếp từng vạch dừng (`stop_line`), vùng đèn (`signal_roi`) và hành lang (`lane_roi`) cho cả 7 video.
2. Ghi rõ trong chương Thực nghiệm của báo cáo khóa luận: tọa độ hình học được **Admin hiệu chuẩn/xác nhận trực quan trên khung hình thật** (và nêu rõ phần AutoGeometry ước lượng độc lập so với phần Admin-Confirmed).
