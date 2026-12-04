> **BÁO CÁO LỊCH SỬ (15/11/2026):** Tài liệu này mô tả profile/dataset YOLO-B ở giai đoạn chuẩn bị trước. Checkpoint runtime hiện tại là YOLO-B V2 ba lớp `green/red/yellow`, xem `models/yoloB/model_info.json`; không dùng class map/checkpoint lịch sử trong báo cáo này làm cấu hình runtime.

# Giai đoạn 3 — chẩn đoán YOLO-B và chuẩn bị dữ liệu fine-tune

Ngày chạy: 2026-11-15 (Asia/Bangkok)  
Runtime: `.venv\Scripts\python.exe`, Python 3.11.9, CPU-only, Ultralytics 8.4.208.

## Kết luận ngắn

Chưa đủ điều kiện fine-tune hoặc tích hợp production. Dataset Roboflow traffic-light có nhãn không tồn tại trong workspace: `training_results/yoloB/data_train_B.yaml` chỉ trỏ đến `/content/dendo_ductai2-1` trên Colab. Vì vậy không giả lập đánh giá 20–30 ảnh có ground truth.

Hai nguồn video cục bộ có đèn tín hiệu nhìn thấy rõ. Đã trích 24 ảnh trải đều toàn bộ thời lượng, giữ nguyên video gốc, ghi `video_source`, SHA256, frame index và timestamp. Tất cả 24 ảnh đều ở trạng thái `NEEDS_HUMAN_LABEL`; chưa gán RED/YELLOW/GREEN/UNKNOWN.

YOLO-B giữ nguyên tại `models/yoloB/best.pt`, chạy toàn frame `imgsz=640` trên 24 ảnh: 1 box yếu ở `conf=0.001716`, 0 box ở ngưỡng tin cậy `conf>=0.25`. Box yếu nằm lệch vùng đèn và không được xem là nhận diện thành công. Kết quả phù hợp với chẩn đoán Giai đoạn 2: crop đèn thủ công và toàn frame ở 640/960/1280 đều không có detection tin cậy.

## 1. Dữ liệu Roboflow và tình trạng kiểm chứng

| Hạng mục | Kết quả |
|---|---|
| Dataset traffic-light Roboflow trong workspace | **NOT AVAILABLE** |
| Đường dẫn trong YAML | `/content/dendo_ductai2-1` — đường dẫn Colab, không tồn tại cục bộ |
| Ảnh có nhãn thật được đánh giá | 0; bài kiểm tra 20–30 ảnh **NOT RUN** |
| Class ID bảo toàn | `0=do`, `1=unknown`, `2=vang`, `3=xanh` |
| Checkpoint dùng | `models/yoloB/best.pt`, SHA256 `90b8f439fa2d08bd485cd4713a58161876a9a1385de337f51308cca2a93f52b1` |

Các artifact huấn luyện hiện có chỉ là YAML/metrics/plots; không có thư mục traffic-light `train/valid/test` kèm ảnh và label. Archive `plate-detect.v1i.yolov11.zip` ở thư mục cha là dữ liệu biển số, không được dùng thay cho dataset đèn.

## 2. Kiểm tra trực quan và inference CCTV

### Nguồn và mẫu

| Nguồn | Video | Kích thước | FPS | Thời lượng | Mẫu |
|---|---|---:|---:|---:|---:|
| A | `datasets/test_videos/test_traffic.mp4` | 3840×2160 | 59.94 | 8.292 s | 12 |
| B | `uploads/03f9a57f860c4a179c6def130c5f275b_videoTest (1).mp4` | 768×576 | 16 | 17.563 s | 12 |

Mẫu được lấy theo các mốc đều trên toàn clip, loại frame gần như trùng bằng chữ ký ảnh. Video gốc không bị ghi đè; hash và metadata nằm trong [video_inventory.json](../results/integration_three_models/yolo_b_phase3/video_inventory.json). Manifest đầy đủ nằm trong [cctv_extraction_manifest.csv](../results/integration_three_models/yolo_b_phase3/cctv_extraction_manifest.csv) và danh sách chờ gán nhãn nằm trong [needs_human_label.csv](../results/integration_three_models/yolo_b_phase3/needs_human_label.csv).

Quan sát trực quan:

- Nguồn A có nhiều cụm đèn treo trên cao; frame đầu cho thấy đèn đỏ/xanh rõ bằng mắt, nhưng mỗi đèn chiếm vùng nhỏ so với ảnh 3840×2160.
- Nguồn B có cụm đèn đỏ ở phía trên và đèn dọc ở mép phải; frame đầu vẫn nhìn rõ trạng thái đèn, dù ảnh chỉ 768×576.
- Crop thủ công Giai đoạn 2 kích thước 600×400 đã phóng rõ cụm đỏ/vàng/xanh; crop này vẫn không được YOLO-B phát hiện ở 640/960/1280.
- Do đó “đèn quá nhỏ sau resize” là yếu tố có thể góp phần ở toàn frame, nhưng không giải thích đầy đủ việc crop thất bại. Domain shift hoặc khác biệt kiểu gán bbox/class là giả thuyết làm việc hợp lý hơn, chưa phải kết luận cuối vì dataset gốc và ground truth chưa có để đối chiếu. Không có bằng chứng trực tiếp cho lỗi tiền xử lý của Flask/app; phép thử này gọi checkpoint độc lập bằng Ultralytics.

### Bảng detection

| Tập kiểm tra | Số ảnh | Detection ở `conf=0.001` | Detection đạt `conf>=0.25` | Kết luận |
|---|---:|---:|---:|---|
| Nguồn A, toàn frame, `imgsz=640` | 12 | 1 | 0 | Box yếu, lệch vùng đèn |
| Nguồn B, toàn frame, `imgsz=640` | 12 | 0 | 0 | Không có ứng viên |
| Tổng | 24 | 1 | 0 | Không có nhận diện tin cậy |

Box duy nhất:

```text
sample: b10861283b_01
class: vang (ID 2)
confidence: 0.0017159291
bbox xyxy: [3079.31, 905.18, 3131.54, 1394.48]
image: 3840x2160
reliable_at_0_25: false
```

Đây là ứng viên confidence rất thấp, nằm ở vùng cột/biển bên phải chứ không trùng cụm đèn; không tính là nhận diện thành công. Bảng đầy đủ ở [yolo_b_cctv_detections.csv](../results/integration_three_models/yolo_b_phase3/yolo_b_cctv_detections.csv) và [yolo_b_cctv_frame_summary.csv](../results/integration_three_models/yolo_b_phase3/yolo_b_cctv_frame_summary.csv).

Ảnh kiểm tra:

- [Contact sheet ảnh đầu vào 24 mẫu](../results/integration_three_models/yolo_b_phase3/cctv_input_contact_sheet.jpg)
- [Contact sheet annotate ở `conf=0.001`](../results/integration_three_models/yolo_b_phase3/cctv_annotated_conf_0.001_contact_sheet.jpg)
- [Contact sheet annotate ở `conf=0.25`](../results/integration_three_models/yolo_b_phase3/cctv_annotated_conf_0.25_contact_sheet.jpg)
- [Frame 4K có box yếu](../results/integration_three_models/yolo_b_phase3/annotated_conf_0.001/b10861283b_01_frame_000000_t_0000.000.jpg)
- [Frame 768×576 có đèn rõ](../results/integration_three_models/yolo_b_phase3/cctv_samples/27cc634e03_01_frame_000000_t_0000.000.jpg)
- [Crop đèn thủ công Giai đoạn 2](../results/integration_three_models/yolo_b_diagnostics/frame_0000_manual_signal_crop.jpg)
- [Frame 4K với khung crop thủ công](../results/integration_three_models/yolo_b_diagnostics/frame_0000_with_manual_signal_crop_box.jpg)

## 3. Hàng đợi gán nhãn và đề xuất dataset V2

Hiện có **24 ảnh ứng viên**, nhưng **0 ảnh usable-for-training** cho đến khi người có thẩm quyền xác nhận nhãn. Người gán nhãn cần:

1. Vẽ bbox quanh từng cụm/đèn theo cùng quy ước với dataset Roboflow gốc.
2. Chọn đúng class ID `0/1/2/3`; nếu đèn nhìn thấy nhưng trạng thái không thể xác định thì chỉ dùng `unknown` khi quy ước dataset xác nhận đó là trường hợp cần gán class 1.
3. Để label rỗng cho ảnh không có object traffic-light, không biến “không thấy đèn” thành `unknown`.
4. Ghi chú che khuất, chói sáng, mưa/đêm, đèn LED kiểu dọc/treo và camera/nguồn video.

Phân chia đề xuất sau khi có nhãn:

- **Train theo nguồn:** nguồn A hoặc các video mới cùng camera sau khi QA nhãn.
- **Validation theo nguồn độc lập:** giữ trọn nguồn B hoặc một camera khác; không chia ngẫu nhiên frame liên tiếp của cùng video.
- **Independent test bắt buộc:** bổ sung ít nhất một camera/video chưa xuất hiện ở train/validation. Hiện workspace chỉ đủ hai nguồn cục bộ và chưa có ground truth nên chưa gán split chính thức.

Kế hoạch V2, chưa thực hiện:

- Bắt đầu từ `models/yoloB/best.pt`, ghi output sang thư mục run mới; không ghi đè checkpoint hiện tại.
- Giữ nguyên `nc=4` và mapping `0=do`, `1=unknown`, `2=vang`, `3=xanh`.
- Ghép lại dataset Roboflow gốc với ảnh CCTV đã QA, cân bằng theo class/camera/điều kiện sáng; giữ source-level train/validation/test.
- Đánh giá per-class precision/recall/mAP, kích thước bbox, calibration confidence và một bảng review CCTV thủ công. Chỉ xem xét tích hợp khi validation độc lập và video có ground truth đều đạt tiêu chí đã duyệt.
- Không bắt đầu train trong Giai đoạn 3 này.

## 4. Bảo vệ project và trạng thái kiểm thử

| Hạng mục | Trạng thái |
|---|---|
| `app.py`, Web, module xử lý chính | Không sửa |
| YOLO-A/B/C checkpoint | Không sửa; hash sau chạy khớp hash trước |
| Production SQLite | Không mở ghi; hash sau chạy `e6d76baf07321eedef3e42a38ab76a2ef5dac4117a2d8af688ba7a7269dfc33a` khớp trước |
| Regression suite Giai đoạn 2 | **PASS — 35/35**; đã chạy trên temporary DB độc lập |
| Harness trích mẫu/inference | **PASS** — script compile, manifest 24 ảnh, inference hoàn tất |
| YOLO-B nhận diện tin cậy trên CCTV | **FAIL / chưa đạt** |
| Đánh giá 20–30 ảnh Roboflow có nhãn | **NOT RUN** — dataset không có cục bộ |
| Video red-light có ground truth | **NOT RUN** |
| Fine-tune V2 | **NOT RUN** |

Hiệu năng riêng của lần chuẩn bị dữ liệu: 24 ảnh ở `imgsz=640` hoàn tất trong khoảng 4.34 s, tương đương khoảng 5.53 ảnh/s trên CPU. Đây là throughput batch chẩn đoán, không thay thế phép đo pipeline Giai đoạn 2 là 4.335 FPS.

## Blocker còn lại trước fine-tune/tích hợp

1. Cần cung cấp dataset Roboflow traffic-light gốc hoặc đường dẫn local có ảnh/label để đánh giá 20–30 ảnh phân tầng theo bốn class.
2. Cần người duyệt gán nhãn cho 24 ảnh hiện có và bổ sung dữ liệu từ ít nhất một camera/video độc lập; hiện chưa có ảnh nào được phép coi là ground truth.
3. Cần xác nhận quy ước bbox (mỗi đèn hay cả cụm) và semantics của class `unknown` so với dataset gốc.
4. Sau V2 mới được benchmark lại YOLO-B, signal smoothing, gating YOLO-C/OCR và video vượt đỏ có ground truth.
5. Các blocker Giai đoạn 2 vẫn còn: CPU throughput thấp, seed `camera_zones` có regression ghi lặp cần xử lý production riêng, và runtime Flask hiện vẫn là legacy hai model.

**Kết luận:** Giai đoạn 3 đã tạo được hàng đợi dữ liệu có provenance và bằng chứng trực quan cho chẩn đoán, nhưng chưa tạo dataset huấn luyện hợp lệ, chưa train, chưa đổi checkpoint và chưa đủ bằng chứng để tích hợp production.
