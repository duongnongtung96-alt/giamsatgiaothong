# Ghi chú bản hoàn thiện project — 19/11/2026

Bản này được tạo từ `traffic_ai_project_share_20261119_215505.zip`, chỉnh sửa trên bản sao và giữ nguyên ba checkpoint YOLO-A/B/C.

## File thay đổi chính

- `app.py`: migration thời gian crossing/confirmation; đồng bộ bottom-center và direction; áp giới hạn video; kiểm tra ảnh chứng cứ/crop xe trước khi ghi hồ sơ thật; API báo lỗi 400 khi thiếu chứng cứ; luồng public/admin login.
- `source/violation_engine.py`: chốt trạng thái đèn tại crossing vật lý; hỗ trợ stop-line hữu hạn và hướng trái/phải; lưu timestamp/frame crossing và confirmation; chống crossing trùng/hủy attempt không hợp lệ.
- `source/media_analysis.py`: candidate vạch dừng ngang/đứng và lane geometry theo chiều xe cho upload; giữ fail-safe khi chưa đủ bằng chứng.
- `templates/index.html`: chỉ Admin đã xác thực mới có tab AI/camera/Admin; ẩn login khỏi trang công khai; điều hướng hash public bị chặn; hỗ trợ lựa chọn hướng camera.
- `tests/`: test thời gian, tracking, AutoGeometry, phân quyền và yêu cầu chứng cứ; một số test Flask chưa chạy được trong container vì thiếu dependency.
- `models/yoloB/yolo11n_cbam_traffic_light_B.yaml`: `nc` sửa 4 thành 3 để khớp YOLO-B V2.
- `README.md`, `docs/PROJECT_CONTRACT.md`, `.github/`: đồng bộ tài liệu theo ba model.
- `docs/CURRENT_PROJECT_AUDIT_20261119.md`: kết quả, bằng chứng và giới hạn kiểm thử.

## Kiểm thử

- 40/40 test logic độc lập PASS.
- Python compile PASS (26 file).
- Jinja render 3 chế độ PASS; inline JavaScript `node --check` PASS.
- Model config và checkpoint manifest PASS; không đổi hash weights.
- SQLite migration round-trip trên DB tạm PASS.
- Video test 497/497 frame giải mã PASS.
- Full unittest discovery: 40 test chạy PASS; 8 module ERROR lúc import vì container thiếu Flask/Werkzeug và Ultralytics. Không được báo full-suite PASS.

Chi tiết xem `docs/CURRENT_PROJECT_AUDIT_20261119.md` và `docs/test-results/`.

## Cần xác minh trên Windows

Chạy `\.venv\Scripts\python.exe -m unittest discover -s tests -v` trong project sau khi giải nén. Nếu còn lỗi, giữ nguyên log và gửi lại; không xóa DB, checkpoint hoặc dependency để làm test đạt.
