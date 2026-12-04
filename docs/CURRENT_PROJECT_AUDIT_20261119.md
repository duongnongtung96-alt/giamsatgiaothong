# Kiểm toán hiện trạng project — 19/11/2026

**Đối tượng:** Gói `traffic_ai_project_share_20261119_215505.zip` do người dùng cung cấp.  
**Phương pháp:** Làm việc trên bản giải nén riêng; không sửa project gốc trên máy người dùng. Không có database sản xuất trong gói đầu vào.

## 1. Kết luận tổng quan

Project hiện có đầy đủ khung ứng dụng Flask, mã nguồn xử lý, giao diện, test, tài liệu, ba checkpoint YOLO-A/B/C và một video thử nghiệm. Đã sửa một số lỗi logic có căn cứ, đồng bộ hợp đồng ba model, tăng điều kiện an toàn lưu hồ sơ và bổ sung kiểm thử hồi quy.

**Trạng thái tổng thể: PARTIAL — chưa đủ điều kiện nghiệm thu toàn hệ thống.** 40 test logic độc lập có thể chạy trong môi trường kiểm toán hiện tại đều PASS; kiểm thử toàn bộ bị chặn ở bước import do môi trường này không có Flask/Werkzeug và Ultralytics. Chưa chạy inference ba model, OCR end-to-end, camera/RTSP, CUDA hoặc đánh giá chính xác trên video gán nhãn.

## 2. Cấu trúc và checkpoint đã kiểm kê

Project có `app.py`, `source/`, `templates/`, `static/`, `tests/`, `docs/`, `.github/`, `models/yoloA/`, `models/yoloB/`, `models/yoloC/` và `datasets/test_videos/test_traffic.mp4`.

| Thành phần | Checkpoint | Classes runtime | SHA-256 |
|---|---|---|---|
| YOLO-A | `models/yoloA/best.pt` | bus, car, motorbike, truck | `576cabaf4dcc3db58b2a675999bce6552c31d5b14fe2ecc407186b03639e9cc7` |
| YOLO-B V2 | `models/yoloB/best.pt` | green, red, yellow | `e1a3490112b73544aaad8d0960c1c7d46185338b0a1fcaeed24d6caa3a44c2f0` |
| YOLO-C | `models/yoloC/best.pt` | license_plate | `41652fc8a0c83e675df6f29f60e3f63746fb841c0bba65f72bfcfd6045e9077d` |

Đã xác minh bằng `build_functional_model_config(..., mode=THREE_MODELS_MODE)` rằng cả ba checkpoint tồn tại và được ánh xạ đúng vai trò/class trong cấu hình runtime. YAML YOLO-B trước đó ghi `nc: 4`, không khớp checkpoint V2 ba class; đã sửa thành `nc: 3`. **Không thay đổi bất kỳ file `.pt` nào.**

Các class/đường dẫn legacy vẫn được giữ để tương thích; không được hiểu là runtime ba model đang dùng nhánh đó.

## 3. Các thay đổi trong bản hiện tại

### 3.1 Violation engine và tracking

- Dùng bottom-center của bounding box làm điểm tiếp xúc mặt đường, đồng bộ với lọc lane.
- Xét đoạn stop-line hữu hạn, hỗ trợ đường ngang, đứng, nghiêng và hướng up/down/left/right.
- Lưu tín hiệu tại thời điểm crossing từ hai quan sát kẹp quanh crossing; nếu trạng thái chuyển tiếp/UNKNOWN thì không tự kết luận.
- RED tại crossing rồi GREEN trước frame xác nhận vẫn giữ sự kiện; GREEN tại crossing rồi RED sau đó không trở thành vi phạm.
- Lưu riêng crossing timestamp/frame và confirmation timestamp/frame; tránh event trùng và hủy attempt khi xe quay lại phía tiếp cận trước khi xác nhận.

### 3.2 AutoGeometry cho upload

- Bổ sung ứng viên vạch dừng đứng cho hướng trái/phải và hỗ trợ đánh giá quỹ đạo tương ứng.
- Candidate không tự động trở thành geometry đã xác minh chỉ dựa trên một ít track tổng hợp; trường hợp thiếu bằng chứng tiếp tục `NEEDS_CONFIRMATION`/UNKNOWN và không cho phép ghi hồ sơ.
- Video upload tiếp tục hoạt động độc lập, không kế thừa calibration của camera.

### 3.3 SQLite và chứng cứ

- Schema có các cột crossing/confirmation timestamp và frame index; migration được giữ theo hướng bổ sung cột, không xóa bảng.
- `record_violation()` từ chối ghi hồ sơ nghiệp vụ thật nếu thiếu ảnh chứng cứ hoặc crop phương tiện an toàn, không tồn tại hoặc không giải mã được. Bản ghi demo được đánh dấu `test_only` tiếp tục tách biệt.
- Endpoint ghi hồ sơ trả lỗi 400 khi thiếu chứng cứ thay vì tạo bản ghi rỗng.
- Các luồng AI hiện tại lưu và giải mã ảnh trước khi gọi persistence.

### 3.4 Camera/Admin/Web

- Đồng bộ hướng vạch dừng theo direction vector và hỗ trợ vạch đứng trong cấu hình camera.
- Người dùng công khai chỉ thấy tra cứu và hướng dẫn; các tab AI/camera/Admin chỉ xuất hiện trong trang Admin đã xác thực. Hash điều hướng thủ công vào trang nội bộ bị đưa về trang tra cứu.
- Trang công khai không hiển thị cổng đăng nhập thường trực; `/admin` chuyển người chưa đăng nhập đến trang yêu cầu xác thực.
- Kiểm soát endpoint phía server vẫn là lớp bảo vệ chính; ẩn tab không thay thế kiểm tra quyền backend.

### 3.5 Tài liệu và môi trường phát triển

- Cập nhật README và `PROJECT_CONTRACT.md` theo kiến trúc ba model hiện hành.
- Cập nhật chỉ dẫn `.github` để không còn nhầm lẫn “hai model”/đường dẫn legacy.
- Thêm cảnh báo vào báo cáo cũ để phân biệt số liệu lịch sử với kết quả hiện tại.
- Cập nhật `.gitignore` cho `.venv-cuda`, database local, secret, backup và output sinh tự động.

## 4. Kiểm thử thực tế trong container kiểm toán

| Hạng mục | Kết quả | Phạm vi / ghi chú |
|---|---|---|
| Python compile | PASS | `python -m compileall -q app.py source tests`; 26 file Python |
| Temporal evidence | PASS | 14/14 test |
| Vehicle tracking | PASS | 10/10 test |
| Media analysis / AutoGeometry | PASS | 16/16 test |
| Tổng test logic độc lập | PASS | 40/40 test; log tại `test-results/targeted_logic_20261119.log` |
| Jinja template render | PASS | Render ba trạng thái public, trang yêu cầu đăng nhập, Admin đã đăng nhập |
| Inline JavaScript syntax | PASS | Trích script từ template và chạy `node --check` |
| Model config / path / class map | PASS | Ba checkpoint tồn tại; runtime `three_models` sẵn sàng theo cấu hình tĩnh |
| SQLite migration round-trip | PASS (thử nghiệm SQL cô lập) | DB tạm; thực thi các câu CREATE/ALTER/INSERT hiện có và xác nhận đọc lại các timestamp/frame crossing |
| Video sample decode | PASS | 3840×2160, 59.940 FPS, 497/497 frame giải mã, 8.292 giây |
| Full unittest discovery | BLOCKED | 48 mục unittest: 40 test thực thi PASS, 8 module lỗi import; thiếu `flask`/`werkzeug` và `ultralytics` trong container này |

**Lưu ý về số lượng:** 11 file test hiện có định nghĩa 119 hàm `test_*`. Không phải 119 test đã chạy. 40/40 là các test trong ba module độc lập đã thực thi thành công. Full discovery thất bại do dependency import, không được ghi thành full-suite PASS.

Log full discovery: `test-results/full_unittest_discovery_20261119.log`.

## 5. Các kiểm thử chưa chạy / chưa được xác minh

| Hạng mục | Trạng thái | Lý do |
|---|---|---|
| Flask route/client/auth integration | NOT RUN | Container không cài Flask/Werkzeug |
| Ultralytics model loading/inference A/B/C | NOT RUN | Container không cài Ultralytics |
| Tesseract OCR end-to-end | NOT RUN | Chưa chạy pipeline OCR trong môi trường ứng dụng đầy đủ |
| CUDA/GPU | NOT RUN | PyTorch hiện có là build CPU-only |
| Webcam và RTSP | NOT RUN | Không có camera/IP stream thật được cấp trong container |
| Video có ground truth vi phạm | NOT RUN | Clip mẫu hiện có không kèm nhãn crossing/ground truth đã xác minh |
| Precision/Recall/mAP và OCR accuracy | NOT RUN | Thiếu tập đánh giá có nhãn độc lập |
| FPS/latency trên máy người dùng | NOT RUN | Cần chạy trên máy Windows/Python 3.11.9 của project |

Video decode toàn bộ frame chỉ xác nhận tệp đọc được, không chứng minh model nhận diện đúng hoặc phát hiện vi phạm chính xác.

## 6. Các rủi ro còn lại theo mức độ

1. **HIGH — YOLO-B chất lượng thực tế:** báo cáo dữ liệu trước đó ghi nhận dữ liệu traffic-light chưa được gán nhãn đủ để fine-tune/đánh giá độc lập. Cần tạo tập test có ground truth trước khi tuyên bố chất lượng model.
2. **HIGH — End-to-end persistence/API:** logic lưu chứng cứ đã được siết và có test bổ sung, nhưng test Flask chưa chạy được trong container thiếu dependency.
3. **HIGH — AutoGeometry:** có thêm candidate cho hướng trái/phải, nhưng không nên bật ghi vi phạm nếu geometry chưa đạt điều kiện confidence/consistency; các candidate tổng hợp không chứng minh độ tin cậy trên CCTV thực tế.
4. **MEDIUM — OCR:** cần kiểm tra thực tế các crop một dòng/hai dòng, ảnh mờ, góc nghiêng và xác minh sự liên kết plate-vehicle.
5. **MEDIUM — Camera và hiệu năng:** chưa xác minh RTSP, CUDA, throughput và latency trên máy người dùng.
6. **MEDIUM — Tài liệu lịch sử:** các report cũ vẫn được giữ nguyên dữ liệu lịch sử nhưng đã có banner cảnh báo; khi hoàn thiện đồ án cần thay bằng số liệu thử nghiệm cuối cùng.

## 7. Cách kiểm thử trên máy Windows của người dùng

Từ thư mục gốc project, dùng Python 3.11 trong `.venv`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Chỉ khi toàn bộ test kết thúc không có ERROR/FAIL mới ghi nhận full suite PASS. Sau đó mới chạy:

```powershell
.\.venv\Scripts\python.exe app.py
```

Thực hiện kiểm tra UI, Admin, video upload, camera và model trên máy có đủ dependency; giữ lại log/ảnh/video đầu ra để đối chiếu. Không xóa DB hoặc checkpoint cũ để xử lý test fail.

## 8. Rollback và an toàn

- Bản ZIP phát hành là một bản sao độc lập; giữ nguyên thư mục project gốc trước khi giải nén đè.
- Không xóa `.venv`, `.venv-cuda`, database thật, checkpoint hay các video/dữ liệu gốc.
- Nếu phát sinh lỗi sau thay đổi, khôi phục file tương ứng từ bản ZIP đầu vào/backup, không dùng `git reset --hard` hoặc lệnh xóa hàng loạt.

---

**Kết luận trạng thái:** các sửa đổi logic và test cô lập đạt trong phạm vi có thể chạy; hệ thống vẫn ở mức **PARTIAL**, chưa thể gọi là COMPLETE/đã nghiệm thu vì runtime Flask + Ultralytics và AI accuracy trên dữ liệu thật chưa được kiểm chứng trong môi trường hiện tại.
