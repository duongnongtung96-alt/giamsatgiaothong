# TASK 33C — NGHIỆM THU 6 VIDEO CHÍNH THỨC & KẾT LUẬN END-TO-END DEMO

**Nguồn dữ liệu:** `datasets/test_videos/` (6 video chính thức)  
**Kịch bản chạy:** `reports/task33c_closure/verify_admin_and_6videos.py` — gọi trực tiếp endpoint Admin `POST /api/upload` (`mode="monitoring"`, `camera_id="CAM-01"`) + polling `GET /api/jobs/<job_id>` trên DB cô lập `reports/task33c_closure/task33c_e2e_isolated.db`.  
**Dữ liệu JSON gốc:** `reports/task33c_closure/verify_admin_and_6videos.json`.

---

## 1. Kết quả nghiệm thu tách bạch từng chỉ số trên 6 video chính thức

| Video (`datasets/test_videos/`) | Upload HTTP | Trạng thái Job | Xác nhận vi phạm | Phương tiện / Track | Crossing Timestamp | Phát hiện biển số (YOLO-C) | OCR Exact Match | Bộ chứng cứ (4 thành phần) | Lỗi nội bộ |
|---|---:|---|---:|---|---:|---|---|---|---:|
| `1795532625388_...mp4` | `200` | `needs_confirmation` | `0` (Fail-closed) | — | — | Gated OFF | N/A | N/A | `0` |
| `1795532625398_...mp4` | `200` | `done` | **`1`** | `car` (`T5`) | `2.505s` | Có (`plate_crop=True`) | `UNKNOWN` (mờ H.264) | **`4/4`** (orig, annot, veh, plate) | `0` |
| `1795532625410_...mp4` | `200` | `done` | **`1`** | `car` (`T2`) | `2.437s` | Không (`0` box trên biển lóa) | `UNKNOWN` | **`3/4`** (orig, annot, veh) | `0` |
| `1795532625420_...mp4` | `200` | `needs_confirmation` | `0` (Fail-closed) | — | — | Gated OFF | N/A | N/A | `0` |
| `1795532625428_... - Copy.mp4` | `200` | `done` | **`1`** | `car` (`T1`) | `0.446s` | Có (`plate_crop=True`) | `UNKNOWN` (mờ chuyển động) | **`4/4`** (orig, annot, veh, plate) | `0` |
| `Download.mp4` | `200` | `needs_confirmation` | `0` (Fail-closed) | — | — | Gated OFF | N/A | N/A | `0` |

### Tóm tắt định lượng
- **Tỷ lệ upload & xử lý không lỗi nội bộ:** **`6/6` (`100%`)**, `0` lỗi HTTP `500`, `0` lỗi `ENOSPC`, `0` lỗi `WinError 5`.
- **Tỷ lệ video tự động xác nhận vi phạm (`AUTO_CONFIRMED`):** **`3/6`** (`398`, `410`, `428`) — khôi phục hoàn toàn từ trạng thái `2/5` lỗi trước đó.
- **Tỷ lệ video fail-closed an toàn (`NEEDS_CONFIRMATION`):** **`3/6`** (`388`, `420`, `Download.mp4`), `0` False Positive.
- **Tỷ lệ bằng chứng đầy đủ (không bịa crop):** `398` (`4/4`), `428` (`4/4`), `410` (`3/4` — giữ nguyên `plate_crop=False` vì biển trắng lóa sáng, không tự tạo crop giả).

---

## 2. Đánh giá tiêu chí `ONE_COMPLETE_END_TO_END_DEMO` (Video ô tô)

- **Trạng thái:** **`ONE_COMPLETE_END_TO_END_DEMO = FAIL (BLOCKED BY INPUT VIDEO RESOLUTION)`**
- **Lý do trung thực:**
  - Các video ô tô trong workspace (`398`, `410`, `428`) hoàn thành **14/15 bước** trong chuỗi E2E đủ 4 mô hình Hybrid YOLO11n + CBAM (Upload `200` → Pha 0 `YOLO-D + YOLO-A + YOLO-B` thiết lập Stop-line & Monitoring Region → Pha 1 `YOLO-A + CBAM` → Spatial Filtering → `ByteTrack` → `YOLO-B + CBAM` → `CrossingGate` → `ViolationEngine` → Event-gated `YOLO-C + CBAM` → Evidence 4/4 → SQLite → Web UI).
  - Tuy nhiên, **bước 15 (Exact Ground-Truth Car Plate OCR)** chưa đạt vì **không có video ô tô vượt đèn đỏ nào trong workspace có độ phân giải biển số đủ rõ (`>= 18–20 px/ký tự`, ~`>= 90×45 px` vùng biển sắc nét)** để Tesseract OCR đọc chính xác 100% ký tự.
  - Theo cam kết trung thực khoa học của Task 33C, hệ thống **không bịa biển số, không ghép video, không dùng dữ liệu giả**; để đạt `ONE_COMPLETE_END_TO_END_DEMO = PASS` cho ô tô, cần bổ sung 1 video thực tế góc camera gần hơn (biển số ô tô rõ nét `>= 90×45 px`) hoặc tích hợp mô hình neural OCR chuyên dụng cho biển số độ phân giải thấp ở hướng phát triển tiếp theo.
