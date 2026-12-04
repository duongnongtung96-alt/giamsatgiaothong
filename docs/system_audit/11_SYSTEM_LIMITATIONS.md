# 11 – SYSTEM LIMITATIONS & ACTUAL CAPABILITIES

Đánh giá khách quan, không phóng đại năng lực hệ thống dựa trên bằng chứng thực tế từ mã nguồn và thực nghiệm.

---

## 1. Phân loại mức độ hoàn thiện chức năng

| Mức độ | Danh sách chức năng thực tế |
|---|---|
| **Hoàn thiện (`VERIFIED`)** | 4 mô hình Hybrid YOLO11n + CBAM (Layer 17); Pipeline upload phân tích video/ảnh; AutoGeometry cho video upload (YOLO-D ưu tiên + OpenCV Hough fallback); ByteTrack + VehicleTrackLedger; CrossingGate + ViolationEngine chống phạt nhầm/chống lặp; Phân biệt đèn đỏ tròn + mũi tên xanh rẽ phải; Tối ưu đèn ngang xoay 90° CW (C3); Kích hoạt YOLO-C + Tesseract OCR có điều kiện khi xác nhận vi phạm; Tra cứu biển số công khai & Admin (có RBAC); Lưu bằng chứng 4 ảnh nguyên tử; Xuất biên bản dự thảo PDF; Tách biệt phân tích AI (không ghi DB) với Live Camera (ghi DB). |
| **Hoàn thiện một phần (`PARTIAL`)** | OCR biển số phụ thuộc mạnh vào độ nét/độ phân giải video (đạt `12H-019.21` trên clip HD `1572×1080`, trả `UNKNOWN` trên 4 clip CCTV xa/mờ); phân loại loại xe có thể bị hạn chế ở góc khuất/xe xa; bộ test `378` bài có 3 test bị `SKIP` khi dọn ảnh chẩn đoán trong `uploads/`. |
| **Phụ thuộc cấu hình / môi trường (`CONFIGURATION_DEPENDENT`)** | Suy luận GPU CUDA (máy hiện tại chạy CPU); Live Camera RTSP thực địa 24/7 (chưa kiểm thử dài hạn với IP camera giao thông thật); Binary `tesseract.exe` phải cài riêng trên OS; Biến môi trường `TRAFFIC_AI_SECRET_KEY` (nếu không đặt sẽ tạo khóa ngẫu nhiên mỗi lần khởi động làm đăng xuất phiên Admin). |
| **Chưa triển khai (`NOT_IMPLEMENTED`)** | Thanh toán nộp phạt trực tuyến (`#payButton` bị khóa); Cổng gửi phản hồi/kháng nghị trực tuyến (`#feedbackButton` chỉ hiện thông báo); Hỗ trợ nhiều người dùng công dân có tài khoản đăng nhập riêng; Quản lý nhiều luồng RTSP chạy song song đồng thời (hiện dùng biến toàn cục `LIVE_CAMERA_STREAM` đơn luồng tại `app.py:L7267`); Cấu hình container/production (`Dockerfile`, `gunicorn`, `wrangler.toml`). |

---

## 2. Giới hạn kỹ thuật & môi trường đã quan sát thực tế

1. **Hiệu năng CPU vs GPU & FPS:**
   - Trên môi trường kiểm toán hiện tại (`device=cpu`, 4 model 6.50–9.79 GFLOPs), thời gian xử lý video `11.98s` (`358` frames, `1572×1080`) mất **`~87.8 giây`** (~4.1 FPS, chậm hơn realtime ~7.3×). Để giám sát RTSP realtime ổn định 15–30 FPS, **bắt buộc có GPU CUDA** (và triển khai hàng đợi bất đồng bộ thay cho `INFERENCE_LOCK` đơn luồng).
2. **Độ phân giải camera & Độ rõ biển số (OCR):**
   - Tesseract OCR chỉ cho kết quả chính xác khi ảnh crop biển số đủ độ phân giải và độ tương phản (như `12H`: crop `20×63 px` sau phóng to + temporal median đọc được `12H-019.21`). Trên camera giám sát xa/nén mạnh (`388`, `398`, `410`, `428`), ký tự nhòe hoặc bị chữ phụ trên xe (`"TẬP LÁI"`) gây nhiễu; hệ thống chủ động trả `UNKNOWN` để đảm bảo không gán sai biển số.
3. **Ánh sáng, chói đèn & che khuất đèn tín hiệu (`Traffic light occlusion`):**
   - Đèn giao thông bị che khuất tạm thời quá `max_hold_frames=4` (~0.13s ở 30 FPS) sẽ chuyển `SignalStateSmoother` về `unknown`, dẫn đến bỏ qua vi phạm xảy ra đúng lúc đó (đánh đổi an toàn theo nguyên tắc fail-closed).
   - Hiện tượng chói sáng ban đêm hoặc biển báo phản quang tròn đỏ có thể gây nhầm lẫn cho YOLO-B (đã ghi nhận trực tiếp ở bản YOLO-B 35K trên clip `12H` và khắc phục bằng rollback về bản V2 + lọc `is_luminous_traffic_light`).
4. **Phụ thuộc góc camera & Stop-line geometry:**
   - YOLO-D chỉ phát hiện tốt vạch dừng sơn rõ nét không bị xe che khuất (`388`, `428`, `12H`); ở các góc camera bị mờ vạch (`398`, `410`), hệ thống phụ thuộc vào fallback OpenCV Hough và nhánh `background_paint_sparse_approach` (chỉ tự xác nhận được khi có xe vi phạm đi từ vùng dưới lên với `dy <= -0.08`). Với ngã tư 4 chiều phức tạp không có hướng chủ đạo rõ ràng, AutoGeometry sẽ trả về `NEEDS_CONFIRMATION` và yêu cầu xác nhận hình học thủ công.
5. **Mất tracking (`Tracking loss`):**
   - Nếu ByteTrack mất dấu xe quá `max_missing_frames=30` (hoặc khoảng trống vượt quá `1.0` giây trong `ViolationEngine`, `20` frame trong `CrossingGate`), lịch sử trước vạch bị xóa để tránh suy diễn sai — do đó xe bị xe tải lớn che khuất hoàn toàn đúng lúc vượt vạch có thể bị bỏ sót.
6. **Mã hóa video đầu ra trên Windows:**
   - Thiếu thư viện `openh264-2.5.0-win64.dll` nên OpenCV báo lỗi `libopenh264` trước khi fallback sang codec khác/FFmpeg (vẫn xuất được MP4 phát trên trình duyệt nhưng có log lỗi codec).
7. **Khả năng triển khai Cloudflare:**
   - Do sử dụng PyTorch, Ultralytics, OpenCV, Tesseract và SQLite nội bộ, backend **không chạy trực tiếp được trên Cloudflare Workers/Pages** mà cần máy chủ Python/GPU kết hợp Cloudflare Tunnel hoặc tách Frontend Pages + R2 + VPS GPU.
