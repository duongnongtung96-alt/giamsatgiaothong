# Bắt đầu với bản project đã chỉnh sửa

Bản ZIP này được tạo từ project bạn gửi ngày 19/11/2026. Giải nén nội dung vào một **bản sao** của thư mục project hiện tại, không giải nén đè lên bản duy nhất đang dùng.

## Giữ nguyên các thành phần cục bộ

Không xóa hoặc thay thế:
- `.venv/` và `.venv-cuda/` trên máy của bạn.
- `data/traffic_evidence.db` hoặc database nghiệp vụ hiện có.
- Các file upload, kết quả, ảnh chứng cứ và dữ liệu huấn luyện riêng của bạn.

Ba checkpoint `models/yoloA/B/C/best.pt` trong ZIP là bản sao đã được hash kiểm tra; không cần chép lại nếu bạn đã giữ nguyên đúng các file có cùng hash.

## Lệnh kiểm thử duy nhất cần chạy trước tiên

Mở VS Code tại thư mục gốc sau khi giải nén (thư mục có `app.py`) và chạy trong Terminal CMD hoặc PowerShell:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Chỉ xem là full-suite PASS khi lệnh kết thúc với `OK` và không có `FAILED`, `ERROR` hoặc test bị bỏ qua ngoài dự kiến. Không xóa database/checkpoint để làm cho test đạt.

Nếu test fail, gửi nguyên log từ dòng đầu đến cuối. Không cần tự chỉnh code; hãy giữ bản ZIP và log để đối chiếu.

## Trạng thái kiểm thử đã có

Các test logic độc lập có thể chạy trong môi trường kiểm toán hiện tại đạt 40/40. Tuy nhiên, môi trường kiểm toán thiếu Flask/Werkzeug và Ultralytics nên chưa chạy được toàn bộ test Flask/model runtime. Báo cáo chính xác nằm trong `docs/CURRENT_PROJECT_AUDIT_20261119.md`.
