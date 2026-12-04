# TASK 12A — IMPROVE AUTOGEOMETRY: LANE POLYGON & MULTI-CORRIDOR DIRECTION

**Ngày thực hiện:** 2026-11-23  
**Phạm vi:** Cải thiện thực chất thuật toán AutoGeometry (`lane polygon`, `vehicle trajectory grouping`, `multi-corridor direction`, `direction vector`, `multi-frame stability` & `multi-corridor overlay`) chỉ trong `source/media_analysis.py` và thêm bộ kiểm thử chuyên biệt `tests/test_task12a_lane_corridor.py`.  
**Trạng thái tổng thể:** **PASS** (trong phạm vi Task 12A: `lane_roi`, trajectory grouping, multi-corridor direction và `direction_vector`; giữ nguyên nguyên tắc fail-closed cho toàn bộ pipeline và không đụng stop-line / signal ROI).

---

## 1. Tóm tắt nguyên nhân gốc trước Task 12A

Từ kết quả kiểm toán Task 08A và bản vá bước đầu Task 08B (`reports/task08b_autogeometry_fix/four_video_e2e_detail.json`):
1. **Phân mảnh corridor liên tục (`Download.mp4`):** 19 track hướng `up` trên cùng mặt đường liên tục bị thuật toán phân cụm theo khoảng cách tới median cụm (`tolerance = 1.8 × vehicle_extent`) cắt vụn thành `6 + 5 + 5 + 2 + 1` dải hẹp chồng lấn nhau. Hậu quả là polygon `lane_roi` chỉ ôm một dải hẹp bên phải (bỏ sót làn xe máy bên trái và ô tô bên phải), còn corridor chính chỉ có `6` tracks nên dễ bị nhánh ngang làm giảm đồng thuận.
2. **Đánh đồng xung đột ngược chiều với nhánh giao cắt vuông góc:** Trên `Download.mp4`, nhánh cắt ngang `left` chỉ nằm gọn trong dải giao lộ hẹp (`y ≈ 0.28–0.34`), nhưng vẫn bị tính trọng số xung đột `1.0` như giao thông đối đầu trực diện, khiến `allowed_direction` không thể `validated` (`candidate`, `0.841`) và nhánh `left` cũng bị hạ trạng thái.
3. **Polygon làn xe dạng hình chữ nhật thô theo bounding box:** Trước đây polygon dùng biên hộp xe thay vì chân tiếp xúc mặt đường `(cx, y2)` nên dễ kéo rộng lên nóc xe/vùng cao thay vì thu hẹp theo phối cảnh mặt đường.
4. **Nhiễu đầu mút quỹ đạo và ổn định vector hướng:** Độ nhiễu bbox đầu/cuối track ảnh hưởng đến độ thẳng và vector hướng trên chuỗi dài.

---

## 2. Các cải tiến cốt lõi đã triển khai (`source/media_analysis.py`)

Chi tiết kỹ thuật đầy đủ nằm trong `change_log.md`:
1. **Perspective-Tapered Road-Surface Lane Polygon (`_build_perspective_lane_polygon`):**
   - Dựng polygon hình thang thu hẹp theo phối cảnh từ tập điểm chân xe `(cx, y2)`, tách riêng lát cắt xa (`top 35%`) và lát cắt gần (`bottom 35%`), dùng phân vị 5%–95% cộng đệm theo bề rộng xe để vừa không cắt mất xe rìa vừa loại outlier vỉa hè/bầu trời, kẹp biên trên `y >= road_y_min`.
   - Bổ sung trường `roi_definitions` trong `MediaAnalysisContext.as_dict()` phân biệt rõ `road_roi`, `lane_roi`, và `vehicle_detection_roi`.
2. **Gom cụm quỹ đạo liên tục (`_group_continuous_direction_tracks`):**
   - Dùng liên kết đơn theo chiều ngang (`adjacent_gap_limit = min(0.14, max(0.085, vehicle_extent * 1.85))`) kết hợp độ tương đồng góc cosine (`>= 0.72`) và điều kiện tách làn xe nặng cách biệt rõ (`> max(0.11, vehicle_extent * 2.0)`).
   - Hợp nhất dòng xe máy/ô tô liên tục trên cùng hướng mà **không** gộp nhầm hai làn song song tách biệt hoặc các hướng khác nhau.
3. **Đa luồng có phân vai (`_build_corridors_for_direction`, `_candidate_lane_geometry`):**
   - Chuẩn hóa đầy đủ trường cho từng corridor: `corridor_id`, `corridor_role` (`primary` / `secondary` / `crossing` / `noise_or_insufficient`), `direction_label`, `track_count`, `frame_count`, `agreement`, `opposing_tracks_in_corridor`, `crossing_branch_tracks`, `confidence`, `status`, `spatial_region`, `direction_vector`.
   - Phân biệt rõ 3 chế độ giao cắt:
     - Ngược chiều (`opposite_dir`): phạt toàn phần (`weight = 1.0`).
     - Giao lộ vuông góc cục bộ (`perp_band_ratio <= 0.30`): trọng số nhẹ (`0.15`).
     - Nhánh vuông góc đơn hướng sạch (`opposing_conflict == 0`, 1 hướng vuông góc duy nhất): trọng số `0.25`.
   - Corridor mạnh **không bao giờ** tự xác nhận corridor yếu/nhiễu.
4. **Vector hướng chống nhiễu (`_track_robust_displacement`, `_compute_direction_vector_from_tracks`):**
   - Tính `full_dist` và độ thẳng thực `full_dist / path_len` (không bóp ngắn track 3–4 frame), đồng thời làm mượt 2 điểm đầu/cuối khi `len(pts) >= 5`.
   - Đảm bảo nhất quán quy ước pixel `[x1, y1, x2, y2]` với `validate_confirmed_geometry()`, trả `None` cho cảnh đứng yên, track ngắn/nhiễu hoặc xung đột đối đầu.
5. **Overlay chẩn đoán đa luồng (`draw_geometry_overlay`):**
   - Phân màu rõ từng hướng (`up` xanh lơ, `down` vàng cam, `left` xanh lá mạ, `right` hồng tím, `pending` xám nhạt), hiển thị `corridor_id`, `role`, `status`, `n`, `ag` và mũi tên `direction_vector` riêng cho từng corridor.

---

## 3. So sánh định lượng Trước / Sau trên 4 video thực tế

Nguồn đầy đủ: `before_after_results.csv`, `corridor_analysis.csv`, `geometry_component_results.csv`.

| Video | State (Trước → Sau) | `is_violation_ready` | `lane_roi` (Trước → Sau) | `allowed_direction` (Trước → Sau) | `direction_vector` (Trước → Sau) | Phân mảnh `up` (Trước → Sau) | Đánh giá |
|---|---|---|---|---|---|---|---|
| `cctv_6s_h264.mp4` | `NEEDS_CONFIRMATION` → `NEEDS_CONFIRMATION` | `False` → `False` | `unknown (0.0)` → `unknown (0.0)` | `None / candidate (0.0)` → `None / candidate (0.0)` | `None` → `None` | `1` → `1` | **PASS** (trung thực fail-closed, cảnh ít xe di chuyển) |
| `giao_thong_nga_tu.mp4` | `NEEDS_CONFIRMATION` → `NEEDS_CONFIRMATION` | `False` → `False` | `unknown (0.0)` → `unknown (0.0)` | `None / candidate (0.0)` → `None / candidate (0.0)` | `None` → `None` | `1` → `1` | **PASS** (trung thực fail-closed, xe dừng đèn đỏ) |
| `Download.mp4` | `NEEDS_CONFIRMATION` → `NEEDS_CONFIRMATION` | `False` → `False` | `validated (0.795)` → **`validated (0.981)`** | `None / candidate (0.841)` → **`up / validated (0.955)`** | `[433, 295, 411, 227]` → **`[310, 320, 309, 219]`** | `6+5+5+2+1` → **`15+1`** | **PASS** (hợp nhất làn phối cảnh, bảo toàn nhánh `left` `n=8`) |
| `test_traffic.mp4` | `NEEDS_CONFIRMATION` → `NEEDS_CONFIRMATION` | `False` → `False` | `unknown (0.0)` → `unknown (0.0)` | `None / candidate (0.0)` → `None / candidate (0.0)` | `None` → `None` | `2+1` → `none` | **PASS** (hỗn loạn `left=4` vs `right=4`, `ag=0.40`, không bịa vector) |

### Phân tích chi tiết `Download.mp4` (kiểm chứng trực quan trên `overlay_before_after/Download_compare_f235.png`)
- **Primary corridor (`corridor_up_01`):** `role=primary`, `direction=up`, `n=15`, `frame_count=24`, `agreement=0.872`, `status=validated`, `direction_vector=[310, 320, 309, 219]`.
- **Lane polygon (`after_lane_roi`):** `[219, 175, 496, 175, 585, 576, 170, 576]` — hình thang phối cảnh thu hẹp từ rộng `415px` ở tiền cảnh (`y=576`) về `277px` ở xa (`y=175`), nằm trọn trên mặt đường, bao phủ cả làn xe máy bên trái và ô tô bên phải, không tràn lên bầu trời/biển quảng cáo/vỉa hè.
- **Crossing branch (`corridor_left_01`):** `role=crossing`, `direction=left`, `n=8`, `frame_count=22`, `agreement=0.842`, `opposing=0`, `status=validated`, `direction_vector=[281, 183, 172, 165]`, `spatial_region=[158, 148, 603, 218]` — được bảo toàn độc lập bằng màu xanh lá mạ, không bị gộp vào luồng `up` và không phá hủy luồng `up`.
- **Noise tracks (`corridor_up_02`, `corridor_down_01`, `corridor_down_02`):** đều có `n=1`, `role=noise_or_insufficient`, `status=pending`, `direction_vector=None`.
- **Fail-closed được giữ nguyên:** `Download.mp4` vẫn giữ `NEEDS_CONFIRMATION`, `is_violation_ready=False` vì `signal_roi` (`candidate`, `0.563`) và `stop_line` (`unknown`, `0.0`) chưa đạt điều kiện xác nhận.

---

## 4. Kết quả kiểm thử hồi quy & kiểm chứng SHA-256

- **Tổng kiểm thử:** **224/224 PASS** (`215` baseline trước Task 12A + `9` test mới trong `tests/test_task12a_lane_corridor.py`), exit code `0`, thời gian chạy `16.914s`. Log đầy đủ tại `test_results.txt`.
- **Kiểm chứng toàn vẹn SHA-256 (`sha256_verification.txt`):**
  - `42/42` tệp được bảo vệ (`app.py`, checkpoints YOLO-A/B/C/D, DB production `data/traffic_evidence.db`, OCR/Validator, Task 10A/11A, UI `templates/index.html`, tests cũ) giữ nguyên **MATCH 100%**.
  - `1/1` tệp được phép sửa: `source/media_analysis.py` (đã xác minh backup tại `.codex_backups/task12a_before/source/media_analysis.py` trùng khớp 100% SHA-256 trước khi sửa).
  - `1` tệp kiểm thử mới: `tests/test_task12a_lane_corridor.py`.
  - `0` sai lệch ngoài phạm vi.

---

## 5. Đánh giá trung thực các tồn tại ngoài phạm vi Task 12A (để chuyển sang Task 12B/tiếp theo)

1. **`cctv_6s_h264.mp4` và `giao_thong_nga_tu.mp4` (cảnh xe dừng đèn đỏ / ít xe di chuyển):** Chưa có đủ quỹ đạo di chuyển (`<= 2` track/corridor) để suy luận làn/hướng hoàn toàn từ quỹ đạo; hệ thống hiện giữ fail-closed đúng thiết kế. Với camera cố định, vận hành qua cấu hình Live Camera (Task 10A) hoặc cần video dài hơn có pha đèn xanh.
2. **`stop_line` trên cả 4 video và `signal_roi` trên `Download.mp4`:** Chưa nằm trong phạm vi Task 12A; vạch dừng vẫn ở trạng thái `candidate` (`cctv`, `giao_thong`) hoặc `unknown` (`Download`, `test_traffic`), và YOLO-D vẫn bị từ chối vì chất lượng phát hiện thấp.
3. **Cảnh đông hỗn loạn (`test_traffic.mp4`):** Hai luồng đối đầu `left=4` vs `right=4` chồng lấn cùng một không gian nên hệ thống từ chối gán làn/hướng là đúng bản chất bài toán.

---

## 6. Danh mục 9 Deliverables đã tạo

1. `reports/task12a_autogeometry_direction_lane/task12a_report.md`
2. `reports/task12a_autogeometry_direction_lane/change_log.md`
3. `reports/task12a_autogeometry_direction_lane/before_after_results.csv`
4. `reports/task12a_autogeometry_direction_lane/corridor_analysis.csv`
5. `reports/task12a_autogeometry_direction_lane/geometry_component_results.csv`
6. `reports/task12a_autogeometry_direction_lane/test_results.txt`
7. `reports/task12a_autogeometry_direction_lane/overlay_before_after/` (8 ảnh PNG: 4 ảnh so sánh trước/sau + 4 ảnh sau)
8. `reports/task12a_autogeometry_direction_lane/sha256_verification.txt`
9. `reports/task12a_autogeometry_direction_lane/rollback_instructions.md`
