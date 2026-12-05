# BÁO CÁO MIGRATE BẰNG CHỨNG CŨ LÊN MODAL VOLUME (`MODAL_LEGACY_EVIDENCE_MIGRATION.md`)

- **Modal Volume đích:** `traffic-ai-staging-data`
- **Cấu trúc đường dẫn:**
  - `OUTPUT_DIR = /mnt/traffic-ai-data/web_outputs` (có symlink `/web_outputs/evidence -> /evidence`)
  - `UPLOAD_DIR = /mnt/traffic-ai-data/uploads`
- **Ngày thực hiện:** `2026-12-05`
- **Cam kết an toàn:** Không ghi đè `/database/traffic_evidence.db`, không xóa/sửa/xác minh hồ sơ nào, không đổi tên file, không tạo ảnh/video giả, không sửa `app.py`/`source/`/`templates/`/logic AI, không dừng backend local, không commit/push.

---

## 1. Tổng hợp Manifest & Kết quả Migrate cho toàn bộ 6 hồ sơ

### Hồ sơ `#1` (`plate: 30-H89234`, `status: pending`)
| Loại media | Đường dẫn DB | Local | Modal sau migrate | Trạng thái |
|---|---|---|---|---|
| Tất cả media (`evidence`, `vehicle_crop`, `plate_crop`, `source`, `result`) | `NULL` (hồ sơ mẫu cũ không có file đính kèm) | Không có | Không có | **N/A (Không có tham chiếu)** |

### Hồ sơ `#82` (`plate: 12H-019.21`, `status: pending`)
| Loại media | File | Local (OpenCV) | Modal Volume Path | Trạng thái |
|---|---|---|---|---|
| Ảnh chú thích (`evidence_path`) | `CAM-01_journey_2_frame_182_b1b1b9ec.jpg` (`356,272 B`) | `cv2_ok=True` (`1080×1572`) | `/evidence/ca426cd51aba49d897e82c0d8c9e69eb/CAM-01_journey_2_frame_182_b1b1b9ec.jpg` | **PASS** |
| Vehicle crop (`vehicle_crop_path`) | `CAM-01_journey_2_frame_182_b1b1b9ec_vehicle.jpg` (`22,049 B`) | `cv2_ok=True` (`254×239`) | `/evidence/ca426cd51aba49d897e82c0d8c9e69eb/CAM-01_journey_2_frame_182_b1b1b9ec_vehicle.jpg` | **PASS** |
| Plate crop (`plate_crop_path`) | `CAM-01_journey_2_frame_182_b1b1b9ec_plate.jpg` (`2,668 B`) | `cv2_ok=True` (`40×87`) | `/evidence/ca426cd51aba49d897e82c0d8c9e69eb/CAM-01_journey_2_frame_182_b1b1b9ec_plate.jpg` | **PASS** |
| Ảnh gốc (`original_frame`) | `original_frame_000182_track_2.jpg` (`334,944 B`) | `cv2_ok=True` (`1080×1572`) | `/evidence/ca426cd51aba49d897e82c0d8c9e69eb/original_frame_000182_track_2.jpg` | **PASS** |
| Video nguồn (`source_path`) | `da46967760aa4f95be5c7c85bf169eea_Clip-12H-019.21-Vuot.mp4` | `cv2_ok=True` (`358 frames`) | `/uploads/da46967760aa4f95be5c7c85bf169eea_Clip-12H-019.21-Vuot.mp4` | **PASS** |
| Video kết quả (`result_path`) | `da46967760aa4f95be5c7c85bf169eea_Clip-12H-019.21-Vuot_result.mp4` | Không tồn tại | Không tạo giả | **MISSING (Không có ở cả local & Modal)** |

### Hồ sơ `#83` (`plate: UNKNOWN`, `status: pending`)
| Loại media | File | Local (OpenCV) | Modal Volume Path | Trạng thái |
|---|---|---|---|---|
| Ảnh chú thích (`evidence_path`) | `CAM-01_journey_2_frame_16_c10a926e.jpg` (`190,881 B`) | `cv2_ok=True` (`720×1280`) | `/evidence/bc92788fc6d44ddbabc44a2985b5654f/CAM-01_journey_2_frame_16_c10a926e.jpg` | **PASS** |
| Vehicle crop (`vehicle_crop_path`) | `CAM-01_journey_2_frame_16_c10a926e_vehicle.jpg` (`14,266 B`) | `cv2_ok=True` (`206×227`) | `/evidence/bc92788fc6d44ddbabc44a2985b5654f/CAM-01_journey_2_frame_16_c10a926e_vehicle.jpg` | **PASS** |
| Plate crop (`plate_crop_path`) | `CAM-01_journey_2_frame_16_c10a926e_plate.jpg` (`1,236 B`) | `cv2_ok=True` (`22×63`) | `/evidence/bc92788fc6d44ddbabc44a2985b5654f/CAM-01_journey_2_frame_16_c10a926e_plate.jpg` | **PASS** |
| Ảnh gốc (`original_frame`) | `original_frame_000016_track_1.jpg` (`173,740 B`) | `cv2_ok=True` (`720×1280`) | `/evidence/bc92788fc6d44ddbabc44a2985b5654f/original_frame_000016_track_1.jpg` | **PASS** |
| Video nguồn (`source_path`) | `8349d05382374263963d426fb846f9fb_1795532625388_213613169602811173_4786259612591525823.mp4` | `cv2_ok=True` (`119 frames`) | `/uploads/8349d05382374263963d426fb846f9fb_1795532625388_213613169602811173_4786259612591525823.mp4` | **PASS** |
| Video kết quả (`result_path`) | `8349d05382374263963d426fb846f9fb_..._result.mp4` | Không tồn tại | Không tạo giả | **MISSING (Không có ở cả local & Modal)** |

### Hồ sơ `#84` (`plate: UNKNOWN`, `status: pending`)
| Loại media | File | Local (OpenCV) | Modal Volume Path | Trạng thái |
|---|---|---|---|---|
| Ảnh chú thích (`evidence_path`) | `CAM-01_journey_3_frame_70_9bc6abe3.jpg` (`209,397 B`) | `cv2_ok=True` (`720×1280`) | `/evidence/9095254ec6a942d7b76c673bf1a1fa32/CAM-01_journey_3_frame_70_9bc6abe3.jpg` | **PASS** |
| Vehicle crop (`vehicle_crop_path`) | `CAM-01_journey_3_frame_70_9bc6abe3_vehicle.jpg` (`17,014 B`) | `cv2_ok=True` (`211×269`) | `/evidence/9095254ec6a942d7b76c673bf1a1fa32/CAM-01_journey_3_frame_70_9bc6abe3_vehicle.jpg` | **PASS** |
| Plate crop (`plate_crop_path`) | `CAM-01_journey_3_frame_70_9bc6abe3_plate.jpg` (`1,590 B`) | `cv2_ok=True` (`35×68`) | `/evidence/9095254ec6a942d7b76c673bf1a1fa32/CAM-01_journey_3_frame_70_9bc6abe3_plate.jpg` | **PASS** |
| Ảnh gốc (`original_frame`) | `original_frame_000070_track_5.jpg` (`192,735 B`) | `cv2_ok=True` (`720×1280`) | `/evidence/9095254ec6a942d7b76c673bf1a1fa32/original_frame_000070_track_5.jpg` | **PASS** |
| Video nguồn (`source_path`) | `575688232998419b8c47089b5817c709_1795532625398_213613169602811173_4786259612591525823.mp4` | `cv2_ok=True` (`146 frames`) | `/uploads/575688232998419b8c47089b5817c709_1795532625398_213613169602811173_4786259612591525823.mp4` | **PASS** |
| Video kết quả (`result_path`) | `575688232998419b8c47089b5817c709_..._result.mp4` | Không tồn tại | Không tạo giả | **MISSING (Không có ở cả local & Modal)** |

### Hồ sơ `#85` (`plate: UNKNOWN`, `status: pending`)
| Loại media | File | Local (OpenCV) | Modal Volume Path | Trạng thái |
|---|---|---|---|---|
| Ảnh chú thích (`evidence_path`) | `CAM-01_journey_1_frame_73_d7ee9fd2.jpg` (`193,472 B`) | `cv2_ok=True` (`720×1280`) | `/evidence/cd333b74b4894e5d883514f1d7f88df5/CAM-01_journey_1_frame_73_d7ee9fd2.jpg` | **PASS** |
| Vehicle crop (`vehicle_crop_path`) | `CAM-01_journey_1_frame_73_d7ee9fd2_vehicle.jpg` (`13,874 B`) | `cv2_ok=True` (`216×201`) | `/evidence/cd333b74b4894e5d883514f1d7f88df5/CAM-01_journey_1_frame_73_d7ee9fd2_vehicle.jpg` | **PASS** |
| Ảnh gốc (`original_frame`) | `original_frame_000073_track_2.jpg` (`177,638 B`) | `cv2_ok=True` (`720×1280`) | `/evidence/cd333b74b4894e5d883514f1d7f88df5/original_frame_000073_track_2.jpg` | **PASS** |
| Plate crop (`plate_crop_path`) | `NULL` (hồ sơ gốc không có plate crop) | Không có | Không tạo giả | **MISSING (Không có từ đầu)** |
| Video nguồn (`source_path`) | `198818e369594692b9cf8e93eac6df61_1795532625410_213613169602811173_4786259612591525823.mp4` | `cv2_ok=True` (`133 frames`) | `/uploads/198818e369594692b9cf8e93eac6df61_1795532625410_213613169602811173_4786259612591525823.mp4` | **PASS** |
| Video kết quả (`result_path`) | `198818e369594692b9cf8e93eac6df61_..._result.mp4` | Không tồn tại | Không tạo giả | **MISSING (Không có ở cả local & Modal)** |

### Hồ sơ `#86` (`plate: UNKNOWN`, `status: verified`)
| Loại media | File | Local (OpenCV) | Modal Volume Path | Trạng thái |
|---|---|---|---|---|
| Ảnh chú thích (`evidence_path`) | `CAM-01_journey_1_frame_13_0e5654fa.jpg` (`166,955 B`) | `cv2_ok=True` (`720×1280`) | `/evidence/49c25c9e82f44ed8b75076a5c92d7657/CAM-01_journey_1_frame_13_0e5654fa.jpg` | **PASS** |
| Vehicle crop (`vehicle_crop_path`) | `CAM-01_journey_1_frame_13_0e5654fa_vehicle.jpg` (`12,158 B`) | `cv2_ok=True` (`205×212`) | `/evidence/49c25c9e82f44ed8b75076a5c92d7657/CAM-01_journey_1_frame_13_0e5654fa_vehicle.jpg` | **PASS** |
| Plate crop (`plate_crop_path`) | `CAM-01_journey_1_frame_13_0e5654fa_plate.jpg` (`1,477 B`) | `cv2_ok=True` (`37×50`) | `/evidence/49c25c9e82f44ed8b75076a5c92d7657/CAM-01_journey_1_frame_13_0e5654fa_plate.jpg` | **PASS** |
| Ảnh gốc (`original_frame`) | `original_frame_000013_track_2.jpg` (`149,731 B`) | `cv2_ok=True` (`720×1280`) | `/evidence/49c25c9e82f44ed8b75076a5c92d7657/original_frame_000013_track_2.jpg` | **PASS** |
| Video nguồn (`source_path`) | `1d4faf8e03384d8599998e0a9cb4bce7_1795532625428_213613169602811173_4786259612591525823 - Copy.mp4` | `cv2_ok=True` (`104 frames`) | `/uploads/1d4faf8e03384d8599998e0a9cb4bce7_1795532625428_213613169602811173_4786259612591525823 - Copy.mp4` | **PASS** |
| Video kết quả (`result_path`) | `1d4faf8e03384d8599998e0a9cb4bce7_..._result.mp4` | Không tồn tại | Không tạo giả | **MISSING (Không có ở cả local & Modal)** |

---

## 2. Kết quả kiểm tra xác minh (Verify)
- **Tổng số file đã migrate thành công lên Modal Volume `traffic-ai-staging-data`:** **`19/19` ảnh JPG bằng chứng** (`5` thư mục dưới `/evidence/`) + **`5/5` video nguồn MP4** (dưới `/uploads/`).
- **Kiểm tra giải mã OpenCV (`cv2.imread` & `cv2.VideoCapture`):** **`19/19` ảnh PASS**, **`5/5` video PASS**.
- **Kiểm tra Modal Volume listing (`modal volume ls`):** Xác nhận đầy đủ 3 file của `#85` dưới `/evidence/cd333b74b4894e5d883514f1d7f88df5/` và đủ 5 video nguồn dưới `/uploads/`.
- **Kiểm tra live HTTP qua Modal & Cloudflare Pages:**
  - `GET https://giamsatgiaothong.pages.dev/api/health` → **`HTTP 200`** (`187 B`, khớp trực tiếp Modal).
  - `GET /api/admin/violations/85/evidence` và `GET /results/evidence/...` với phiên Guest không đăng nhập → **`HTTP 403`** (bảo toàn đúng phân quyền Admin; phiên kiểm thử không lưu mật khẩu Admin nên cần mở lại chi tiết hồ sơ `#85` trong trình duyệt đã đăng nhập Admin để xác nhận hiển thị UI).
- **Lưu ý Volume reload trên Modal:** Container Modal gọi `data_volume.reload()` khi khởi động và tự scaledown sau `60s` idle (`scaledown_window=60`). Nếu container đang ấm trước thời điểm upload, hãy chờ ~60s không có request (hoặc tải lại sau khi container khởi động lại) để Modal nạp các file vừa đẩy lên Volume.
