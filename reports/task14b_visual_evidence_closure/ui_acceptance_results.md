# TASK 14B — UI & RBAC ACCEPTANCE RESULTS

## 1. Trang danh sách kết quả vi phạm (`#adminEvents` trong `templates/index.html`)
- **Trạng thái:** **PASS**
- **Kiểm chứng:**
  - Mỗi dòng hồ sơ hiển thị đầy đủ: **Ảnh chứng cứ đại diện** (`.evidence-thumb` tải trực tiếp từ `evidence_path` hoặc `vehicle_crop_path`, bấm vào để mở chi tiết), **Mã vi phạm & thời gian**, **Hành vi: Vượt đèn đỏ**, **Biển số**, **Loại phương tiện**, **Trạng thái xác minh**, liên kết mở nhanh từng tệp chứng cứ và các nút **Chi tiết / Xác minh / Bác bỏ / Xóa**.
  - Không chỉ hiển thị dạng text thuần.

## 2. Modal chi tiết hồ sơ vi phạm (`#violationDetailBody`, `openViolationDetailModal`)
- **Trạng thái:** **PASS**
- **Kiểm chứng:**
  - Gọi trực tiếp `GET /api/admin/violations/<id>` để lấy dữ liệu thật từ DB (tồn tại bền vững sau khi reload server).
  - Hiển thị đủ bộ 4 thẻ ảnh chứng cứ thật (`Ảnh toàn cảnh gốc (Original Frame)`, `Ảnh đã chú thích (Annotated Frame)`, `Ảnh crop phương tiện (Vehicle Crop)`, `Ảnh crop biển số (Plate Crop)`), kèm thẻ **`Video bằng chứng`** (`<video controls>`), thông tin OCR + độ tin cậy, trạng thái xác minh, frame/timestamp, trạng thái đèn lúc vượt vạch và `corridor_id` / `track_id`.
  - Hỗ trợ `evidenceUrl()` ánh xạ cả đường dẫn `evidence/...` và tên tệp video kết quả `.mp4` sang `/results/...`.

## 3. Trang Nhận diện AI (`#analysis`)
- **Trạng thái:** **PASS**
- **Kiểm chứng:**
  - Giữ nguyên bố cục 2 khung video đối xứng `.media-grid` (`#inputScreen` và `#outputScreen`) cùng `aspect-ratio: 16/9`, đồng bộ phát/tạm dừng/tua qua `bindPlaybackSync()`.
  - Video đầu ra hiển thị đúng vạch dừng đỏ, vùng vi phạm sau vạch, bounding box đỏ + nhãn `Vượt đèn đỏ` + `Loại: <Type>` + inset crop biển số kèm OCR khi có vi phạm hợp lệ; không hiện các nhãn debug gây rối ở chế độ người dùng thông thường.

## 4. Phân quyền Admin và Customer (`TC20`)
- **Trạng thái:** **PASS**
- **Kiểm chứng (qua `tests/test_admin_features.py` + `tests/test_task14b_visual_evidence_ui.py`):**
  - Khách/Customer nhận `HTTP 403` khi gọi `/api/admin/violations`, `/api/admin/violations/<id>`, `/api/admin/violations/<id>/evidence`, `/api/camera-zones`, `/api/live-camera/*`, hoặc truy cập đường dẫn bằng chứng nội bộ `/results/evidence/...`.
  - Chỉ Admin đã xác thực mới xem/cấu hình vùng Live Camera, xác minh/bác bỏ/xóa hồ sơ và xem trang chi tiết bằng chứng nội bộ.
  - Khách công khai vẫn tra cứu biển số hợp lệ và phân tích thử video ở chế độ `analysis` (bị ép `persist_events=False`, không ghi DB).
