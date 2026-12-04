# TASK 19 — POST-18A INTEGRATION VALIDATION & RELEASE DECISION REPORT

**Đề tài H02:** Ứng dụng mô hình AI trong xây dựng phần mềm phát hiện và nhận dạng biển số xe phương tiện vượt đèn đỏ vi phạm an toàn giao thông.  
**Ngày nghiệm thu:** 2026-11-26  

---

## QUYẾT ĐỊNH PHÁT HÀNH (RELEASE DECISION)

> # **`READY WITH KNOWN LIMITATIONS`**

Hệ thống cốt lõi sau Task 18 & 18A hoạt động ổn định, nhất quán giữa YOLO-A/B/C, `SignalStateSmoother`, `ViolationEngine`, Evidence, OCR và giao diện 5 cột (`346/346` unit & integration tests PASS, `ACTUAL_EXIT_CODE: 0`, `0` false positive trên `Download.mp4`). Tuy nhiên chưa thể kết luận `READY TO FREEZE` tuyệt đối do 4 giới hạn đã định lượng rõ dưới đây (đặc biệt là kiểm thử Chrome tự động bị `BLOCKED` vì thiếu `DevToolsActivePort` trên máy cục bộ).

---

## 1. Đánh giá phân tách từng thành phần (§7)

| Thành phần | Trạng thái | Bằng chứng định lượng thực tế |
| :--- | :--- | :--- |
| **DETECTION** | **PASS** | Production load đúng `models/yoloA/best.pt`, `models/yoloB/best.pt` (`{0:'green', 1:'red', 2:'yellow'}`), `models/yoloC/best.pt` (CPU, `core_ready=True`). Trên 7 video: `11,518` lượt phát hiện phương tiện thô và `928` lượt phát hiện đèn tín hiệu (hoạt động trên 7/7 video). |
| **THREE-STATE CLASSIFICATION** | **PASS (Scope-Bounded)** | Trên `Download.mp4` (452f, confirmed Signal ROI `(499,63,583,97)` — video duy nhất có đủ `GREEN→YELLOW→RED`): **Frame Accuracy `99.34%`**, RED F1=`0.9983`, YELLOW F1=`0.9952`, GREEN F1=`0.9885`, `0 FP`. Trên 3 video auto-confirmed (`398, 410, 428`, GT=`RED_ONLY`): `145/146`, `132/133`, `103/104` frame RED ổn định (chỉ 1 frame khởi tạo `f0` là `UNKNOWN`). 6 clip dương tính đều không có pha `YELLOW/GREEN` nên không suy diễn ngoài phạm vi. |
| **TEMPORAL STABILITY** | **PASS** | `SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=4)` + `roi_imgsz=480` + `verify_signal_roi_lamp_state` chạy thực tế trong `process_video()`. Flicker count giảm từ `4 → 0`, `UNKNOWN` rate trên `Download.mp4` giảm từ `31.64% → 0.66%`, độ trễ chuyển pha đúng **1 frame (`33.4 ms`)** ở cả `GREEN→YELLOW` (f44→f45) và `YELLOW→RED` (f149→f150). |
| **VIOLATION TIMESTAMP CONSISTENCY** | **PASS** | Kiểm chứng 4 kịch bản biên chuyển pha (`VE_TRANSITION_SYNC: all_passed=True`): vượt khi `RED` → xác nhận (1); vượt khi `GREEN` rồi sau đó chuyển `RED` → loại (0); vượt đúng pha `YELLOW` → loại (0); vượt sau khi `YELLOW→RED` xác nhận → xác nhận (1). Trên 3 video auto-confirmed (`398` f70/2.50s, `410` f70/2.44s, `428` f13/0.45s), `crossing_signal_state == 'red'` khớp chính xác từng frame crossing. |
| **UPLOAD PIPELINE** | **PASS WITH LIMITATIONS** | Luồng Upload chuẩn (`/api/process`, `conf_a=0.35, conf_b=0.25, imgsz=640`): **3/6** video dương tính (`398, 410, 428`) đạt `AUTO_CONFIRMED` và ghi nhận đúng 1 vi phạm/video; `388, 420, cctv_6s_h264.mp4` dừng an toàn ở `NEEDS_CONFIRMATION` (cần cấu hình ROI qua `Camera giao thông`); `Download.mp4` đạt **0 False Positive**. Không có file benchmark rò rỉ vào code production. |
| **OCR** | **PASS WITH LIMITATIONS** | Trên 5 ảnh biển rõ độc lập ngoài tập train: **4/5 (80.0%) Plate Exact Match**, **42/43 (97.7%) Character Accuracy**, **0/5 & 0/4 False Acceptance** (`pad=0%`, giữ `PSM 6/7/11`, tắt từ điển). Trên 3 video CCTV độ phân giải thấp (`398, 410, 428`), biển số quá nhỏ/mờ hoặc biển `TẬP LÁI` đều trả về `UNKNOWN` an toàn, không đoán sai. |
| **EVIDENCE** | **PASS** | `3/3 (100%)` sự kiện vi phạm xác nhận trên `398, 410, 428` đều có đủ `vehicle_crop_path` và `evidence_path` kèm khung đỏ padding 9% và nhãn `Vượt đèn đỏ`. |
| **UI / CHROME** | **BLOCKED (Live Chrome)** | **Hợp đồng HTML/API (unit test):** PASS 100% — bảng kết quả tab `Nhận diện AI` đúng **5 cột** (`STT \| Thời gian \| Phương tiện \| Biển số \| Chứng cứ`), đã bỏ cột `Chi tiết` và nút `Xem hồ sơ`; tab Admin `Hồ sơ vi phạm` giữ nguyên quản lý hồ sơ & modal chi tiết; `/api/*` trả JSON 404 thay vì HTML. **Kiểm thử Chrome thực tế qua Browser Agent:** **BLOCKED** (`ENOENT: C:\Users\ADMIN\AppData\Local\Google\Chrome\User Data\DevToolsActivePort` — Chrome chưa bật Remote Debugging). Không dùng unit test thay thế kiểm thử Chrome thực tế. |

---

## 2. Kết quả kiểm chứng 7 video hậu Task 18A (`source_mode="upload"`, `conf_a=0.35, conf_b=0.25, imgsz=640`)

Chi tiết lưu tại [seven_video_post18a_validation.csv](file:///d:/ADMIN/Documents/Nh%E1%BA%ADn%20d%E1%BA%A1ng%20bi%E1%BB%83n%20s%E1%BB%91%20xe%20vi%20ph%E1%BA%A1m%20v%C6%B0%E1%BB%A3t%20%C4%91%C3%A8n%20%C4%91%E1%BB%8F/reports/task19_integration_acceptance/seven_video_post18a_validation.csv):

| Video | GT Scope | Frames (FPS) | Raw / Filt Veh | Sig Det | Stable R/Y/G/U | Geom Ready | Tracks | Violations | Crossing Sync (`frame / ts / sig`) | Evidence |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: |
| `388...mp4` | `RED_ONLY` | 119 (5.23) | 864 / 357 | 68 | 0/0/0/119 | False | 3 | 0 | `NEEDS_CONFIRMATION` | 0 |
| `398...mp4` | `RED_ONLY` | 146 (2.88) | 922 / 92 | 146 | **145/0/0/1** | **True** | 2 | **1** | Track 5 · `f70 / 2.505s / red` | **1/1** |
| `410...mp4` | `RED_ONLY` | 133 (3.93) | 582 / 133 | 133 | **132/0/0/1** | **True** | 1 | **1** | Track 2 · `f70 / 2.437s / red` | **1/1** |
| `420...mp4` | `RED_ONLY` | 131 (3.95) | 1,090 / 389 | 275 | 0/0/0/131 | False | 9 | 0 | `NEEDS_CONFIRMATION` | 0 |
| `428...mp4` | `RED_ONLY` | 104 (2.44) | 528 / 104 | 104 | **103/0/0/1** | **True** | 1 | **1** | Track 1 · `f13 / 0.446s / red` | **1/1** |
| `cctv_6s_h264.mp4` | `RED_ONLY` | 96 (4.64) | 314 / 23 | 192 | 0/0/0/96 | False | 3 | 0 | `NEEDS_CONFIRMATION` | 0 |
| `Download.mp4` | `G→Y→R` | 452 (5.05) | 7,218 / 5,154 | 10 | 0/0/0/452* | False | 62 | **0 (0 FP)** | `NEEDS_CONFIRMATION` (*trong confirmed ROI: 99.34% G→Y→R*) | 0 |

---

## 3. Kết quả Hồi quy (§6)

- **Focused Tests** (`test_task18a_signal_stability`, `test_task18_runtime_ui_closure`, `test_task14e_scope_stopline_ui`, `test_temporal_evidence`): **`32/32 PASS`** (`0.206s`).
- **Full Regression** (`scripts/run_regression.py --output reports/task19_integration_acceptance/final_test_results.txt`):
  - `Total collected: 346` | `Passed: 346` | `Failed: 0` | `Errors: 0` | `Skipped: 0`
  - `Elapsed seconds: 37.387` | **`ACTUAL_EXIT_CODE: 0`**

---

## 4. Danh sách giới hạn đã biết cần nêu rõ trong báo cáo đồ án

1. **Chrome Automation (`UI/CHROME` = `BLOCKED`):** Chưa xác minh trực tiếp qua Chrome DevTools do trình duyệt máy cục bộ chưa bật `chrome://inspect/#remote-debugging`; người dùng cần mở thủ công `http://127.0.0.1:5000` trên Chrome để kiểm tra hiển thị trực quan lần cuối trước ngày đóng băng 28/11.
2. **Tự động hóa hình học Upload (`3/6` video auto-confirmed):** Các góc camera rộng hoặc nhiều cụm đèn (`388, 420, cctv_6s_h264.mp4`) chủ động dừng ở `NEEDS_CONFIRMATION` để tránh báo sai; cần cấu hình vùng giám sát một lần trong tab `Camera giao thông`.
3. **Phạm vi dữ liệu 3 trạng thái & dataset training:** Chỉ có `Download.mp4` chứa chuyển pha `GREEN → YELLOW → RED` (chưa có clip `RED → GREEN` cục bộ); dataset ảnh train/val/test và checkpoint YOLO Baseline (không CBAM) không nằm trên ổ đĩa cục bộ.
4. **Tốc độ CPU-only (`2.44–5.23 FPS`):** Production `.venv` chạy `torch 2.15.0+cpu` ổn định (không nâng cấp GPU trong giai đoạn đóng băng).
