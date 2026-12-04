# PHASE 4B CLOSEOUT AUDIT — KIỂM TRA NGHIỆM THU TRƯỚC PHASE 4C

- **Thời điểm audit:** 2026-11-22 (chế độ **READ-ONLY** đối với toàn bộ source, test, template, config, checkpoint và database production).
- **Mốc đối chiếu:** `.codex_backups/20261122_phase4b_before/` (không dựa vào `git diff` mặc định vì Git root ở thư mục cha `D:/ADMIN/Documents` và toàn bộ project đang untracked).
- **Chính sách bằng chứng:** Mọi kết luận đều gắn đường dẫn file, dòng code, log thực tế, hash SHA-256 hoặc ảnh frame đã kiểm tra; nội dung chưa đủ bằng chứng ghi rõ `NOT VERIFIED` / `PARTIALLY VERIFIED` / `ISSUE FOUND` / `NOT IMPLEMENTED`.

---

## 1. Executive Summary

| Hạng mục Audit | Trạng thái | Tóm tắt bằng chứng |
|---|---|---|
| **Kiểm tra A – Số lượng test & mâu thuẫn `154 + 21` vs `170`** | `ISSUE FOUND` *(lỗi diễn đạt trong báo cáo cũ)* / `VERIFIED` *(số lượng thực tế = 170)* | `unittest` discovery tìm thấy chính xác **170** test methods (**154** kế thừa từ Phase 3 + **16** test methods mới trong `tests/test_phase4b_pipeline.py` gộp 21 kịch bản đánh số). Không có test bị trùng; báo cáo Phase 4B đã viết gộp "21 kịch bản" dễ gây hiểu nhầm thành 21 test methods. |
| **Kiểm tra B – Review Diff Phase 4B** | `PARTIALLY VERIFIED` *(có mở rộng phạm vi vào `source/media_analysis.py` và sửa 2 assertion contract cũ)* | Chỉ đúng 7 file bị sửa/thêm sau `22:13`. `app.py` (+877/-71) toàn bộ nằm trong 5 nhóm tính năng Phase 4B, không có code trùng lặp. Tuy nhiên `source/media_analysis.py` (+38/-4) được sửa mà chưa báo cáo trước khi mở rộng phạm vi. |
| **Kiểm tra C – Nghiệp vụ Vạch dừng vs Ranh giao lộ (`y=260` trên `cctv_6s_h264.mp4`)** | `ISSUE FOUND` *(nghiệp vụ vượt vạch dừng thực tế tại `y=470` **CHƯA ĐẠT**)* | Đường `y=260` là **Intersection Boundary / Diagnostic Line** (mép dưới vạch sang đường cho người đi bộ), **KHÔNG PHẢI** vạch dừng sơn trắng thực tế (`y=470`). Do đó sự kiện `track_id=5` tại `y=260` chỉ xác minh chuỗi kỹ thuật `crossing → YOLO-C → evidence → DB → dedup`, **CHƯA** xác minh nghiệp vụ vượt vạch dừng thực tế trên video thật. |
| **Kiểm tra D – Luồng Public / Admin** | `PARTIALLY VERIFIED` *(Backend API: `VERIFIED`; Browser UI Admin confirm: `NOT IMPLEMENTED` / Live browser: `NOT VERIFIED`)* | Backend API & RBAC tách bạch đúng (`Public analysis` độc lập, `persist_events=False`; `Admin monitoring` tạm dừng `needs_confirmation`, `POST /api/jobs/<id>/confirm-geometry` xác thực Admin, lưu `ADMIN_CONFIRMED` + `confirmed_by/at/source`, chạy lại từ frame 0, không chạm `camera_zones`). **Tuy nhiên**, `templates/index.html` chưa có UI để Admin thao tác gửi `/confirm-geometry` trên trình duyệt, và chưa chạy live browser test (không có mật khẩu plaintext / cấm sửa DB tài khoản). |
| **Kiểm tra E – Baseline PI 3.2 H02 (YOLO11n không CBAM)** | `NOT IMPLEMENTED` *(Baseline: `NOT FOUND`)* | Kiểm tra trực tiếp 16/16 file `.pt` trong toàn bộ repo (kể cả `models/`, `training_results/`, `.codex_backups/`): **100% (16/16) đều có `has_cbam=True`**. Không có bất kỳ checkpoint hay `results.csv` nào của YOLO11n gốc không CBAM, và các dataset huấn luyện gốc nằm trên Google Colab (`/content/...`), không lưu cục bộ trong `datasets/`. |
| **Kiểm tra F – Tài nguyên bảo vệ (SHA-256)** | `VERIFIED` | 5/5 file (`data/traffic_evidence.db` và 4 checkpoint `models/yoloA..D/best.pt`) khớp SHA-256 **100%** so với mốc trước Phase 4B. |

---

## 2. Test Count Reconciliation (Kiểm tra A)

- **Trạng thái:** `VERIFIED` *(về con số thực tế `170/170`)* · `ISSUE FOUND` *(về cách trình bày `154 + 21` dễ gây hiểu nhầm trong báo cáo Phase 4B)*

### 2.1. Kết quả `unittest.TestLoader().discover('tests')` thực tế
- **Total discovered tests:** **`170`**
- **Đối chiếu log chạy cuối (`task-534`):** `Ran 170 tests in 12.371s — OK` (exit code `0`).

### 2.2. Phân bổ số test theo từng module trong `tests/`

| Module | Số test (Phase 3) | Số test (Hiện tại) | Ghi chú thay đổi trong Phase 4B |
|---|---:|---:|---|
| `test_admin_features` | 15 | 15 | Không đổi |
| `test_app_basic` | 4 | 4 | Không đổi |
| `test_camera_config` | 9 | 9 | Không đổi |
| `test_evidence_persistence` | 3 | 3 | Không đổi |
| `test_media_analysis_context` | 26 | 26 | Sửa 1 assertion contract (`AUTO_CONFIRMED` → `ADMIN_CONFIRMED` tại L215–218) |
| `test_pipeline_components` | 16 | 16 | Không đổi |
| `test_stop_line_geometry` | 5 | 5 | Không đổi |
| `test_temporal_evidence` | 14 | 14 | Không đổi |
| `test_three_model_runtime` | 26 | 26 | Không đổi |
| `test_vehicle_tracking` | 16 | 16 | Không đổi |
| `test_video_delivery` | 11 | 11 | Sửa 1 assertion contract (`AUTO_CONFIRMED` → `ADMIN_CONFIRMED` tại L83) |
| `test_violation_logic` | 9 | 9 | Không đổi |
| **`test_phase4b_pipeline`** *(MỚI)* | 0 | **16** | **File mới bổ sung trong Phase 4B** |
| **TỔNG CỘNG** | **154** | **170** | **`154 + 16 = 170`** |

### 2.3. Giải thích chính xác mâu thuẫn `154 + 21 = 175` so với `170`
- Trong `tests/test_phase4b_pipeline.py`, có **16 test methods thực tế** được `unittest` phát hiện, KHÔNG PHẢI 21 test methods.
- Nguyên nhân chênh 5 (`21 - 16 = 5`) là vì **4 test methods đã gộp nhiều kịch bản đánh số vào cùng 1 method**:
  1. `test_01_02_public_analysis_completes_without_admin_confirm_and_persists_nothing` (gộp kịch bản 1 & 2 → `-1`)
  2. `test_04_06_07_admin_confirm_sets_admin_confirmed_restarts_from_frame0_and_isolates_cameras` (gộp kịch bản 4, 6 & 7 → `-2`)
  3. `test_10_11_ocr_runs_only_for_confirmed_violating_vehicle` (gộp kịch bản 10 & 11 → `-1`)
  4. `test_17_18_raw_metadata_complete_and_three_evidence_images_decodable` (gộp kịch bản 17 & 18 → `-1`)
- Tổng số kịch bản được kiểm thử = `16 + 5 = 21` kịch bản yêu cầu, nhưng tổng số unittest method chạy bởi `unittest` = **`154` (kế thừa Phase 3) + `16` (mới) = `170`**.
- **Số test cũ bị sửa assertion:** **2** test (`test_video_delivery.py:83` và `test_media_analysis_context.py:216`).
- **Kết luận:** Không có test nào bị xóa hay đếm trùng giữa các module. Con số chính xác phải báo cáo là **170 test methods (154 kế thừa + 16 methods mới bao phủ 21 kịch bản; 2 assertion cũ được cập nhật theo contract `ADMIN_CONFIRMED`)**.

---

## 3. Phase 4B File Diff Review (Kiểm tra B)

- **Trạng thái:** `PARTIALLY VERIFIED` *(nội dung code sạch, đúng mục tiêu; có 1 điểm vi phạm quy trình phạm vi: mở rộng vào `source/media_analysis.py` trước khi báo cáo)*

### 3.1. Xác minh Backup Manifest (`.codex_backups/20261122_phase4b_before/`)
Backup chứa 9 file; kiểm tra mtime toàn workspace xác nhận **chỉ đúng 6 file cũ + 1 file mới** bị chỉnh sửa/tạo sau `22:13`:

| File | Trạng thái so với Backup | Diff (dòng) | Backup SHA-256 (16 ký tự đầu) | Hiện tại SHA-256 (16 ký tự đầu) |
|---|---|---|---|---|
| `app.py` | Đã sửa | `+877 / -71` (`3609 → 4415`) | `DA472419BC063E72` | `9D18595EC34623E9` |
| `source/media_analysis.py` | Đã sửa *(ngoài danh sách file ban đầu)* | `+38 / -4` (`2310 → 2344`) | `22D35F108FDF86F0` | `607FDBC5EA0F7629` |
| `source/violation_engine.py` | Đã sửa | `+20 / -1` (`385 → 404`) | `D79D4E9769688B46` | `B8D79191C00370AC` |
| `templates/index.html` | Đã sửa | `+11 / -2` (`552 → 561`) | `849B758A6C413884` | `FE6EF6204F783752` |
| `tests/test_video_delivery.py` | Đã sửa | `+2 / -1` (`175 → 176`) | `E2A0553E8BFE4525` | `E4610EF6D5BA157B` |
| `tests/test_media_analysis_context.py` | Đã sửa | `+4 / -2` (`742 → 744`) | `02A4E1AD1E35E320` | `CA62EAA5A97A4269` |
| `tests/test_evidence_persistence.py` | Không đổi | `+0 / -0` | `8DABA1668E8E591A` | `8DABA1668E8E591A` |
| `tests/test_temporal_evidence.py` | Không đổi | `+0 / -0` | `F6B1ADE331EBD382` | `F6B1ADE331EBD382` |
| `tests/test_three_model_runtime.py` | Không đổi | `+0 / -0` | `4C17130AF19E2775` | `4C17130AF19E2775` |
| `tests/test_phase4b_pipeline.py` | **File mới** | `+698 / -0` | *(chưa có trong backup)* | *(tạo mới `22:22:16`)* |

### 3.2. Phân tích từng cụm thay đổi quan trọng
1. **`app.py` (`+877 / -71` — đã xác minh từng opcode bằng `difflib.SequenceMatcher`, không có code lặp hay rác):**
   - `L5`: thêm `import math`.
   - `L702–764` (`+46/-1`): `_extract_vehicle_journey_id()`, `_find_duplicate_by_journey()`, cập nhật `record_violation()` ưu tiên chống trùng `(session_id, vehicle_journey_id)` (an toàn với `NULL`/JSON lỗi), fallback `(session_id, track_id)`.
   - `L1209–1313` (`+105`): `detect_signals_on_confirmed_roi()` — crop + padding + upscale + YOLO-B V2 + ánh xạ ngược về pixel frame gốc.
   - `L1450–1918` (`+397/-17`): `TrackCropBuffer`, `_deskew_plate_crop()`, `_ocr_variants()`, `ocr_plate_details()` (early-exit khi `valid and conf >= 0.70`, giữ ngưỡng tin cậy `0.55`), `resolve_violation_plate_from_crops()`.
   - `L1992–2586` (`+111/-23`): `process_traffic_frame()` — dùng `detect_signals_on_confirmed_roi()` khi `signal_roi_confirmed=True`; đảo thứ tự chạy `track_ledger.update()` **trước** `ViolationEngine.evaluate(..., journey_id=...)`; ghi `TrackCropBuffer`; chỉ gọi YOLO-C + OCR qua `resolve_violation_plate_from_crops()` khi `should_violate=True`.
   - `L2635–2733` (`+51/-2`): `_live_camera_processor()` tích hợp `TrackCropBuffer`, `signal_roi_confirmed`, và `raw_metadata` đầy đủ.
   - `L3039–3347` (`+89/-11`): `process_video()` tắt OCR toàn frame (`run_ocr=False`), gắn `signal_roi_confirmed`, `track_crop_buffer`, làm giàu `raw_metadata` (gồm `stop_line_coords`, `ocr_confidence`, `raw_ocr`, `vehicle_journey_id`, `crossing_timestamp`, `crossing_frame_index`, `signal_state_at_crossing`, `corridor_id`, `geometry_source`, `geometry_confirmed_by`, `geometry_confirmed_at`, `geometry_confirmation_state`).
   - `L3688–3707` (`+20`): `process_uploaded_file()` dừng ở `status="needs_confirmation"` khi `allow_persist and not context.is_violation_ready`.
   - `L4033–4114` (`+58/-11`): `confirm_upload_geometry()` lưu `confirmed_by`, `confirmed_at`, `geometry_source="admin_upload_confirmation"`, trả `decision_state="ADMIN_CONFIRMED"`, khởi chạy lại `process_video()` từ frame 0 với `_set_job_status()`.
   - **Tác động tương thích đáng chú ý:** Trong `process_video()`, đặt `run_ocr=False` khiến video upload ở chế độ `analysis` công khai không còn tự chạy YOLO-C + OCR trên mọi xe không vi phạm (ảnh tĩnh `process_image()` vẫn chạy OCR bình thường). Điều này bám đúng Phase 4B Mục VI.1 nhưng cần thống nhất lại câu mô tả ở `templates/index.html:112`.
2. **`source/violation_engine.py` (`+20 / -1`):** Thêm `recorded_journeys`, `journey_to_track`, tham số tùy chọn `journey_id: int | None = None` vào `ViolationEngine.evaluate()`. Hoàn toàn tương thích ngược với mọi caller cũ.
3. **`source/media_analysis.py` (`+38 / -4`):** Thêm `confirmed_by`, `confirmed_at`, `geometry_source`, nhánh `ADMIN_CONFIRMED` trong `decision_state`, và cho phép `is_violation_ready` chấp nhận `{"AUTO_CONFIRMED", "ADMIN_CONFIRMED"}`. **Lưu ý quy trình:** Cần ghi nhận đây là file nằm ngoài 5 mục danh sách ban đầu, dù cần thiết về mặt kỹ thuật vì `MediaAnalysisContext` dùng `@dataclass(slots=True)` tại đây; báo cáo đã giải trình sau khi sửa thay vì dừng báo cáo trước khi sửa.
4. **`templates/index.html` (`+11 / -2`):** Xử lý hiển thị thông báo khi `adminView` nhận `needs_confirmation` (L441–450) và công nhận `ADMIN_CONFIRMED` (L467). Không làm rò rỉ control admin sang trang `/`.
5. **`tests/test_video_delivery.py` (`+2/-1`) & `tests/test_media_analysis_context.py` (`+4/-2`):** Đổi 2 assertion từ `'AUTO_CONFIRMED'` sang `'ADMIN_CONFIRMED'` cho kết quả của `confirm_media_context()` và `POST /api/jobs/.../confirm-geometry`. Đây là cập nhật contract theo yêu cầu Phase 4B Mục IV.3 ("Không giả mạo trạng thái tự động xác nhận khi Admin thực hiện thủ công"), không phải làm yếu test.
6. **`tests/test_phase4b_pipeline.py` (file mới, 698 dòng):** Kiểm tra đầy đủ 21 kịch bản bằng unit/integration mock có assertion thực chất (không dùng mock để tuyên bố video thật đạt).

---

## 4. Stop-line vs Intersection Boundary Audit (Kiểm tra C)

- **Trạng thái:** `ISSUE FOUND` *(Sức thuyết phục nghiệp vụ vượt vạch dừng thực tế trên `cctv_6s_h264.mp4`: **NOT VERIFIED / FAILED tại vạch dừng `y=470`**; chuỗi kỹ thuật tại `y=260`: **`VERIFIED` ở mức diagnostic/intersection-boundary**)*

### 4.1. Bằng chứng ảnh frame gốc & ảnh chẩn đoán đã kiểm tra
Đã kiểm tra trực tiếp 4 ảnh trong `scratch/phase4b_e2e/`:
- `cctv_diag_f10.jpg` (frame 10, vẽ vạch vàng `y=470`): Hiển thị **vạch sơn trắng vạch dừng thực tế** chạy ngang mặt đường ngay tại `y ≈ 470` (xe ba gác đang dừng ngay trước vạch này). Cách phía trên khoảng ~210 px tại `y ≈ 235–260` là **vạch kẻ sang đường cho người đi bộ (zebra crosswalk)** đánh dấu ranh giới đi vào lòng giao lộ.
- `cctv_diag_f35.jpg` (frame 35): Xe máy đang di chuyển lên phía trên ngay sau khi vượt qua vạch sơn trắng `y=470`, nằm giữa vùng bóng cây loang lổ và mảng vá đường/ổ gà tối màu ngay trên `y=470`.
- `cctv_diag_f60.jpg` (frame 60): Xe máy đi tới mép vạch kẻ sang đường `y ≈ 250–260`, đi thẳng lên phía trên vào giao lộ.
- `outputs_v2/evidence/e2e-cctv-entry/track_5_frame_63.jpg` (frame 63): Vạch vàng `stop_line=[140, 260, 640, 260]` được vẽ ngay **mép dưới vạch kẻ sang đường cho người đi bộ**, và xe máy `track_id=5` (`vehicle_journey_id=3`) vượt qua `y=260` tại `crossing_frame=62` (`3.831s`), xác nhận tại `confirmation_frame=63` (`3.9375s`).

### 4.2. Phân tách rõ 3 khái niệm (không đánh đồng)

| Khái niệm | Vị trí trên `cctv_6s_h264.mp4` | Đánh giá nghiệp vụ & kỹ thuật |
|---|---|---|
| **Stop line (Vạch dừng thực tế)** | `y ≈ 470` (vạch sơn trắng liền nét ngang làn) | Là **vạch dừng thực tế** phương tiện phải dừng trước khi đèn đỏ. Tuy nhiên tại `y=470`, `models/yoloA/best.pt` mất phát hiện xe máy liên tiếp trong bóng cây (`f=25..30`, `f=33..35`, `f=39..43`) dẫn tới đứt track (`1→2→7`) → **`0` sự kiện vi phạm được tạo**. |
| **Intersection boundary (Ranh giới vào giao lộ)** | `y ≈ 260` (mép dưới vạch kẻ sang đường / crosswalk) | Là ranh giới bước vào lòng giao lộ, **KHÔNG PHẢI** vạch dừng `y=470`. |
| **Diagnostic line (Đường kiểm tra thuật toán)** | `[140, 260, 640, 260]` dùng trong `verify_phase4b_e2e_v2.py` | Được chọn tại đoạn track liên tục `f=45..95` để kiểm thử chuỗi kỹ thuật. |

### 4.3. Trả lời 7 câu hỏi nghiệp vụ của Audit C
1. **Đường `y=260` nằm ở đâu?** Nằm tại mép dưới của vạch kẻ sang đường cho người đi bộ (zebra crosswalk), cách vạch dừng sơn trắng thực tế (`y=470`) khoảng `210 px` về phía trong giao lộ.
2. **Có phải vạch dừng thực tế không?** **KHÔNG.** Vạch dừng thực tế nằm tại `y ≈ 470` (đã được AutoGeometry Hough đề xuất `(404, 470, 578, 470)`).
3. **Bản chất của `y=260`:** Vừa là **intersection boundary** (mép crosswalk vào giao lộ), vừa đóng vai trò **diagnostic line** để kiểm chứng pipeline trên đoạn track liên tục.
4. **Xe trong event (`track_id=5`, `journey_id=3`, `crossing_frame=62`) có đi qua đường `y=260` theo đúng hướng `up` không?** **CÓ** — chuỗi tọa độ `y2` giảm đều từ `355 (f=45) → 256 (f=62) → 249 (f=63) → 160 (f=95)` theo đúng hướng `up`.
5. **Đèn `RED` tại crossing có điều tiết hướng/làn đi thẳng này không?** **CÓ** — cả 2 cụm đèn treo trên cao lẫn cột đèn bên phải (`signal_roi=[666, 73, 707, 218]`) đều đang **ĐỎ** (đếm ngược `30 → 26`, 95/96 frame RED). Biển phụ đèn xanh xe máy ở cột bên phải là mũi tên **rẽ phải**, trong khi xe máy `track_id=5` **đi thẳng** xuyên qua crosswalk vào giao lộ.
6. **Geometry `y=260` có phản ánh đúng vạch dừng thực tế của video không?** **KHÔNG** — nó đặt ở ranh crosswalk chứ không ở vạch dừng `y=470`.
7. **Kết luận bắt buộc:** Event tại `y=260` (`id=1` trong DB tạm `phase4b_temp_evidence_v2.db`) **chỉ xác minh được chuỗi kỹ thuật** `ViolationEngine → TrackCropBuffer → YOLO-C → evidence → raw_metadata → DB → dedup`, **CHƯA xác minh được nghiệp vụ vượt vạch dừng thực tế (`y=470`)** trên `cctv_6s_h264.mp4`. Đồng thời, do biển số xe máy quá nhỏ/cháy sáng (`plate_crop_path=null`, `plate="UNKNOWN"`), chuỗi **3 loại ảnh chứng cứ cùng tồn tại trên video thật** vẫn **CHƯA được xác minh thực tế** (mới `VERIFIED` ở unit test `test_17_18`).

---

## 5. Public / Admin Flow Audit (Kiểm tra D)

- **Trạng thái:** Backend API & RBAC: `VERIFIED` · Admin Browser UI cho Confirm Geometry: `NOT IMPLEMENTED` · Kiểm tra trên trình duyệt thật (Live Browser): `NOT VERIFIED`

### 5.1. Rà soát Source & Route thực tế

| Yêu cầu | Bằng chứng mã nguồn | Trạng thái |
|---|---|---|
| **Public analysis độc lập, `persist_events=False`, không cần Admin confirm** | `app.py:3860–3920` (`/api/upload` cưỡng chế `mode="analysis"`, `camera_id=PUBLIC_UPLOAD_CAMERA_ID`, `owner_scope="public"` cho khách); `app.py:3639–3642` (`allow_persist = False`); `app.py:3691` (bỏ qua nhánh `needs_confirmation`, chạy `process_video(..., persist_events=False)` → `status="done"`). | `VERIFIED` |
| **Public không truy cập được file/job của phiên khác & không gọi được API Admin** | `app.py:3790–3818` (`/uploads`, `/results` kiểm tra `_public_session_owns_file`); `app.py:3992–4012` (`/api/jobs/<id>` kiểm tra `_public_session_owns_job` + lọc whitelist `_public_job_payload`); `app.py:4015–4018` (`/confirm-geometry` gọi `require_admin_api()`). | `VERIFIED` |
| **Admin monitoring thiếu geometry → `needs_confirmation`, không chạy ViolationEngine/DB** | `app.py:3691–3707`: khi `allow_persist and not context.is_violation_ready`, lưu `status="needs_confirmation"`, `phase="preliminary"`, `media_analysis_context`, `geometry_artifacts` và `return` ngay trước khi gọi `process_video()`. | `VERIFIED` |
| **Admin confirm API xác thực, tách `ADMIN_CONFIRMED`, lưu metadata, chạy lại từ frame 0, không chạm `camera_zones`** | `app.py:4015–4115`: kiểm tra `require_admin_api()`, kiểm tra `status in {"needs_confirmation", "ready_to_confirm"}`, `validate_confirmed_geometry()`, `confirm_media_context(..., confirmed_by=admin_username, confirmed_at=confirmed_at, geometry_source="admin_upload_confirmation")` → `decision_state="ADMIN_CONFIRMED"`, chạy lại `process_video(..., source_mode="upload", media_context_override=confirmed, persist_events=(runtime["mode"] == "monitoring" and confirmed.is_violation_ready))`, không có lệnh ghi nào vào bảng `camera_zones`. | `VERIFIED` |
| **Giao diện `/admin` (`templates/index.html`) cho phép Admin xác nhận geometry ngay trên trình duyệt** | `templates/index.html:441–450` chỉ hiển thị text `"Đang chờ Admin xác nhận hình học..."` và dừng polling; **không có panel/canvas/nút gọi `POST /api/jobs/<id>/confirm-geometry`** trong HTML/JS của `/admin`. | `NOT IMPLEMENTED` *(UI gap)* |
| **Kiểm tra trực tiếp bằng trình duyệt thật (Live Browser)** | Không thực hiện vì hệ thống không lưu mật khẩu Admin dạng plaintext trong DB (`admin_accounts` chỉ lưu hash), quy tắc audit cấm reset/tạo tài khoản hay sửa DB production, và chưa có dev server chạy cùng tài khoản test tách biệt. | `NOT VERIFIED` |

### 5.2. Điểm cần lưu ý thêm về concurrency nhỏ trong `confirm_upload_geometry`
- Tại `app.py:4079–4105`, thread `run_confirmed()` đọc `**(JOB_STATUS.get(job_id) or {})` bên ngoài `JOB_STATUS_LOCK` rồi mới truyền vào `_set_job_status()`. Không gây lỗi trong môi trường 1 worker CPU hiện tại nhưng nên gộp cập nhật khóa trong Phase sau nếu chạy đa luồng.

---

## 6. PI 3.2 Baseline Discovery (Kiểm tra E)

- **Trạng thái:** **`NOT FOUND` (`NOT IMPLEMENTED`)** — Hiện chỉ có kết quả và checkpoint của **YOLO11n+CBAM**; **KHÔNG có** bất kỳ checkpoint hay metrics nào của **YOLO11n gốc không CBAM**.

### 6.1. Bằng chứng rà soát toàn bộ workspace (READ-ONLY)
1. **Kiểm tra 16/16 file `.pt` tồn tại trong toàn bộ project** (`models/`, `training_results/`, `.codex_backups/`):
   - **16/16 file đều có `has_cbam=True`** khi tải và duyệt `m.modules()` bằng PyTorch:
     - `models/yoloA/best.pt`, `last.pt` → `yolo11n_cbam_vehicle_A.yaml` (`has_cbam=True`)
     - `models/yoloB/best.pt`, `yoloB_finetuned_v2.pt`, `training_results/yoloB/V2_finetune_30epochs/best.pt` → `yolo11n_cbam_traffic_light_B.yaml` (`has_cbam=True`)
     - `models/yoloC/best.pt`, `last.pt`, `.codex_backups/20261114_yolo_c_protection/models/yolo-B/best.pt` → `yolo11n_cbam_plate.yaml` (`has_cbam=True`)
     - `models/yoloD/best.pt`, `last.pt`, `epoch0..30.pt` → `yolo11n-seg-cbam.yaml` (`has_cbam=True`)
     - `.codex_backups/20261116_yoloB_v1_retired/best_v1.pt`, `last_v1.pt` → `yolo11n_cbam_traffic_light_B.yaml` (`has_cbam=True`)
2. **Kiểm tra toàn bộ `training_results/*` (chỉ có 5 thư mục huấn luyện CBAM):**

| Mô hình hiện có (Đều là CBAM) | File config / CSV | Cấu hình huấn luyện (`args.yaml`) | Best metrics trong `results.csv` |
|---|---|---|---|
| **YOLO-A (Vehicle + CBAM)** | `training_results/yoloA/results.csv` | `epochs=30, batch=8, imgsz=640, seed=42, opt=auto, lr0=0.01`, data Colab `/content/VehicleDataset_TrafficCamera_VN-7/data_train.yaml` | Ep 26: `P=0.6484, R=0.6238, mAP50=0.6593, mAP50-95=0.4755` |
| **YOLO-B V1 (Traffic Light + CBAM, retired)** | `training_results/yoloB/results.csv` | `epochs=40, batch=8, imgsz=640, seed=42`, data Colab `/content/dendo_ductai2-1/data_train_B.yaml` | Ep 2: `P=0.9963, R=0.9970, mAP50=0.9950, mAP50-95=0.6867` |
| **YOLO-B V2 (Traffic Light + CBAM, active)** | `training_results/yoloB/V2_finetune_30epochs/results.csv` | `epochs=30, batch=8, imgsz=640, seed=42, opt=AdamW, lr0=0.0005`, data Colab `/content/traffic_light_new/data_finetune_checked.yaml` | Ep 30: `P=0.9469, R=0.9154, mAP50=0.9526, mAP50-95=0.7150` |
| **YOLO-C (Plate + CBAM)** | `training_results/yoloC/results.csv` | `epochs=30, batch=8, imgsz=640, seed=42`, data Colab `/content/Traffic_AI_Graduation/datasets/yolo_b/merged/roboflow_clean_v1/data.yaml` | Ep 23: `P=0.9945, R=0.9882, mAP50=0.9948, mAP50-95=0.7020` |
| **YOLO-D (Stop-line Seg + CBAM, optional)** | `training_results/yoloD/results.csv` | `epochs=40, batch=8, imgsz=640, seed=42, opt=AdamW, lr0=0.001`, data Colab `/content/YOLO_D_dataset/data_721.yaml` | Ep 39: `Box mAP50=0.8249`, `Mask mAP50=0.6763, Mask mAP50-95=0.2665` |

3. **Kiểm tra thư mục `datasets/` cục bộ:** Chỉ tồn tại `datasets/test_videos/` (3 file video kiểm thử). **Không có dataset train/val/test dạng YOLO labels** ở máy cục bộ (toàn bộ đường dẫn dataset trong `args.yaml` nằm trên Google Colab `/content/...`).
4. **Kiểm tra tài liệu `docs/*.md`:** Các chữ "baseline" trong `docs/` chỉ đề cập "7-class legacy YOLO-A" hoặc "V1 baseline" (đều đã tích hợp CBAM), hoàn toàn không có bảng so sánh `YOLO11n gốc (không CBAM)` vs `YOLO11n+CBAM`.

### 6.2. Điều kiện thí nghiệm đối chứng bắt buộc cho Phase 4C (PI 3.2)
Để so sánh công bằng cho đề cương H02 (không dùng số liệu khác điều kiện):
- Cần lấy lại đúng bộ dataset gốc trên Google Drive/Colab (`VehicleDataset_TrafficCamera_VN-7`, `traffic_light_new`, `roboflow_clean_v1`, và tùy chọn `YOLO_D_dataset`) với **cùng split train/val/test**.
- Huấn luyện mô hình đối chứng **YOLO11n gốc (không CBAM)** (`yolo11n.pt` / `yolo11n.yaml` cho A/B/C; `yolo11n-seg.yaml` cho D nếu so sánh D) với **cùng siêu tham số** (`imgsz=640`, `batch=8`, `seed=42`, cùng `epochs`, `optimizer`, `lr0` như `args.yaml` tương ứng).
- Đo đồng bộ: `Precision`, `Recall`, `F1-score`, `mAP@0.5`, `mAP@0.5:0.95`, `Params`, `GFLOPs`, và `FPS` trên cùng phần cứng.

---

## 7. Protected Files SHA-256 (Kiểm tra F)

- **Trạng thái:** `VERIFIED` (**5/5 file khớp 100%**, không có bất kỳ biến đổi nào)

| Tài nguyên được bảo vệ | SHA-256 Kỳ vọng (Mốc trước Phase 4B) | SHA-256 Thực tế (Hiện tại) | Kết quả |
|---|---|---|---|
| `data/traffic_evidence.db` | `FF6956BB55D5ED62B9E0C586E0020D0FE0792F66C13ABE989D7AF780D607CEF7` | `FF6956BB55D5ED62B9E0C586E0020D0FE0792F66C13ABE989D7AF780D607CEF7` | **MATCH** |
| `models/yoloA/best.pt` | `576CABAF4DCC3DB58B2A675999BCE6552C31D5B14FE2ECC407186B03639E9CC7` | `576CABAF4DCC3DB58B2A675999BCE6552C31D5B14FE2ECC407186B03639E9CC7` | **MATCH** |
| `models/yoloB/best.pt` | `E1A3490112B73544AAAD8D0960C1C7D46185338B0A1FCAEED24D6CAA3A44C2F0` | `E1A3490112B73544AAAD8D0960C1C7D46185338B0A1FCAEED24D6CAA3A44C2F0` | **MATCH** |
| `models/yoloC/best.pt` | `41652FC8A0C83E675DF6F29F60E3F63746FB841C0BBA65F72BFCFD6045E9077D` | `41652FC8A0C83E675DF6F29F60E3F63746FB841C0BBA65F72BFCFD6045E9077D` | **MATCH** |
| `models/yoloD/best.pt` | `68575DF006A5D0A60693BD22418727D80735664545ECAFCFBA955F24E95AA066` | `68575DF006A5D0A60693BD22418727D80735664545ECAFCFBA955F24E95AA066` | **MATCH** |

---

## 8. Defects and Remaining Risks

| Mã | Mức độ | Mô tả lỗ hổng / Rủi ro | Trạng thái |
|---|---|---|---|
| **D-01** | **High** | **Chưa đạt ca dương tính thực tế tại đúng vạch dừng sơn trắng `y=470` trên `cctv_6s_h264.mp4`:** `models/yoloA/best.pt` mất phát hiện xe máy dưới bóng cây (`f=25..30`, `33..35`, `39..43`) gây đứt track. Event hiện có tại `y=260` là ranh crosswalk (intersection boundary / diagnostic line), không phải vạch dừng thực tế. | `ISSUE FOUND` |
| **D-02** | **High** | **Thiếu hoàn toàn Baseline YOLO11n không CBAM cho PI 3.2 (H02):** 0 checkpoint, 0 `results.csv`, 0 dataset cục bộ để thực hiện so sánh đối chứng YOLO gốc vs YOLO+CBAM. | `NOT IMPLEMENTED` |
| **D-03** | **Medium** | **Admin Confirm Geometry mới hoạt động ở Backend API, chưa có giao diện thao tác trên `/admin` (`templates/index.html`):** Khi upload ở chế độ `monitoring` dừng tại `needs_confirmation`, Admin trên trình duyệt chỉ thấy dòng thông báo tĩnh, chưa có form/canvas để gửi `POST /api/jobs/<id>/confirm-geometry`. | `NOT IMPLEMENTED` |
| **D-04** | **Medium** | **Chưa có ca vi phạm thực tế trên video thật sinh đủ cả 3 ảnh chứng cứ giải mã được kèm OCR đọc đúng biển số VN:** Trên `cctv_6s_h264.mp4`, biển xe máy ~10×6 px bị cháy sáng (`plate_crop_path=null`, `plate="UNKNOWN"`); trên `giao_thong_nga_tu.mp4` (benchmark độc lập), biển 2 dòng `59-K2 894.26` bị Tesseract đọc raw `"A59-12 89426"` → `UNKNOWN`. | `PARTIALLY VERIFIED` |
| **D-05** | **Medium** | **Lệch kỳ vọng UX nhẹ ở Public Analysis video:** `templates/index.html:112` ghi phân tích "phương tiện, trạng thái đèn và biển số", nhưng `process_video()` tắt OCR cho xe không vi phạm (`run_ocr=False`), nên video ở chế độ khách hiện trả 0 kết quả biển số (ảnh tĩnh vẫn đọc bình thường). | `ISSUE FOUND` |
| **D-06** | **Low** | **Sai lệch diễn đạt số test trong báo cáo Phase 4B trước đó:** Ghi "154 test Phase 3 + 21 kịch bản Phase 4B" dễ hiểu nhầm thành 175 trong khi thực tế là **170** test methods (154 + 16 methods gộp 21 kịch bản). | `ISSUE FOUND` *(đã giải trình tại Mục 2)* |
| **D-07** | **Low** | **Liên kết làn xe tải trái `93H-041.57` trên `Download.mp4`:** Vẫn ở trạng thái `NOT VERIFIED` do chưa có kiến trúc đa hành lang → đa đèn → đa stop-line. | `NOT VERIFIED` |
| **D-08** | **Low** | **Đọc `JOB_STATUS.get(job_id)` ngoài `JOB_STATUS_LOCK` trong `run_confirmed()` (`app.py:4079–4105`):** Rủi ro race nhỏ nếu mở rộng sang nhiều worker đồng thời. | `ISSUE FOUND` |

---

## 9. Phase 4B Final Verdict

- **Kết luận nghiệm thu Phase 4B:** **`CONDITIONAL PASS` (ĐẠT CÓ ĐIỀU KIỆN — ĐỦ ĐIỀU KIỆN KỸ THUẬT LÕI, CHƯA ĐỦ ĐIỀU KIỆN ĐÓNG TOÀN BỘ NGHIỆP VỤ THỰC TẾ & UI)**
- **Những phần đã `VERIFIED`:**
  1. Toàn vẹn dữ liệu & checkpoint bảo vệ (5/5 SHA-256 khớp 100%).
  2. Toàn bộ 170/170 unit & regression tests PASS (154 kế thừa + 16 methods mới bao phủ 21 kịch bản).
  3. Backend State Machine Upload (`Public analysis` độc lập vs `Admin monitoring` → `needs_confirmation` → `ADMIN_CONFIRMED` với `confirmed_by/at/source`, chạy lại từ frame 0, không sửa `camera_zones`).
  4. YOLO-B V2 trên `signal_roi` đã xác nhận giải quyết rõ ràng cụm đèn nhỏ trên `Download.mp4` (`0/31 → 29/31` frame bắt đúng pha `GREEN → YELLOW → RED`) và ổn định `95/96` frame `RED` trên `cctv_6s_h264.mp4`.
  5. Violation-Only OCR + `TrackCropBuffer` + Deskew nhẹ + Early-Exit (giảm OCR trên `cctv_6s_h264.mp4` từ `24` calls / `41.78s` xuống `0` calls cho xe không vi phạm; tăng tốc độ video lên `8.57 FPS`; early-exit 3 calls / `400ms` trên biển sạch chuẩn).
  6. `ViolationEngine` + `vehicle_journey_id` + `raw_metadata` đầy đủ + chống trùng qua `record_violation()` không đổi DB schema.
  7. Hai ca âm tính thực tế (`giao_thong_nga_tu.mp4` và `test_traffic.mp4`) đạt **0 vi phạm giả**.
- **Những điều kiện/giới hạn bắt buộc ghi nhận trung thực trước khi sang Phase 4C:**
  1. Ca dương tính `cctv_6s_h264.mp4` tại đúng vạch dừng `y=470` bị chặn bởi giới hạn recall bóng râm của `models/yoloA/best.pt`; event tại `y=260` chỉ mang ý nghĩa **intersection boundary / diagnostic verification**, không được báo cáo là "vượt vạch dừng thực tế tại `y=470`".
  2. Chưa có UI xác nhận hình học upload trên `/admin` (chỉ có Backend API) và chưa có live browser verification.
  3. Chưa có ca video thực tế nào hội tụ đủ cả vượt vạch dừng thật + biển số đủ nét để xác minh đồng thời cả 3 ảnh chứng cứ + OCR đúng biển VN trên cùng 1 event thực.
  4. Baseline YOLO11n không CBAM cho PI 3.2 hiện `NOT FOUND`.

---

## 10. Phase 4C Recommended Work Plan (Đề xuất — CHƯA TRIỂN KHAI)

1. **Gói 4C-1 — Thực nghiệm đối chứng PI 3.2 (YOLO11n gốc không CBAM vs YOLO11n+CBAM):**
   - Thu thập lại đúng dataset gốc từ Google Drive/Colab (`VehicleDataset_TrafficCamera_VN-7`, `traffic_light_new`, `roboflow_clean_v1`) và chốt split đánh giá cố định.
   - Huấn luyện YOLO11n baseline (không CBAM) cùng siêu tham số (`seed=42, imgsz=640, batch=8`, cùng `epochs/optimizer/lr0`).
   - Lập bảng so sánh chuẩn H02: `Precision`, `Recall`, `F1-score`, `mAP@0.5`, `mAP@0.5:0.95`, `Params`, `GFLOPs`, `FPS`.
2. **Gói 4C-2 — Đánh giá OCR Accuracy & Pipeline FPS theo H02:**
   - Xây dựng tập kiểm thử độc lập gồm các crop biển số thật (cả 1 dòng & 2 dòng có ground truth như `59-K2 894.26`, `93H-041.57`, `60K-377.66`...) để đo chính xác `Character Accuracy`, `Exact Plate Accuracy`, `UNKNOWN Rate`, và `OCR Latency` của Tesseract (đồng thời cân nhắc tiền xử lý cắt biên/tách 2 dòng cho biển xe máy Việt Nam nếu được phê duyệt).
3. **Gói 4C-3 — Khắc phục giới hạn thực tế & hoàn thiện UX Admin (nếu chủ đồ án phê duyệt):**
   - Bổ sung panel/canvas xác nhận hình học upload dành riêng cho `/admin` (ẩn hoàn toàn khỏi `/`) và thực hiện live browser test với tài khoản test trên DB tạm.
   - Đánh giá bổ sung 1 video thực tế rõ biển số vượt vạch dừng thật (hoặc cải thiện recall YOLO-A vùng bóng râm) để chứng minh end-to-end 100% cả 3 ảnh chứng cứ + OCR đúng định dạng VN.
   - Đồng bộ hóa mô tả UI ở `templates/index.html:112` với chính sách Violation-Only OCR cho video công khai.
