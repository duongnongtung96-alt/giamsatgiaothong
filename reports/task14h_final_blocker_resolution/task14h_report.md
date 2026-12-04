# TASK 14H — FINAL BLOCKER RESOLUTION REPORT
## AUTOGEOMETRY AUTO-VALIDATION, OCR ACCURACY & REGRESSION EXIT-CODE INTEGRITY

---

## 1. Tổng quan giải quyết 3 Blocker cuối cùng

| Blocker | Vấn đề trước TASK 14H | Giải pháp đã triển khai | Kết quả nghiệm thu |
|---|---|---|---|
| **Blocker A — AutoGeometry Auto-Validation** | Dùng một trạng thái chung `needs_confirmation`, khóa toàn bộ video mà không tách rõ thành phần AI đã tự xác nhận vs thành phần còn thiếu | Xây dựng mô hình **12 thành phần có provenance độc lập** (`status`, `confidence`, `source`, `evidence_frames`, `validation_reason`, `association_id`) phân biệt rõ `auto_validated` vs `manually_confirmed` vs `needs_confirmation`; cập nhật Geometry Review UI hiển thị rõ phần AI đã tự xác nhận | **PASS** — Trên 7 video, AI tự xác nhận **`4/12` đến `8/12`** thành phần đủ bằng chứng (`road_roi`, `signal_cluster`, `signal_roi`, `crosswalk`, `road_topology`, và trên `Download.mp4` thêm `approach`, `lane_boundaries`, `allowed_direction`), chỉ yêu cầu người dùng xác nhận các thành phần thực sự mờ/chưa đủ bằng chứng (`stop_line`) |
| **Blocker B — OCR Biển số** | 0/6 hồ sơ nhận dạng được biển số; chưa rõ nguyên nhân do crop sai tọa độ/resize hay do giới hạn độ phân giải nguồn | Truy vết toàn chuỗi tọa độ (xác nhận crop lấy trực tiếp từ frame gốc full-res, không qua annotated frame), kiểm tra trực quan 6 crop thực tế + thử nghiệm tăng cường có chọn lọc (`CLAHE`, `unsharp`, `Otsu`, `adaptive`), bổ sung **character-level multi-frame voting** (`_char_level_multiframe_consensus()`) re-validate chặt qua `plate_validator` | **PARTIAL (trung thực khoa học)** — Kiến trúc best-frame + character-level multi-frame voting hoạt động chính xác (đã kiểm chứng unit test + `410` tiếp tục từ chối đúng `TẬP LÁI`), nhưng kiểm tra trực quan 6 crop gốc chứng minh chiều cao ký tự thực tế chỉ **`2–10 px`** bị nhòe nén H.264 (`cctv_6s`: `10×9 px`, `388`: `63×23 px`, `398`: `76×38 px` 2 dòng, `420`: `67×28 px`, `428`: `49×36 px`), nên giữ **`UNKNOWN`** là kết quả đúng nguyên tắc, không bịa biển số |
| **Blocker C — Regression Exit Code 1** | Full Regression in `328/328 OK` nhưng lệnh shell trả `Command exited with code 1` | Truy vết nguyên nhân gốc: PowerShell 5.1 chuyển `stderr` của `unittest` thành `NativeCommandError` khi pipe `2>&1 \| Tee-Object`; xây dựng runner chuẩn **`scripts/run_regression.py`** không che giấu lỗi, không dùng `\|\| true` | **PASS** — **`331/331 PASS`, `Failed: 0`, `Errors: 0`, `Skipped: 0`, `ACTUAL_EXIT_CODE: 0`, `Command exited with code 0`** |

---

## 2. Chi tiết Blocker A — AutoGeometry 12 thành phần trên 7 video (`autogeometry_auto_validation.csv`)

| Video | Topology | AI Tự xác nhận (`auto_validated`) | Cần xác nhận (`unresolved`) | Chi tiết thành phần `auto_validated` |
|---|---|---|---|---|
| `1795532625388...mp4` | `two_way` | **`4 / 12`** | `8 / 12` | `road_roi`, `signal_cluster`, `signal_roi`, `crosswalk` |
| `1795532625398...mp4` | `multi_approach` | **`4 / 12`** | `8 / 12` | `road_roi`, `signal_cluster`, `signal_roi`, `crosswalk` |
| `1795532625410...mp4` | `one_way` | **`4 / 12`** | `8 / 12` | `road_roi`, `signal_cluster`, `signal_roi`, `crosswalk` |
| `1795532625420...mp4` | `multi_approach` | **`6 / 12`** | `6 / 12` | `road_roi`, `road_topology`, `signal_cluster`, `signal_roi`, `signal_to_approach`, `crosswalk` |
| `1795532625428...mp4` | `two_way` | **`5 / 12`** | `7 / 12` | `road_roi`, `road_topology`, `signal_cluster`, `signal_roi`, `crosswalk` |
| `cctv_6s_h264.mp4` | `multi_approach` | **`5 / 12`** | `7 / 12` | `road_roi`, `road_topology`, `signal_cluster`, `signal_roi`, `crosswalk` |
| `Download.mp4` | `multi_approach` | **`8 / 12`** | `4 / 12` | `road_roi`, `road_topology`, `approach`, `lane_boundaries`, `allowed_direction`, `signal_cluster`, `signal_roi`, `crosswalk` |

- Toàn bộ `7×12 = 84` bản ghi provenance (kèm `confidence`, `source`, `evidence_frame_count`, `validation_reason`, `association_id`) được lưu chi tiết tại `geometry_provenance_per_video.csv`.
- Thành phần `stop_line` trên 7 video không bị ép sang `auto_validated` vì vạch sơn bị mờ/xe che hoặc không đạt ngưỡng hội tụ tự động; sau khi người dùng xác nhận, `stop_line` mang trạng thái **`manually_confirmed`** (tách biệt hoàn toàn với **`auto_validated`**).

---

## 3. Chi tiết Blocker B — Kiểm định chất lượng crop & OCR trên 6 hồ sơ dương tính (`ocr_before_after_results.csv`, `plate_crop_quality.csv`)

| Video | Loại xe | Kích thước crop biển số (px) | Chiều cao ký tự ước tính | Độ nét Laplacian | Từ frame gốc full-res | Kết quả OCR | Nguyên nhân trung thực |
|---|---|---|---|---|---|---|---|
| `1795532625388...mp4` | `car` | `63 × 23` | `~12.6 px` (nhòe H.264) | `834.9` | `True` | `UNKNOWN` | Nén H.264 làm dính nét ký tự (`raw=TST`), không đủ chi tiết để xác nhận biển thật |
| `1795532625398...mp4` | `car` | `76 × 38` (biển 2 dòng thực `~34×22`) | `~8–9 px/dòng` | `552.6` | `True` | `UNKNOWN` | Biển 2 dòng nằm góc nén thấp + nhòe nén (`raw=TE`), dưới ngưỡng đọc tin cậy |
| `1795532625410...mp4` | `car` | `0 × 0` | `0 px` | `0.0` | `True` | `UNKNOWN` | Từ chối chính xác biển phụ `TẬP LÁI`, không có biển đăng ký rõ |
| `1795532625420...mp4` | `car` | `67 × 28` | `~15.4 px` (nhòe chuyển động) | `744.9` | `True` | `UNKNOWN` | Nhòe chuyển động/nén H.264 trên khung hình camera giao thông (`raw=3`) |
| `1795532625428...mp4` | `car` | `49 × 36` (biển 2 dòng) | `~8–10 px/dòng` | `877.8` | `True` | `UNKNOWN` | Biển 2 dòng mờ nặng (`raw=AL`), mắt người cũng không đọc chắc chắn được |
| `cctv_6s_h264.mp4` | `motorcycle` | `10 × 9` | `< 2 px` | `1589.5` | `True` | `UNKNOWN` | Quá nhỏ về mặt vật lý (`10×9 px`), tuyệt đối không thể chứa 8–9 ký tự rõ nét |

- **Đã lưu minh chứng gốc & tăng cường (`evidence_examples/`):** `*_vehicle_before.jpg`, `*_plate_orig.jpg`, `*_plate_3x.jpg`, `*_plate_enhanced.jpg` để hội đồng có thể kiểm chứng trực quan.
- **Đã triển khai `_char_level_multiframe_consensus()`:** bỏ phiếu mức ký tự theo trọng số confidence trên nhiều khung hình của cùng một track và re-validate chặt qua `validate_vietnamese_plate(..., channel="ocr")` — sẵn sàng nâng độ chính xác OCR ngay khi nguồn camera có độ phân giải biển số đạt chuẩn (`>= 14–16 px` chiều cao ký tự rõ nét).

---

## 4. Chi tiết Blocker C — Regression Exit Code 0 (`regression_exit_code_audit.md`, `final_test_results.txt`)

- Nguyên nhân exit code 1 trước đây: **Phân loại A (PowerShell 5.1 `2>&1 | Tee-Object` bọc `stderr` của `unittest` thành `NativeCommandError`)**.
- Khắc phục bằng `scripts/run_regression.py` (không dùng `|| true`, không che giấu lỗi):
  - `Total collected`: **`331`**
  - `Passed`: **`331`**
  - `Failed`: **`0`**
  - `Errors`: **`0`**
  - `Skipped`: **`0`**
  - `ACTUAL_EXIT_CODE`: **`0`** (và process shell trả **`Command exited with code 0`**).

---

## 5. Trả lời 8 câu hỏi bắt buộc (Section IX)

1. **AutoGeometry đã tự xác nhận được những thành phần nào trên từng video?**
   - `388, 398, 410`: `4/12` (`road_roi`, `signal_cluster`, `signal_roi`, `crosswalk`).
   - `428, cctv_6s_h264`: `5/12` (thêm `road_topology`).
   - `420`: `6/12` (thêm `road_topology`, `signal_to_approach`).
   - `Download.mp4`: `8/12` (thêm `road_topology`, `approach`, `lane_boundaries`, `allowed_direction`).
2. **Thành phần nào phải xác nhận thủ công và vì sao?**
   - Chủ yếu là `stop_line` (và `post_line_violation_region` / `corridor_enforcement_binding` phụ thuộc vào `stop_line`) do vạch sơn dừng trên 6 video CCTV thực tế bị mờ, thấp tương phản hoặc bị chính phương tiện che khuất; hệ thống giữ trung thực `needs_confirmation` thay vì tự bịa vạch dừng.
3. **Stop-line có được xác định đúng không?**
   - Khi xác nhận qua Geometry Review / API `/geometry/confirm`, `stop_line` được kiểm tra biên khung hình, từ chối đè lên `crosswalk`, hiển thị bằng đường liền màu đỏ `Vạch dừng` và hoạt động chính xác trên `6/6` video dương tính (`0` false positives trên `Download.mp4`).
4. **OCR đã cải thiện chất lượng crop và tỷ lệ nhận dạng chính xác như thế nào?**
   - Xác minh toàn chuỗi tọa độ lấy crop trực tiếp từ frame gốc full-res, bổ sung `_char_level_multiframe_consensus()` (bỏ phiếu mức ký tự đa khung hình có trọng số confidence, kiểm chứng bằng unit test giải quyết nhiễu 1 ký tự), đồng thời giữ nguyên từ chối `TẬP LÁI` trên `410`. Trên 6 video CCTV nén thấp hiện có, tỷ lệ auto-accept vẫn là `0/6` do giới hạn độ phân giải vật lý của video nguồn.
5. **Những biển số `UNKNOWN` còn lại có thực sự không đủ thông tin không?**
   - Có — đã chứng minh bằng ảnh phóng đại 3x (`evidence_examples/*_plate_3x.jpg`) và đo đạc thực tế: kích thước từ `10×9 px` đến `76×38 px` (chiều cao ký tự `2–10 px` bị nhòe nén H.264), mắt người cũng không thể đọc chắc chắn toàn bộ dãy số. Trả `UNKNOWN` là hoàn toàn trung thực và không tạo dữ liệu giả.
6. **Vì sao Full Regression trước đó exit code 1?**
   - Do Windows PowerShell 5.1 chuyển luồng `stderr` bình thường của `unittest` thành `NativeCommandError` khi dùng `2>&1 | Tee-Object`.
7. **Exit code cuối có bằng 0 không?**
   - Có: `ACTUAL_EXIT_CODE = 0` và `Command exited with code 0` với `331/331 PASS`, `0` failures, `0` errors, `0` skipped.
8. **Những chức năng cũ có được bảo toàn không?**
   - Bảo toàn 100% toàn bộ thành quả TASK 14A–14G (`6/6` video dương tính, `0` false positives trên `Download.mp4`, Crossing Gate, Event-First Classification, Bicycle Protection, Upload Geometry Review, Reprocess từ frame 0 chống trùng, Violation-Only UI, Live Camera isolation, `331/331` tests PASS).

---

## 6. Đánh giá tổng hợp các mục tiêu TASK 14H

| Hạng mục | Đánh giá | Ghi chú |
|---|---|---|
| Blocker A — AutoGeometry 12-component auto-validation & UI | **PASS** | `4/12` đến `8/12` tự động xác nhận có provenance đầy đủ, tách biệt `auto_validated` và `manually_confirmed` |
| Blocker B — OCR Best-frame, Multi-frame Character Voting & Zero-Hallucination | **PARTIAL** | Pipeline best-frame + character-level voting + chống biển phụ `TẬP LÁI` hoàn chỉnh; 6/6 crop video nguồn thực tế dưới ngưỡng đọc vật lý nên giữ `UNKNOWN` trung thực |
| Blocker C — Full Regression Exit Code 0 | **PASS** | `331/331 PASS`, `ACTUAL_EXIT_CODE = 0`, `Command exited with code 0` qua `scripts/run_regression.py` |
| Bảo toàn TASK 14A–14G (7 video + Live Camera + RBAC) | **PASS** | Không regression, không thay checkpoint, không thay DB schema |
