# TASK 27B — HYBRID MODEL FINAL ACCEPTANCE & REMAINING ISSUES REPORT

**Ngày thực hiện:** 2026-11-27  
**Nguyên tắc:** Không bắt đầu lại Task 27; giữ nguyên toàn bộ production checkpoints hybrid; không huấn luyện baseline YOLO11n hôm nay; không chạy lại 346 test vì không sửa mã nguồn.

---

## 1. E2E — Điều tra 7 video kiểm thử & nguyên nhân 3/6 video dương tính chưa Auto-Confirm

| Video | Ground Truth | Vehicle Detection (YOLO-A) | Traffic Light (YOLO-B) | Geometry (AutoGeometry) | Tracking | Crossing | Violation | Evidence | Final Status |
| :--- | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| `388...mp4` | Dương tính (1 vượt đỏ) | `864` raw / `357` filt (`validated`) | `68` det (`red: 25` cụm, conf `0.817`, 3 cụm cạnh tranh) | `NEEDS_CONFIRMATION` (thiếu quỹ đạo độc lập `0.25`, `ambiguous_signal_clusters`, `sl_cands=0`) | 3 tracks | Chưa bật (chờ duyệt hình học) | 0 (auto) | 0 (auto) | **`NEEDS_GEOMETRY_REVIEW`** |
| `398...mp4` | Dương tính (1 vượt đỏ) | `922` raw / `92` corridor (`validated`) | `146` det (`145/146` RED ổn định) | `AUTO_CONFIRMED` (`sl=(273,675,813,675)`, dir `up`) | 2 tracks | Track 5 · `f70 / 2.505s` | **1** | **1/1 đủ** | **`AUTO_CONFIRMED`** |
| `410...mp4` | Dương tính (1 vượt đỏ) | `582` raw / `133` corridor (`validated`) | `133` det (`132/133` RED ổn định) | `AUTO_CONFIRMED` (`sl=(632,642,1052,642)`, dir `up`) | 1 track | Track 2 · `f70 / 2.437s` | **1** | **1/1 đủ** | **`AUTO_CONFIRMED`** |
| `420...mp4` | Dương tính (1 vượt đỏ) | `1,090` raw / `389` filt (`validated`) | `275` det (`red: 43`, conf `0.766`, 4 cụm) | `NEEDS_CONFIRMATION` (lưu lượng 2 chiều `share=0.4`, vạch đi bộ đè stop-line, `sl_cands=0`) | 9 tracks | Chưa bật (chờ duyệt; đã bắt `1` khi `MANUALLY_CONFIRMED` ở Task 14G) | 0 (auto) | 0 (auto) | **`NEEDS_GEOMETRY_REVIEW`** |
| `428...mp4` | Dương tính (1 vượt đỏ) | `528` raw / `104` corridor (`validated`) | `104` det (`103/104` RED ổn định) | `AUTO_CONFIRMED` (`sl=(452,680,1120,680)`, dir `up`) | 1 track | Track 1 · `f13 / 0.446s` | **1** | **1/1 đủ** | **`AUTO_CONFIRMED`** |
| `cctv_6s_h264.mp4` | Dương tính (1 vượt đỏ) | `314` raw / `23` filt (`validated`) | `192` det (`red: 23`, conf `0.647`, 4 cụm `sep=0.0`) | `NEEDS_CONFIRMATION` (`ambiguous_signal_clusters`, thiếu quỹ đạo `0.5`; Hough có `sl_cands=4` điểm `0.769`) | 3 tracks | Chưa bật (chờ duyệt; đã bắt `1` khi `MANUALLY_CONFIRMED` ở Task 14G) | 0 (auto) | 0 (auto) | **`NEEDS_GEOMETRY_REVIEW`** |
| `Download.mp4` | Âm tính (0 vượt đỏ, đèn `G→Y→R`) | `7,218` raw / `5,154` filt | `10` det full-frame (`99.34%` G→Y→R trong confirmed ROI) | `NEEDS_CONFIRMATION` (góc rộng nhiều hướng) | 62 tracks | 0 | **0 (0 FP)** | 0 | **`NEEDS_GEOMETRY_REVIEW` (0 FP)** |

**Kết luận phân tách lỗi (§1):**
- Trên cả 3 video chưa auto-confirm (`388, 420, cctv_6s_h264.mp4`), **YOLO-A và YOLO-B đều hoạt động đúng** (`vehicle_detection_roi = validated`, YOLO-B bắt đèn `RED` với confidence `0.647–0.817`).
- Nguyên nhân dừng ở `NEEDS_GEOMETRY_REVIEW` là **thiếu quỹ đạo độc lập trong clip ngắn 4–6s + nhiều cụm đèn giao nhau trên khung hình** (`ambiguous_signal_clusters`), không phải lỗi mô hình YOLO-A/B và **không phải `FALSE_NEGATIVE` của ViolationEngine** (khi cấu hình vùng qua `Camera giao thông` / `MANUALLY_CONFIRMED` như Task 14G, hệ thống bắt đúng vi phạm). Việc không ép auto-confirm bảo vệ hệ thống đạt **0 False Positive** trên `Download.mp4`.

---

## 2. Kiểm tra ảnh mới của người dùng trong `test_video`

- **Các thư mục đã quét toàn diện:**
  - `test_video/` → **Không tồn tại.**
  - `datasets/test_video/` → **Không tồn tại.**
  - `datasets/test_videos/` → Chỉ có **8 tệp `.mp4`** (7 video độc lập + `1795532625428... - Copy.mp4`), **không có tệp ảnh tĩnh nào**.
  - Quét đệ quy toàn bộ workspace tìm ảnh tạo/sửa trong 7 ngày gần nhất (loại trừ `.venv`, `reports`, `results`, `training_results`): chỉ có 1 tệp cũ trong `uploads/` (`b62576d9..._bien_so_xe.jpg`), không đủ căn cứ khẳng định là ảnh mới thêm vào `test_video`.
- **Trạng thái:** **`NOT VERIFIED` (Chưa tìm thấy ảnh mới trong `test_video`)** — tuyệt đối không dùng ảnh cũ thay thế; đề nghị người dùng cung cấp đường dẫn chính xác nếu ảnh đang nằm ngoài thư mục project (ví dụ `D:\ADMIN\Documents\`).

---

## 3. OCR Final Validation (Ground Truth xác nhận thủ công)

Nguồn dữ liệu đối chiếu: [ocr_std_padding_benchmark.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task18_research_accuracy/ocr_std_padding_benchmark.csv) (`pad=0%`, production pipeline `PSM 6/7/11`, `load_system_dawg=0`, `load_freq_dawg=0`):
- **Tổng số mẫu đánh giá:** **9 ảnh độc lập ngoài tập train**, gồm:
  - **5 ảnh biển số đọc được có Ground Truth thủ công** (5 biển duy nhất, 43 ký tự): `IMG_02` (`20B1-267.35`), `IMG_05` (`20A-155.46`), `IMG_06` (`20AK-025.57`), `IMG_07` (`51A-175.56`), `IMG_09` (`59K2-894.26`).
  - **4 ảnh mờ / không đọc được** (`IMG_01, IMG_03, IMG_04, IMG_08`) dùng kiểm tra False Acceptance.
- **Kết quả chi tiết:**
  - Biển đúng hoàn toàn: **4 / 5 (`80.0%`)** (`IMG_05, IMG_06, IMG_07, IMG_09`).
  - Biển sai (False Acceptance): **0 / 5 (`0.0%`)** trên tập đọc được và **0 / 4 (`0.0%`)** trên tập mờ/không đọc được.
  - Biển không nhận diện được (trả `UNKNOWN` an toàn): **1 / 5** (`IMG_02`: raw đọc `20-B1 267.39`, sai 1 ký tự `5 → 9`, validator từ chối về `UNKNOWN`).
  - Số ký tự raw đúng / sai: **42 / 43 đúng (`97.7%`)**, **1 / 43 sai** (nhầm phổ biến trên biển 2 dòng góc nghiêng: `5 ↔ 9`, và ở mức pad `+5%`: `9 ↔ 3`).
  - Theo điều kiện ảnh: biển 1 dòng rõ (`IMG_05, IMG_07`) đạt **2/2 (100%)**; biển 2 dòng xe máy (`IMG_02, IMG_06, IMG_09`) đạt **2/3 (66.7%)**; ảnh CCTV xa/mờ (`< 30px`, biển `TẬP LÁI` trên `410`) trả `UNKNOWN` **100%** an toàn.
- **Lưu ý khoa học bắt buộc:** Kích thước mẫu có GT (`N = 5` biển đọc được + `4` ảnh âm tính) **rất nhỏ — kết quả `80.0%` / `97.7%` chỉ mang tính tham khảo thực nghiệm**, chưa đủ cỡ mẫu thống kê rộng. Giữ nguyên Tesseract & preprocessing vì không có lỗi hệ thống.

---

## 4. YOLO-A Final Quality Check (Đọc trực tiếp từ `training_results/yoloA/confusion_matrix.png`)

Tổng chỉ số validation: `P = 0.6484`, `R = 0.6238`, `F1 = 0.6359`, `mAP@50 = 0.6593`, `mAP@50-95 = 0.4755`.  
Phân tích trực tiếp từ ma trận nhầm lẫn (`confusion_matrix.png`):

| Lớp | Tổng mẫu True (Val) | TP | Recall trên CM | Nhầm lẫn chính | Đánh giá |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **`motorbike`** | `1,373` | `1,353` | **`98.5%`** | `11` background, `8` car | **Rất tốt** |
| **`car`** | `1,499` | `1,227` | **`81.9%`** | `166` motorbike, `59` bus, `43` truck | **Tốt** |
| **`truck`** | `273` | `146` | `53.5%` | `87` car, `24` bus, `8` motorbike | **Yếu do thiếu mẫu** |
| **`bus`** | `85` | `42` | `49.4%` | `20` car, `20` truck, `2` motorbike | **Yếu nhất do thiếu mẫu** |

- **Phân tách lỗi YOLO-A vs Enforcement Corridor:**
  - Các lỗi xe làn đối diện, xe ở xa ngoài vùng giám sát và background FP ở ngưỡng thấp được **`DetectionFilter` + `Enforcement Corridor` + `conf=0.35`** lọc sạch trong runtime thực tế.
  - Điểm yếu cốt lõi của YOLO-A là **mất cân bằng lớp nghiêm trọng trong dataset (`bus=85`, `truck=273` vs `car=1,499`, `motorbike=1,373`)** khiến `bus/truck` dễ bị phân nhầm sang `car` (tuy nhiên vẫn được tính là phương tiện vi phạm nếu vượt đèn đỏ).
- **Khuyến nghị fine-tune YOLO-A:** **CHƯA cần fine-tune ngay** trước khi đóng băng (tránh phá mốc so sánh baseline ngày mai); chỉ fine-tune sau khi bổ sung thêm dữ liệu cân bằng lớp `bus`/`truck` từ dataset gốc.

---

## 5. YOLO-D Stop-line Validation (Đánh giá bằng Ablation thực tế trên 7 video)

- **Chỉ số training (`training_results/yoloD/results.csv`, 40 epochs, Best ep 39–40):**
  - **Box:** `P = 0.7634`, `R = 0.7723`, `mAP@50 = 0.8249`, `mAP@50-95 = 0.4858`.
  - **Mask:** `P = 0.6485`, `R = 0.7052`, `mAP@50 = 0.6865`, `mAP@50-95 = 0.2783` (Mask IoU chặt còn thấp).
- **Thực nghiệm Ablation trên 7 video thật (`autogeometry_yolod_ablation.json`):**
  - Chạy `estimate_upload_context()` **có YOLO-D** vs **tắt YOLO-D (`stop_line_detector=None`)**: **`yolo_d_changed_outcome == False` trên cả 7/7 video**!
  - Trên `398, 410, 428`, tọa độ vạch dừng giống nhau đến từng pixel dù bật hay tắt YOLO-D (đều do OpenCV/Hough tạo ra).
  - Trên `388` (`conf=0.0756`), `420` (`conf=0.0188`), `cctv_6s_h264.mp4` (`conf=0.0578`), YOLO-D có sinh mask (`25–84` masks) nhưng đều bị loại bởi gate `rejected_low_confidence` vì confidence quá thấp trên CCTV thực tế.
- **Kết luận vai trò YOLO-D:** Theo đề cương H02, YOLO-D là **thử nghiệm mở rộng hỗ trợ segmentation vạch dừng** (`PARTIAL`), hiện **chưa cải thiện thực tế cho AutoGeometry so với OpenCV/Hough** do `Mask mAP@50-95 = 0.278` và domain gap trên CCTV góc rộng. Giữ nguyên vai trò hỗ trợ có cổng kiểm duyệt (fallback OpenCV/Hough) để không gây regression.

---

## 6. GPU / Environment Audit

- **GPU thực tế (`nvidia-smi`):** `NVIDIA GeForce GTX 1650`, Driver `572.47`, VRAM `4,096 MiB` (`3,098 MiB` trống).
- **Môi trường Production `.venv`:** Python `3.11.9`, PyTorch **`2.15.0+cpu`**, `torch.cuda.is_available() == False`, `torch.version.cuda == None`.
- **Môi trường tách biệt `.venv-cuda`:** Python `3.11.9` đã khởi tạo nhưng **chưa cài `torch`**, do đó benchmark CPU vs GPU bị **`BLOCKED`** trên `.venv-cuda` hiện tại.
- **Quyết định:** Giữ nguyên `.venv` production CPU-only ổn định (không tự cài lại dependency trong giai đoạn đóng băng); nếu ngày mai cần huấn luyện baseline YOLO11n trên GTX 1650 cục bộ thì cài riêng `torch` CUDA vào `.venv-cuda` mà không chạm `.venv`.

---

## 7. Bảng nghiệm thu cuối cùng (Final Acceptance) & Đề xuất cho ngày mai

| Module | Current Status | Evidence | Remaining Risk | Decision |
| :--- | :---: | :--- | :--- | :--- |
| **YOLO-A (Vehicle + CBAM)** | **COMPLETE** | `models/yoloA/best.pt`, CBAM Layer 17 verified, `11,518` dets/7 videos, `motorbike 98.5%`, `car 81.9%` | Nhầm lớp `bus/truck ↔ car` do mất cân bằng lớp dataset (`mAP@50=0.6593`) | **Giữ làm mô hình chính** |
| **YOLO-B (Signal V2 + CBAM)** | **COMPLETE** | `models/yoloB/best.pt`, `99.34%` 3-state accuracy (`G→Y→R`), `0` flicker, `1 frame` latency | Cần confirmed Signal ROI cho đèn ngang nhỏ ở góc rộng | **Giữ làm mô hình chính** |
| **YOLO-C (Plate + CBAM) + OCR** | **COMPLETE (Small GT)** | `mAP@50=0.9948`, `4/5 (80%)` Exact Match, `97.7%` Char Acc, `0%` FA | Cỡ mẫu GT nhỏ (`N=5`), biển CCTV xa `<30px` trả `UNKNOWN` | **Giữ làm mô hình chính** |
| **YOLO-D (Stop-line Seg + CBAM)** | **PARTIAL** | Load OK (`0.255s`), `Box mAP@50=0.825` / `Mask mAP@50-95=0.278`, ablation `0/7` video đổi kết quả | Confidence thấp (`0.019–0.076`) trên CCTV thực tế | **Giữ làm nhánh hỗ trợ (fallback OpenCV/Hough)** |
| **AutoGeometry & ViolationEngine** | **COMPLETE** | `8/8` kịch bản vi phạm PASS, `3/6` auto-confirm, `3/6` `NEEDS_GEOMETRY_REVIEW`, `0 FP` trên `Download.mp4`, `346/346` regression PASS | 3/6 video cần xác nhận hình học 1 lần qua `Camera giao thông` | **Giữ nguyên, sẵn sàng đóng băng** |
| **New User Image (`test_video`)** | **NOT VERIFIED** | Không tồn tại `test_video/` hay ảnh tĩnh trong `datasets/test_videos/` | Chưa có đường dẫn ảnh mới từ người dùng | **Chờ người dùng cung cấp đường dẫn** |
| **GPU Benchmark (`.venv-cuda`)** | **BLOCKED** | GTX 1650 sẵn có nhưng `.venv-cuda` chưa cài `torch` CUDA | Chưa có số liệu latency GPU thực đo | **Không sửa `.venv` production** |

### Trả lời trực tiếp 5 đề xuất cuối (§7)
1. **Các model đủ điều kiện giữ làm mô hình chính Hybrid:** **YOLO-A**, **YOLO-B (V2)**, **YOLO-C** (đều là YOLO11n + CBAM tại Layer 17, đã xác minh hook thực thi và hoạt động đồng bộ trong pipeline).
2. **Các model cần lưu ý / cải thiện ở giai đoạn sau:** **YOLO-D** (chưa vượt được OpenCV/Hough trên CCTV thật) và **YOLO-A** (cân bằng lại mẫu `bus`/`truck`).
3. **Có cần fine-tune YOLO-A lúc này không?** **KHÔNG** — giữ nguyên checkpoint hiện tại để bảo toàn mốc so sánh công bằng với Baseline ngày mai và tránh rủi ro trước hạn đóng băng 28/11.
4. **Có cần điều chỉnh YOLO-D lúc này không?** **KHÔNG** — giữ nguyên cơ chế fallback an toàn sang OpenCV/Hough; chỉ cần fine-tune YOLO-D nếu có thêm ảnh CCTV góc rộng Việt Nam về sau.
5. **Điều kiện BẮT BUỘC cố định cho ngày mai huấn luyện & so sánh Baseline YOLO11n:**
   - Cùng kiến trúc `yolo11n.yaml` (**chỉ bỏ duy nhất CBAM ở Layer 17**), cùng `nc`/`names`.
   - Cùng dataset `train/val/test` gốc (tải lại từ Drive/Roboflow theo `args.yaml`).
   - Cùng `imgsz=640`, `batch=8`, `epochs=30`, `seed=42`, `deterministic=True`, `optimizer`/`lr0`/`augmentations` đúng theo `args.yaml` của bản Hybrid.
   - Xuất tách biệt vào `training_results/baseline_yolo11n/` và `models_baseline/` — **tuyệt đối không ghi đè `models/yoloA..D/best.pt`**.
