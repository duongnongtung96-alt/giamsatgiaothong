# CRITICAL TASK 29D — FIX FALSE LANE SPLITTING & ROAD TOPOLOGY REPORT

**Ngày hoàn thành:** 2026-11-27  
**Bảo toàn:** Giữ nguyên toàn bộ production checkpoints `models/yoloA..D/best.pt`, giữ nguyên `Stop-line` tại `[146, 569, 725, 569]` (`yoloD+opencv_hough`, `CANDIDATE`), không huấn luyện baseline.

---

## 1. Lỗi gốc đã sửa phía Backend (`source/media_analysis.py` & `app.py`)
1. **Xóa bỏ hoàn toàn logic chia 2 làn giả theo số cụm đèn:** `estimate_image_geometry()` không còn lấy trung điểm 2 cụm đèn để tạo `LANE-1 (rẽ trái)` và `LANE-2 (đi thẳng)`.
2. **Tách biệt rạch ròi 4 thực thể hình học giao thông trong JSON API:**
   - `approach_id = "APPROACH-1"` (1 hướng lưu thông giám sát duy nhất).
   - `lane_ids = []`, `lanes = []`, `lane_geometry_status = "UNKNOWN"` (không tạo bất kỳ polygon làn vật lý nào khi chưa đủ bằng chứng vạch phân làn thực tế trên ảnh tĩnh).
   - `movement_ids = ["MOVEMENT-UNKNOWN-1", "MOVEMENT-UNKNOWN-2"]` — tách riêng Movement khỏi Physical Lane.
   - `signal_associations`: mỗi cụm đèn (`SIG-1 green 0.807`, `SIG-2 red 0.725`) liên kết về `controlled_approach = "APPROACH-1"`, `lane_id = None`, `status = "SIGNAL_ASSOCIATION_ESTIMATED"` (không gán giả vào `LANE-1`/`LANE-2`).
3. **Siết `Road ROI` theo phối cảnh 1 hướng (`APPROACH-1`):** Dùng biên phối cảnh OpenCV (`HoughLinesP` hội tụ về điểm tụ) kết hợp bề rộng vật lý của `Stop-line` (`[146, 569, 725, 569]`), loại bỏ hoàn toàn **xe tải đi chiều đối diện bên trái dải phân cách** (`truck 0.89`, `[159, 134, 230, 230]`), xe tải ngoài lề trái (`truck 0.437`), ô tô xa chân trời (`car 0.650`) và xe máy đỗ vỉa hè phải (`motorcycle 0.398`).
4. **Giữ 1 `Approach Corridor` duy nhất (`enforcement_corridor`):** `approach_id = "APPROACH-1"`, `lane_id = None`, `movement_id = None`, `status = "CANDIDATE"`, `violation_enabled = False`.

---

## 2. Kết quả kiểm chứng trên 6 cảnh thực tế (`task29d_all_scenes.json`)

| Cảnh kiểm thử | `approach_id` | `lane_geometry_status` / `lane_ids` | `movement_ids` | `stop_line` (bảo toàn) | Spatial Filtering (`raw → road → corridor`, loại) |
| :--- | :---: | :---: | :---: | :--- | :--- |
| `01_diag_61K10275` | `APPROACH-1` | `UNKNOWN` / `[]` | 2 (`MOVEMENT-UNKNOWN-1,2`) | `[146, 569, 725, 569]` (`yoloD+opencv_hough`) | `8 → 4 → 2` (loại `4`: xe tải ngược chiều, xe tải lề trái, ô tô xa, xe máy vỉa hè) |
| `02_suv_stopline` | `APPROACH-1` | `UNKNOWN` / `[]` | 0 | `[373, 491, 566, 504]` (`yoloD`) | `4 → 1 → 0` (loại `3`) |
| `03_motorbike_59K2` | `APPROACH-1` | `UNKNOWN` / `[]` | 1 | `None` | `13 → 1 → 0` (loại `12`) |
| `04_vid388_f60` | `APPROACH-1` | `UNKNOWN` / `[]` | 1 | `[720, 634, 932, 646]` (`yoloD`) | `8 → 2 → 1` (loại `6`) |
| `05_vid420_f60` | `APPROACH-1` | `UNKNOWN` / `[]` | 2 | `None` | `7 → 2 → 1` (loại `5`) |
| `06_download_f90` | `APPROACH-1` | `UNKNOWN` / `[]` | 0 | `[56, 575, 210, 562]` (`yoloD`) | `17 → 12 → 6` (loại `5`) |

---

## 3. Nghiệm thu & Hồi quy
- **Ảnh Trước / Sau:** Trước (`reports/final_product_closure/final_diag_overlay.png` có 2 polygon chia làn giả xanh lá/tím và dính xe tải ngược chiều) → Sau ([after29d_01_diag_61K10275.png](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29d_topology_fix/after29d_01_diag_61K10275.png): đúng 1 Approach Road ROI + 1 Approach Corridor, `Lanes: UNKNOWN`, loại sạch xe tải ngược chiều, bảo toàn Stop-line tại `y=569`).
- **Full Regression (`scripts/run_regression.py`):** **`348/348 PASS`**, `Failed: 0`, `Errors: 0`, `28.669s`, **`ACTUAL_EXIT_CODE: 0`** ([final_test_results.txt](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task29d_topology_fix/final_test_results.txt)).
- **Trạng thái nghiệm thu Task 29D:** **`COMPLETE`**.
