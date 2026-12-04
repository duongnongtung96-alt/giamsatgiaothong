# Hệ thống AI giám sát phương tiện vượt đèn đỏ

Đây là project Flask/Python hiện có, được phát triển tiếp trên kiến trúc YOLO11 + CBAM, OpenCV, ByteTrack, Tesseract OCR và SQLite. Mã nguồn phải được thay đổi theo hướng tích hợp tối thiểu, giữ các chức năng đang hoạt động và có kiểm thử hồi quy.

## 1. Runtime chính thức: ba model riêng biệt

| Model | Vai trò | Lớp theo checkpoint | Checkpoint |
|---|---|---|---|
| YOLO-A | Phát hiện phương tiện | `bus`, `car`, `motorbike`, `truck` | `models/yoloA/best.pt` |
| YOLO-B V2 | Phát hiện đèn giao thông | `green`, `red`, `yellow` | `models/yoloB/best.pt` |
| YOLO-C | Phát hiện biển số | `license_plate` | `models/yoloC/best.pt` |

`app.py` mặc định chọn `three_models`. Có nhánh legacy để tương thích ngược; không dùng nhánh legacy làm cấu hình nghiệm thu hiện tại. Model YAML YOLO-B phải khai báo `nc: 3` cho đúng checkpoint V2. Không thay checkpoint bằng `last.pt` hoặc tự ý huấn luyện lại.

## 2. Pipeline và quy tắc vi phạm

Luồng chức năng: nguồn video/camera → YOLO-A → tracking → YOLO-B và trạng thái đèn → làn/hướng/vạch dừng → violation engine → YOLO-C → crop/association → Tesseract OCR → kiểm chứng → chứng cứ/SQLite → Web.

Chỉ ghi nhận khi track ổn định, xe ở trong làn/hướng hợp lệ, điểm tham chiếu đáy-giữa bounding box thực sự cắt qua đoạn vạch dừng hữu hạn, và tín hiệu được xác định là RED tại thời điểm crossing. Trạng thái tại frame xác nhận trễ không được ghi đè trạng thái tại crossing. Crossing lúc GREEN hoặc UNKNOWN không được tạo vi phạm. Không kết luận chỉ vì xe đang ở trong giao lộ khi đèn đỏ.

Thời gian nguồn, crossing, confirmation và ghi hồ sơ là các mốc riêng. Geometry upload chưa xác minh phải tiếp tục ở trạng thái candidate/unknown, không được ghi hồ sơ nghiệp vụ.

## 3. Video upload và camera trực tiếp

- **Video upload:** phân tích độc lập trên chính video được tải lên, không tái sử dụng hiệu chỉnh ROI/vạch/làn từ camera khác. AutoGeometry chỉ tự xác nhận khi các thành phần đủ độ tin cậy và nhất quán. Không ép người dùng vào màn hình xác nhận geometry thủ công; trường hợp chưa đủ bằng chứng phải hiển thị giới hạn và không tạo sự kiện vi phạm.
- **Camera trực tiếp:** cấu hình ROI, signal, lane, stop line và direction được lưu riêng theo camera; chỉ Admin đã đăng nhập được chỉnh sửa. Tracking state giữa các nguồn không được dùng chung.

## 4. Chạy trên Windows

Dùng Python 3.11 trong `.venv` của project. Mở Terminal tại thư mục gốc (nơi có `app.py`) và chạy:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Khởi chạy Flask (sau khi cài đủ dependency trong `requirements.txt`):

```powershell
.\.venv\Scripts\python.exe app.py
```

Tạo Admin cục bộ bằng Flask CLI:

```powershell
.\.venv\Scripts\python.exe -m flask --app app admin-create --username admin_local
```

Mật khẩu được nhập theo quy trình CLI; project không tạo sẵn tài khoản/mật khẩu mặc định. Đặt `TRAFFIC_AI_SECRET_KEY` cố định khi cần duy trì phiên giữa các lần chạy. `TRAFFIC_AI_DB_PATH`, `TRAFFIC_AI_UPLOAD_DIR`, `TRAFFIC_AI_OUTPUT_DIR` cho phép tách dữ liệu runtime khỏi mã nguồn.

Tesseract cần được cài riêng trên Windows; có thể cấu hình đường dẫn qua `TESSERACT_BIN`. CUDA chỉ được xem là hoạt động sau khi kiểm tra PyTorch CUDA và chạy inference trên GPU thực tế.

## 5. Cấu trúc chính

- `app.py`: Flask routes, điều phối inference, upload/video, camera, OCR, evidence và SQLite.
- `source/model_config.py`: vai trò model, checkpoint path, class mapping và kiểm tra CBAM.
- `source/detection_types.py`: cấu trúc detection thống nhất.
- `source/track_ledger.py`: liên kết track và hành trình phương tiện.
- `source/vehicle_zones.py`: lọc ROI/làn/hướng.
- `source/violation_engine.py`: tracking crossing, trạng thái đèn tại crossing và quyết định vi phạm.
- `source/media_analysis.py`: ước lượng hình học độc lập cho upload.
- `source/live_camera.py`: luồng camera trực tiếp.
- `templates/`, `static/`: giao diện Web.
- `tests/`: unit, regression và integration tests.
- `docs/`: hợp đồng kỹ thuật, báo cáo lịch sử và kiểm toán hiện trạng.

## 6. Kiểm thử và giới hạn đã biết

Kết quả kiểm thử phải được báo theo lệnh thực sự chạy và phân loại PASS/FAIL/ERROR/SKIP. Test logic tổng hợp không chứng minh độ chính xác của model trên video thật. Cần đánh giá riêng bằng video có ground truth, đo precision/recall/mAP, kiểm tra YOLO-B trên tập gán nhãn, kiểm tra OCR biển số, và chạy trên GPU/camera thực tế trước khi tuyên bố nghiệm thu.

Báo cáo trong `docs/` có ngày và trạng thái khác nhau; một số là ảnh chụp lịch sử của pipeline hoặc checkpoint trước đó. Hợp đồng hiện tại là `docs/PROJECT_CONTRACT.md`; trạng thái kiểm toán mới nhất xem `docs/CURRENT_PROJECT_AUDIT_20261119.md`. Không lấy số test hoặc tuyên bố PASS từ báo cáo lịch sử làm kết quả test hiện tại.
