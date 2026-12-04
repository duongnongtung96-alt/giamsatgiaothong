# FINAL HOTFIX — AUTOMATIC UPLOAD GEOMETRY TO VERIFIED RED-LIGHT EVENT

**Ngày hoàn thành:** 26/11/2026  
**Phạm vi:** Khép kín hoàn toàn luồng **Public Auto Upload** (KHÔNG dùng Geometry Review, KHÔNG gọi Confirm API, KHÔNG hardcode tọa độ theo từng video).

---

## 1. Đối chiếu AutoGeometry (trước hotfix) vs Confirmed Geometry trên Video `398`

| Thành phần | AutoGeometry (trước hotfix) | Confirmed Geometry (`task-3571`) | AutoGeometry (sau hotfix — 100% Auto Upload) |
|---|---|---|---|
| **Road ROI** | `[290, 259, 1010, 259, 1113, 720, 167, 720]` (`validated`) | Kế thừa từ AutoGeometry | `[290, 259, 1010, 259, 1113, 720, 167, 720]` (`validated`) |
| **Signal ROI** | `[1033, 179, 1105, 382]` (`estimated` — bị chặn bởi `ambiguous_signal_clusters`) | `[1033, 179, 1105, 382]` (`confirmed`) | `[1033, 179, 1105, 382]` (**`validated`**, repeater đèn đỏ nhất quán) |
| **Approach / Lane ROI** | `unknown` (`0.0`) do SUV trắng `tr[09]` bị loại vì `abs(dy) < 1.25*abs(dx)` | `[380, 290, 960, 290, 1080, 720, 290, 720]` | `(324, 230, 762, 230, 877, 720, 222, 720)` (**`validated`**) |
| **Allowed Direction / Vector** | `None` (`candidate`) | `up` / `[640, 612, 640, 324]` | `up` / `(543, 716, 543, 474)` (**`validated`**) |
| **Stop-line** | `None` (`unknown`) do `p97` toàn khung hình xóa mất vạch sơn mờ | `[380, 665, 940, 665]` | `(273, 675, 813, 675)` (**`validated`**, đúng vạch sơn trắng thực tế) |
| **Decision State & Ready** | `NEEDS_CONFIRMATION` (`is_violation_ready=False`) | `ADMIN_CONFIRMED` (`True`) | **`AUTO_CONFIRMED` (`is_violation_ready=True`)** |
| **Signal State (146 frames)** | `unknown: 146` | `red: 142, unknown: 4` | **`red: 142, unknown: 4`** |
| **Confirmed Violation** | **`0`** | `1` (`car`, `f076 / 2.711s`) | **`1`** (`ID 5`, `car`, `f070 / 2.505s`, đầy đủ `vehicle_crop` + `plate_crop` + `annotated`) |

---

## 2. 4 Nguyên nhân gốc đã khắc phục (không hardcode, không đổi checkpoint)

1. **`source/media_analysis.py` (`_trajectory_direction`):** bổ sung nhận diện quỹ đạo tiếp cận theo phối cảnh màn ảnh rộng (`straightness >= 0.70`, `|dy| >= 0.08`, `|dy| >= 0.75 * |dx|`) để xe SUV trắng di chuyển lên theo trục phối cảnh (`tr[09]`) không bị loại thành `direction=None`.
2. **`source/media_analysis.py` (`ambiguous_signal_clusters`):** 2 cụm đèn cùng trạng thái đơn nhất (`['red'] == ['red']`, đèn giá long môn + đèn phụ cột bên phải trên giao lộ Việt Nam) là đèn lặp đồng bộ, không chặn nhầm `signal_roi`.
3. **`source/stop_line_background.py` (`estimate_stop_line_candidates`):** dùng mặt nạ `road_roi` + ngưỡng thích ứng mặt đường (`max(10.0, p88)`, `bw >= 12% W`, `solidity >= 0.85`) để bắt đúng vạch sơn trắng mờ mà không bị biển hiệu hai bên lề át mất và vẫn loại bỏ vạch ngựa vằn.
4. **`source/media_analysis.py` (Sparse Red-Light Approach Auto-Validation):** khi cả 4 bằng chứng vật lý độc lập cùng khớp (`road_roi` validated + `signal_roi` validated ổn định `red` + có quỹ đạo `up` dài/thẳng ở tiền cảnh + có vạch sơn liền hợp lệ trên mặt đường dưới không đè crosswalk), tự động xác thực `lane_roi`, `allowed_direction = "up"`, `direction_vector`, `stop_line` và mở khóa `AUTO_CONFIRMED` + `CrossingGate` + `ViolationEngine`.

---

## 3. Kết quả kiểm chứng 7 video chính thức qua 100% Public Auto Upload (`seven_video_auto_upload.csv`)

| Video | Decision State (Auto) | Violation Ready | Red Frames | Confirmed Violations | Vehicle | Crossing Frame / Time | OCR / Raw OCR | Crops (Veh / Plate) | Ảnh trực quan |
|---|---|---|---|---|---|---|---|---|---|
| **`388`** | **`AUTO_CONFIRMED`** | `True` | `113` | **`1`** | `car` | `f014` | `UNKNOWN` (`TST`) | `True / True` | `388_auto_upload_frame.jpg` |
| **`398` (P0)** | **`AUTO_CONFIRMED`** | `True` | `142` | **`1`** | `car` | **`f070 / 2.505s`** | `UNKNOWN` (`3328`) | `True / True` | `398_auto_upload_frame.jpg` |
| **`410`** | **`AUTO_CONFIRMED`** | `True` | `121` | **`1`** | `car` | `f070` | `UNKNOWN` (`UNKNOWN`, từ chối `TẬP LÁI`) | `True / False` | `410_auto_upload_frame.jpg` |
| **`420`** | `NEEDS_CONFIRMATION` | `False` | `0` | `0` (an toàn) | — | — | — | `False / False` | `420_auto_upload_frame.jpg` |
| **`428`** | **`AUTO_CONFIRMED`** | `True` | `103` | **`1`** | `car` | `f013` | `UNKNOWN` (`AL`) | `True / True` | `428_auto_upload_frame.jpg` |
| **`cctv_6s`** | `NEEDS_CONFIRMATION` | `False` | `0` | `0` (an toàn) | — | — | — | `False / False` | `cctv_6s_auto_upload_frame.jpg` |
| **`Download.mp4` (P0 âm)** | `NEEDS_CONFIRMATION` | `False` | `0` | **`0` (0 FP)** | — | — | — | `False / False` | `Download_auto_upload_frame.jpg` |

## 4. Danh sách file thay đổi trong Hotfix
- `app.py` (`detect_signal_state` phân giải đèn trội khi có bóng mờ yếu)
- `source/stop_line_background.py` (lọc vạch dừng theo `road_roi` với ngưỡng mặt đường thích ứng)
- `source/media_analysis.py` (`_associate_vehicle_samples`, `_trajectory_direction`, repeater signal check, sparse red-light approach auto-validation)
- Báo cáo & dữ liệu kiểm chứng: `reports/final_hotfix_auto_upload/` (`hotfix_report.md`, `seven_video_auto_upload.csv`, 7 ảnh `*_auto_upload_frame.jpg`).
