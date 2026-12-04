# TASK 33C — KIỂM CHỨNG PHÁT HIỆN BIỂN SỐ Ô TÔ & OCR (OCR AND PLATE VALIDATION)

**Script chẩn đoán:** `reports/task33c_closure/diag_car_plates.py`, `reports/task33c_closure/test_tight_plate_ocr.py`  
**Thư mục tạm ASCII đã vá:** `D:\traffic_ai_tmp` (`0` lỗi `ocr_exception` / `OCR_UNAVAILABLE`).

---

## 1. Bảng đo đạc trực tiếp các mẫu ô tô trong workspace

| Mẫu kiểm thử | Độ phân giải nguồn | Kích thước xe (YOLO-A) | Crop biển số YOLO-C (W×H) | Biển số thực bên trong (W×H) | Chiều cao ký tự (~px/dòng) | Raw OCR (Tesseract) | Normalized Output | Trạng thái / Nguyên nhân |
|---|---:|---:|---:|---:|---:|---|---|---|
| Ảnh `61K-102.75` (`car0`) | `858×611` | `120×122` (`conf=0.927`) | `59×30` (`conf=0.595`) | `~28×15` | `7–8 px` | `LL` (`conf=0.19`) | `UNKNOWN` | Dưới ngưỡng vật lý Tesseract (`<16 px/char`); ảnh tĩnh giao lộ cũng bị Event Gate khóa |
| Video `398` (`T5`, `f48` lớn nhất) | `1280×720` | — | `88×44` | Mờ nén H.264 | Không tách nét | `3328` (E2E) | `UNKNOWN` | Mờ/nhòe nặng, không đọc được bằng mắt thường (`invalid_vn_plate_format`) |
| Video `410` (`T2`, `f70`) | `1280×720` | — | `None` (`0` box) | Cháy sáng trên `"TẬP LÁI"` | Không thấy nét | `UNKNOWN` | `UNKNOWN` | `no_plate_detected_on_best_crops` (đã loại biển phụ xanh `"TẬP LÁI"`) |
| Video `428` (`T1`, `f66` lớn nhất) | `1280×720` | — | `61×32` | Mờ chuyển động | Không tách nét | `AL` (E2E) | `UNKNOWN` | Mờ/nhòe nặng, không đọc được bằng mắt thường (`invalid_vn_plate_format`) |
| Video `Hàng loạt...mp4` (`f300`) | `908×510` | `136×148` | `78×46` (`conf=0.258`) | `~27×16` | `7–8 px` | `CE` (`conf=0.66`) | `UNKNOWN` | Dưới ngưỡng vật lý Tesseract (`<16 px/char`) |

## 2. Đối chứng khả năng OCR khi biển số đạt độ phân giải vật lý (`>= 18–20 px/ký tự`)

Trên cùng pipeline **YOLO-C + CBAM + Tesseract OCR (`D:\traffic_ai_tmp`)**, không thay đổi trọng số và không bịa ký tự:
- `20A-155.46` / `20AK-025.57` (ảnh cận cảnh đủ nét, đã kiểm chứng Task 32B/33B): **Exact Match** (`format_valid`, `0% FAR`).
- `59K2-894.26` (`51×42 px` sắc nét từ `giao_thong_nga_tu.mp4`, Task 33B): **Exact Match `59K2-894.26`** (`0% FAR`).

## 3. Bằng chứng ảnh crop lưu trữ

Các ảnh crop thực tế làm bằng chứng cho hội đồng:
- `reports/task33c_closure/crops/61K_car0_plate_59x30.png`
- `reports/task33c_closure/crops/398_rank0_f48_88x44.png`
- `reports/task33c_closure/crops/428_rank0_f66_61x32.png`
- `reports/task33c_closure/crops/hang_loat_rank0_f300_78x46.png`

## 4. Cải tiến hiển thị bằng chứng OCR trên Web UI (`templates/index.html`)

- Bảng kết quả vi phạm (`STT | Thời gian | Phương tiện | Biển số | Chứng cứ`) nay hiển thị **đồng thời ảnh crop phương tiện và ảnh crop biển số (`ev.plate_crop_path`)** khi có.
- Khi `plate == "UNKNOWN"`, hiển thị ghi chú trung thực ngay dưới ô biển số (`Biển nhỏ/mờ (chưa đủ rõ cho OCR)` hoặc `Không phát hiện rõ biển số`), đồng bộ 100% với bản ghi SQLite.
