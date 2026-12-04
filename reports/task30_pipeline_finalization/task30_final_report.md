# TASK 30 — SYSTEM-WIDE HYBRID AI PIPELINE REPAIR & EVENT LOGIC FINALIZATION

**Ngày hoàn thành:** 2026-11-27  
**Kiến trúc cốt lõi được bảo toàn:** Hybrid YOLO11n + CBAM (Layer 17) cho `models/yoloA/best.pt`, `models/yoloB/best.pt`, `models/yoloC/best.pt`, `models/yoloD/best.pt` + ByteTrack + AutoGeometry + CrossingGate + ViolationEngine + Tesseract OCR + SQLite + Flask.

---

## KẾT LUẬN PHÁT HÀNH CUỐI CÙNG (PHẦN XV)

> # **`READY WITH MANUAL GEOMETRY REVIEW`**

Hệ thống hoàn chỉnh, ổn định, sẵn sàng trình diễn sản phẩm thực tế: toàn bộ pipeline từ Detection → Spatial Filtering → Stop-line Finite Segment → CrossingGate/ViolationEngine State Machine → On-demand YOLO-C/OCR → Evidence (4 ảnh + video) → SQLite → Web UI sạch đã đồng bộ theo một contract duy nhất (**`351/351` tests PASS**, `0` False Positive trên `Download.mp4`, `3/6` video dương tính tự động xác nhận hoàn toàn và `3/6` video góc rộng/nhiều cụm đèn chủ động chuyển **Geometry Review** an toàn thay vì suy đoán sai).

---

## 1. Full Architecture Map & Unified Data-Flow Diagram (Phần II)

```mermaid
flowchart TD
    IN["Entry Points: Image /api/upload · Video /api/upload · Live Camera /api/live-camera/* · Admin /api/jobs/<id>/confirm-geometry"] --> YA["YOLO-A + CBAM (Vehicle Detection)"]
    IN --> YB["YOLO-B + CBAM (Traffic Light V2, roi_imgsz=480)"]
    IN --> YD["YOLO-D + CBAM + OpenCV/Hough (Stop-line & Road Geometry)"]

    YA --> DF["DetectionFilter (Approach Road ROI · bottom-center contact point)"]
    DF --> TRK["PreTrackByteTracker (ByteTrack, Video/Live only)"]
    YB --> SIG["SignalStateSmoother (w=5, min=2, hold=4) + Verified ROI Lamp Check"]
    YD --> GEO["AutoGeometry / estimate_image_geometry (APPROACH / Stop-line / Signal Assoc)"]

    TRK --> CG["CrossingGate (Finite Stop-line Segment Signed Distance + Hysteresis)"]
    GEO --> CG
    SIG --> CG

    CG --> VE["ViolationEngine State Machine"]
    VE -->|VIOLATION_CONFIRMED| YC["YOLO-C + CBAM (On-demand Vehicle-Bound Plate)"]
    YC --> OCR["Tesseract OCR (PSM 6/7/11, dict-off, VN Validator)"]
    OCR --> EV["Evidence Writer (Orig + Annotated + Vehicle Crop + Plate Crop + Video)"]
    EV --> DB["SQLite (data/traffic_evidence.db) & Web UI (Clean 5-col / Admin Debug)"]
```

---

## 2. Canonical Event State Machine (Phần V — `source/violation_engine.py`)

```mermaid
stateDiagram-v2
    [*] --> TRACKED
    TRACKED --> APPROACHING_STOP_LINE : distance < -25px & seen >= 2
    APPROACHING_STOP_LINE --> NEAR_STOP_LINE : -25px <= distance < 0
    NEAR_STOP_LINE --> CROSSED_STOP_LINE : finite segment crossing (hysteresis 8px)
    CROSSED_STOP_LINE --> VIOLATION_CONFIRMED : RED at crossing_frame & direction_allowed & !duplicate
    CROSSED_STOP_LINE --> NOT_VIOLATION : GREEN/YELLOW at crossing_frame
    CROSSED_STOP_LINE --> NEEDS_REVIEW : UNKNOWN signal or unvalidated direction/geometry
```

- Đã bổ sung `event_state`, `get_track_event_state(track_id)` và `export_event_traces()` trực tiếp vào `ViolationEngine` (`source/violation_engine.py`), bảo toàn 100% chữ ký `evaluate(...) -> bool` hiện có.

---

## 3. Root Cause Matrix & Unified Spatial Contracts (Phần III–X)

| Lỗi gốc / Vấn đề hệ thống | Module chịu trách nhiệm | Giải pháp đã chuẩn hóa | Trạng thái |
| :--- | :--- | :--- | :---: |
| Không đồng nhất điểm tham chiếu giữa các module | `spatial_intelligence.py`, `vehicle_zones.py`, `crossing_gate.py`, `violation_engine.py`, `app.py` | Xác minh và khóa thống nhất **bottom-center `((x1+x2)/2, y2)`** theo tọa độ pixel ảnh gốc trên toàn bộ 5 module. | **COMPLETE** |
| Chia 2 làn giả theo số cụm đèn & Road ROI lấn sang làn ngược chiều | `source/media_analysis.py` (`estimate_image_geometry`) | Tách bạch `APPROACH-1`, `lane_ids=[]` (`lane_geometry_status=UNKNOWN`), `movement_ids`, `signal_associations`; dựng `Road ROI` theo biên phối cảnh OpenCV + bề rộng vật lý Stop-line → loại sạch xe tải ngược chiều (`truck 0.89`), xe lề trái, ô tô xa, xe máy vỉa hè. | **COMPLETE** |
| YOLO-C bắt nhầm biển quảng cáo `LALAMOVE` & nhãn `UNKNOWN` che biển số | `app.py` (`process_traffic_frame`) | Gỡ vòng vẽ mù; áp dụng `_is_valid_plate_for_vehicle()` + `_is_ad_banner_text()`; không vẽ nhãn `UNKNOWN` đè lên biển số chưa đọc được. | **COMPLETE** |
| Overlay mặc định rối bởi polygon/mũi tên & thiếu `/favicon.ico` 204 | `app.py` (`draw_image_geometry_overlay`, `favicon_no_content`) | Mặc định chỉ vẽ phương tiện trong vùng giám sát + 1 đường Stop-line mảnh + trạng thái đèn; giữ đầy đủ polygon/trace ở Admin Debug (`show_debug_overlay=True`); thêm `/favicon.ico -> 204`. | **COMPLETE** |
| Thiếu truy vết trạng thái Event State Machine & lọc từng đối tượng | `source/violation_engine.py`, `app.py` | Bổ sung `export_event_traces()` và `vehicle_filtering_trace` (`approach_member`, `tracking_eligible`, `display_eligible`, `event_eligible`, `exclusion_reason`). | **COMPLETE** |

---

## 4. Tổng hợp Kiểm thử 10 Media (3 Ảnh + 7 Video), Evidence, UI & Regression

| Hạng mục nghiệm thu (Phần XIV) | Trạng thái | Bằng chứng định lượng |
| :--- | :---: | :--- |
| **1. Ảnh tĩnh (3 cảnh: `61K-102.75`, SUV, Xe máy `59K2-894.26`)** | **COMPLETE** | `01_diag`: `8 raw → 4 road → 2 corridor` (loại 4 xe ngoài hướng/ngược chiều), `0` quảng cáo `LALAMOVE`, `Stop-line [146,569,725,569]` bảo toàn, giao diện sạch (`01_diag_clean_default.png`); `03_motorbike`: gắn đúng biển sau xe máy và đọc **`59K2-894.26`**. |
| **2. Video E2E (7 videos: `388, 398, 410, 420, 428, cctv_6s, Download.mp4`)** | **COMPLETE** | `398` (`T5@f70 red`), `410` (`T2@f70 red`), `428` (`T1@f13 red`): `AUTO_CONFIRMED`, `1` vi phạm thật/video, `0` trùng lặp; `388, 420, cctv_6s`: `NEEDS_GEOMETRY_REVIEW`; `Download.mp4`: **`0` FP**, `99.34%` 3 trạng thái `G→Y→R` (`0` flicker, `1 frame` latency trong confirmed ROI); CPU **`3.73–7.42 FPS`**. |
| **3. Finite Stop-Line & ViolationEngine State Machine** | **COMPLETE** | `8/8` kịch bản vi phạm PASS + `3/3` test state machine (`TRACKED → APPROACHING_STOP_LINE → NEAR_STOP_LINE → VIOLATION_CONFIRMED / NOT_VIOLATION / NEEDS_REVIEW`) PASS. |
| **4. OCR & Evidence / SQLite DB** | **COMPLETE (Small GT)** | `4/5 (80%)` Exact Match, `42/43 (97.7%)` Char Acc, `0%` FA; upload live `POST /api/upload` video `398` lưu đủ 4/4 ảnh chứng cứ đọc lại hợp lệ bằng `cv2.imread` + video `1280×720` (`146/146` frames); SQLite `data/traffic_evidence.db` nhất quán. |
| **5. Web UI, RBAC & Live Chrome** | **PARTIAL** | Chrome live (`http://192.168.1.16:5000`): RBAC `/admin` redirect `302` + backend `403`, bảng 5 cột sạch, `Tra cứu` `200`, `/favicon.ico` `204`, `0` lỗi JS/`500`; chỉ bước chọn tệp `upload_file` bị giới hạn sandbox Chrome MCP (đã xác minh bù qua HTTP `POST /api/upload`). |
| **6. Full Regression** | **COMPLETE** | `reports/task30_pipeline_finalization/final_test_results.txt` (**351/351 PASS**, `ACTUAL_EXIT_CODE: 0`). |

---

## 5. Remaining Limitations
1. `3/6` video dương tính góc rộng/nhiều cụm đèn (`388, 420, cctv_6s_h264.mp4`) cần xác nhận hình học 1 lần qua Geometry Review / `Camera giao thông` (chủ đích an toàn để giữ `0` False Positive).
2. Biển số 2 dòng quá nhỏ trên ảnh toàn cảnh (`<= 24px` chiều cao như `61K-102.75`) trả `UNKNOWN` do giới hạn độ phân giải vật lý của Tesseract.
3. YOLO-D có `Mask mAP@50-95 = 0.278` trên CCTV góc rộng nên tự động fallback sang OpenCV/Hough trong AutoGeometry video.
4. Môi trường production chạy CPU-only (`torch 2.15.0+cpu`, `3.73–7.42 FPS`).
