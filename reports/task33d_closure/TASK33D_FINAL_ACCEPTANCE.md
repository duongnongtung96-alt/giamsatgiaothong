# TASK 33D — FINAL DEMO SOURCE SELECTION & LIVE BROWSER ACCEPTANCE

**Ngày nghiệm thu:** 28/11/2026  
**Kiến trúc:** Hybrid YOLO11n + CBAM (Layer 17) gồm đầy đủ 4 mô hình `YOLO-A`, `YOLO-B`, `YOLO-C`, `YOLO-D`.  
**Trạng thái server trực tiếp:** `http://127.0.0.1:5000` đang chạy với bản vá Task 33C (`RUNTIME_TMP_DIR = D:\traffic_ai_tmp`).

---

## 1. Kết quả kiểm thử trình duyệt trực tiếp (`http://127.0.0.1:5000/admin#nhan-dien-ai`)

- **Trạng thái Browser Acceptance:** **`NOT VERIFIED (CHỜ ĐĂNG NHẬP ADMIN TRÊN CHROME)`**
- **Bằng chứng kiểm thử Chrome thực tế (subagent `9df39df3-b63b-4190-bd82-67c6c280fbc9`):**
  1. Khi mở và tải lại sạch (`ignoreCache: true`) trang `http://127.0.0.1:5000/admin#nhan-dien-ai`, Flask tự động chuyển hướng đúng cơ chế bảo mật sang `http://127.0.0.1:5000/?admin_login=required#nhan-dien-ai` (do server mới khởi động lại ở Task 33C sinh `secret_key` phiên mới).
  2. Hộp thoại **"Xác thực cán bộ nghiệp vụ"** hiển thị đầy đủ (`Tên tài khoản Admin`, `Mật khẩu`, `Đăng nhập Admin`). Tác tử trình duyệt không đoán mật khẩu và dừng đúng quy trình.
  3. **Tuyệt đối không dùng kết quả API để tuyên bố Browser Acceptance PASS.**

### Hướng dẫn kiểm tra thủ công trên trình duyệt thật (4 bước — ~60 giây)
1. Trên cửa sổ Chrome đang mở `http://127.0.0.1:5000/?admin_login=required#nhan-dien-ai`, nhập tài khoản & mật khẩu Admin của bạn và bấm **Đăng nhập Admin**.
2. Tại `/admin#nhan-dien-ai`, tải lên video **`datasets/test_videos/1795532625428_213613169602811173_4786259612591525823 - Copy.mp4`** (`428`) và bấm **Xử lý**; lặp lại với **`datasets/test_videos/1795532625398_213613169602811173_4786259612591525823.mp4`** (`398`).
3. Xác nhận đủ 9 hạng mục:
   - Upload HTTP `200`, **không còn lỗi** `"Lỗi hệ thống nội bộ khi xử lý yêu cầu"`.
   - Job tạo thành công, thanh tiến độ chạy đến `100%`.
   - Video đầu ra phát được ngay trên trình duyệt.
   - Bảng **Danh sách sự kiện vi phạm** hiển thị đúng `1` xe `Car` (`T1@0.446s` với `428`, `T5@2.505s` với `398`).
   - Cột **Chứng cứ** hiển thị đồng thời **ảnh crop phương tiện** và **ảnh crop biển số**.
   - Cột **Biển số** hiển thị `UNKNOWN` kèm chú thích `Biển nhỏ/mờ (chưa đủ rõ cho OCR)` (khớp 100% DB).
   - Chuyển sang tab **Hồ sơ vi phạm** xác nhận bản ghi đã lưu vào SQLite kèm đủ 4 ảnh chứng cứ.
4. *(Tùy chọn)* Sau khi đăng nhập Admin trên Chrome xong, chỉ cần báo lại để tác tử trình duyệt đang mở tiếp tục thao tác kiểm tra tự động ngay trên cùng tab đó.

---

## 2. Rà soát toàn bộ video nguồn trong workspace (Loại trùng theo SHA-256)

Quét toàn bộ thư mục dự án (`datasets/test_videos/`, `uploads/`, và toàn bộ cây thư mục trừ `.venv`, `results`, `reports`, `.codex_backups`) thu được **đúng 7 video nguồn duy nhất** (các tệp khác trong `uploads/` đều là bản sao trùng SHA-256).

### Bảng đánh giá kích thước pixel gốc biển số ô tô (trước resize) trên cả 7 video

| # | Video nguồn duy nhất (SHA-256 12 ký tự) | Độ phân giải / FPS | Vi phạm ô tô (`AUTO_CONFIRMED`) | Crop lớn nhất YOLO-C (pixel gốc) | Kiểm tra trực quan crop gốc | Đạt ngưỡng `>= 90×45 px` & rõ nét? | Ground Truth đọc được bằng mắt? |
|---:|---|---|---|---:|---|---|---|
| 1 | `1795532625388_...mp4` (`7D62273FF74B`) | `1280×720` / `27.4` | Không (`NEEDS_CONFIRMATION`) | `62×20 px` (`f0`, `0.00s`) | Biển thật nhưng mờ nhòe hoàn toàn | **KHÔNG** | Không |
| 2 | `1795532625398_...mp4` (`DEDCBEA9650C`) | `1280×720` / `27.9` | **Có (`1` car, `T5@2.505s`)** | `88×44 px` padded (`f48`, `~1.72s`) | Biển thật bên trong mờ nén H.264 nặng | **KHÔNG** | Không |
| 3 | `1795532625410_...mp4` (`3F32AA29DA01`) | `1280×720` / `28.7` | **Có (`1` car, `T2@2.437s`)** | `0` box trên biển thật | Biển trắng lóa sáng trên biển phụ `"TẬP LÁI"` | **KHÔNG** | Không |
| 4 | `1795532625420_...mp4` (`39ACF42DE816`) | `1280×720` / `26.9` | Không (`NEEDS_CONFIRMATION`) | `158×74 px` (`f18`, `conf=0.18`) | **False detection: thành thùng xe tải**, không phải biển số | **KHÔNG** | Không |
| 5 | `1795532625428_... - Copy.mp4` (`93671818C06F`) | `1280×720` / `29.1` | **Có (`1` car, `T1@0.446s`)** | `61×32 px` padded (`f66`, `~2.27s`) | Biển thật nhưng nhòe chuyển động hoàn toàn | **KHÔNG** | Không |
| 6 | `Download.mp4` (`21935937BA1F`) | `768×576` / `29.9` | Không (`NEEDS_CONFIRMATION`) | `122×123 px` (`f70`, `conf=0.50`) | **False detection: bánh & thành thùng xe tải**, không phải biển số | **KHÔNG** | Không |
| 7 | `Hàng loạt phương tiện vi phạm.mp4` (`F3FA7787385C`) | `908×510` / `30.0` | Không thuộc bộ 6 video chính thức | `78×46 px` padded (`f300`, `10.00s`); biển thật bên trong `~27×16 px` | Biển thật `~7–8 px/dòng`, dưới ngưỡng vật lý Tesseract | **KHÔNG** | Mờ/khó xác minh chắc chắn |

### Bằng chứng ảnh crop gốc đã kiểm tra trực quan
- `reports/task33d_closure/raw_crops/388_rank0_f0_raw62x20.png`
- `reports/task33d_closure/raw_crops/420_rank0_f18_raw158x74.png` (xác nhận là thành thùng xe tải)
- `reports/task33d_closure/raw_crops/Download_rank0_f70_raw122x123.png` (xác nhận là bánh & thùng xe tải)
- `reports/task33c_closure/crops/398_rank0_f48_88x44.png`
- `reports/task33c_closure/crops/428_rank0_f66_61x32.png`
- `reports/task33c_closure/crops/hang_loat_rank0_f300_78x46.png`

---

## 3. Kiểm tra YOLO-C trên nguồn chất lượng phù hợp

- Do **0/7 video** trong toàn bộ workspace đạt tiêu chí nguồn demo ô tô (`>= 90×45 px` pixel gốc sắc nét có ground truth đọc được), tuân thủ nghiêm chỉ thị Task 33D §3–4: **dừng ngay việc thử nghiệm/tối ưu OCR vô ích trên các crop thiếu thông tin pixel** và không tự bịa kết quả OCR.

---

## 4. Kết luận chính thức Task 33D

| Hạng mục | Kết luận trung thực |
|---|---|
| **Browser acceptance (`/admin#nhan-dien-ai`)** | **`NOT VERIFIED`** (Chrome mở trang thành công và chuyển hướng đúng tới hộp thoại đăng nhập Admin; chờ người dùng đăng nhập để kiểm chứng thao tác upload `428` & `398` trực tiếp) |
| **Video nguồn demo tốt nhất hiện có (cho luồng phát hiện vi phạm 4 mô hình)** | **`1795532625398_...mp4`** (`T5@2.505s`, `4/4` bằng chứng) và **`1795532625428_... - Copy.mp4`** (`T1@0.446s`, `4/4` bằng chứng) |
| **Frame & timecode có biển số ô tô rõ (`>= 90×45 px`)** | **KHÔNG TÌM THẤY** trong cả 7/7 video nguồn hiện có |
| **YOLO-C plate detection** | Hoạt động đúng event-gate (`398`: có crop, `428`: có crop, `410`: từ chối biển phụ `"TẬP LÁI"`) |
| **OCR exact match so với ground truth (trên video ô tô)** | **`0/3`** (`UNKNOWN`, `0% FAR` — không bịa biển số) |
| **Khả năng xác nhận vi phạm (4 mô hình YOLO-A/B/C/D)** | **PASS** (`3/6` `AUTO_CONFIRMED`, `3/6` fail-closed `NEEDS_CONFIRMATION`, `0` FP, `365/365` regression PASS) |
| **`ONE_COMPLETE_END_TO_END_DEMO` (video ô tô kèm Exact OCR)** | **`FAIL (THIẾU VIDEO NGUỒN ĐẦU VÀO ĐỦ ĐỘ PHÂN GIẢI)`** |

### Yêu cầu dữ liệu bổ sung chính xác để đạt `ONE_COMPLETE_END_TO_END_DEMO = PASS`
Chỉ cần bổ sung **01 video giao lộ thực tế** thỏa mãn 4 thông số tối thiểu:
1. Độ phân giải `>= 1080p` (`1920×1080`, bitrate đủ cao, không nén vỡ khối H.264).
2. Có thấy rõ **đèn tín hiệu ĐỎ**, **vạch dừng**, và **01 ô tô vượt qua vạch dừng khi đèn ĐỎ** trong ít nhất 10–15 khung hình liên tiếp.
3. Góc camera đủ gần sao cho **biển số gốc (trước resize) của ô tô vi phạm đạt `>= 90×45 px`** (chiều cao ký tự `>= 18–20 px/dòng`), rõ nét, không lóa sáng hoặc nhòe chuyển động.
4. Không cần chỉnh sửa lại kiến trúc Hybrid YOLO11n + CBAM 4 mô hình đang ổn định.
