> **BÁO CÁO SỬA VIDEO LỊCH SỬ (15–16/11/2026):** Kết quả 59/59 và các lần chạy video ghi dưới đây là lịch sử, không phải xác nhận end-to-end cho bản hiện tại. Xem [CURRENT_PROJECT_AUDIT](CURRENT_PROJECT_AUDIT_20261119.md) để biết giới hạn kiểm thử mới nhất.

# Sửa luồng MP4 và tích hợp A/B/C — kết quả kiểm thử
Ngày kiểm thử: 15–16/11/2026 (Asia/Bangkok). Phạm vi: sửa chức năng MP4, cấu hình vùng, runtime ba model và chứng cứ; không train/fine-tune, không thay weights, không đổi Tesseract hay thiết kế lại Web.

## Kết luận
Luồng **upload MP4 → job → polling → A/B/C + ByteTrack + Tesseract → MP4 H.264 → kết quả/tải/phát/tua** đã chạy được trên clip thật. B không có detection vẫn trả UNKNOWN, giữ kết quả xe/biển số và không tạo vi phạm thiếu căn cứ.

**59/59 unittest PASS**. Đầu ra thật được giải mã toàn bộ frame. Chưa nghiệm thu chất lượng B, độ chính xác toàn hệ thống, vượt đỏ thực có ground truth hoặc RTSP/realtime.

## 1. Nguyên nhân và sửa đổi có bằng chứng

| Mức độ | Vấn đề xác nhận | Sửa và kiểm chứng |
|---|---|---|
| High | Backend legacy nạp `models/yolo-B/best.pt` không tồn tại; cùng clip 4K dừng sau 0,893 s | Tái hiện trước sửa trong [baseline](../results/video_repair/baseline/api_verification.json). Chuyển sang vai trò A/B/C bằng config tập trung; giữ legacy rollback |
| High | OpenH264 DLL không nạp được; FFmpeg có sẵn nhưng không ở PATH. Native MP4 không đồng nghĩa HTML5 phát được | Tìm FFmpeg 7.1 trong bản Python gốc; chuyển libx264/yuv420p/faststart, giữ nguyên kích thước và số frame. Dùng đúng file cuối trong result_url; fallback có cảnh báo/tải xuống |
| High | Đọc CAM-01 gọi init và thêm seed không có UNIQUE, che phiên bản cấu hình vừa lưu | Seed bằng INSERT ... WHERE NOT EXISTS. Không thêm UNIQUE, không xóa/sửa lịch sử. Test CAM-01 thất bại trước sửa, đạt sau sửa |
| High | Signal smoother giữ RED cũ khi mẫu mới GREEN | Không trả trạng thái thắng phiếu nếu mâu thuẫn mẫu hiện tại; UNKNOWN xóa lịch sử. Có test tái hiện và hồi quy |
| Medium | Crossing chỉ so hai frame kề nhau nên bỏ sót xe qua vùng hysteresis chậm | Theo dõi tiếp cận → cắt vạch → xác nhận qua biên; giữ tín hiệu lúc cắt vạch, không hồi tố RED; reset khi mất tính liên tục thời gian |
| High | Ghi ảnh chứng cứ không kiểm tra kết quả; timestamp clip đặt vào trường ngày giờ | Kiểm tra ghi/giải mã ảnh, hỗ trợ đường dẫn Unicode. Chỉ lưu DB sau khi ảnh hợp lệ; lưu riêng frame/timestamp tương đối và thời gian ghi nhận |
| Medium | OCR lặp nhiều biến thể, tái dùng kết quả không ghi rõ nguồn; phiếu lặp có thể vượt qua sàn confidence | Tính biến thể một lần/crop, cache theo track trong từng job có cooldown, giữ crop/frame/bbox nguồn OCR. OCR dưới 0,55 luôn UNKNOWN dù nhiều biến thể cùng chuỗi |

Frontend gửi đúng `POST /api/upload`, trường `source_file`; không phải lỗi lệch endpoint. Đã bổ sung timeout request, retry polling có giới hạn/nút kiểm tra lại, hiển thị lỗi 400/413/429 và lỗi job; không để khung trống như thành công khi codec lỗi. Tiến độ phân biệt chờ lock, xử lý frame và chuyển codec. Giới hạn vẫn 512 MiB, 180 giây/10.800 frame, tối đa 2 job; không đổi âm thầm.

Lần thử VP8/WebM ban đầu đọc được bằng OpenCV nhưng trình duyệt báo demux error: **không được tính PASS xem trực tiếp**. Bằng chứng phát trực tiếp cuối cùng dùng H.264.

## 2. Runtime thực tế và file thay đổi

| Vai trò | Checkpoint / lớp thật |
|---|---|
| vehicle_detector — YOLO-A | `models/yoloA/best.pt`: bus, car, motorbike, truck |
| traffic_light_detector — YOLO-B | `models/yoloB/best.pt`: 0=do, 1=unknown, 2=vang, 3=xanh |
| plate_detector — YOLO-C | `models/yoloC/best.pt`: license_plate |
| Tracking / OCR | ByteTrack chỉ cho phương tiện; Tesseract 5.5.3.20260724 |

`motorbike` chuẩn hóa thành `motorcycle` cho nghiệp vụ, đồng thời giữ raw_class_name và class_id gốc. Detection dùng bbox XYXY pixel trên frame nguồn, source/session, frame index, timestamp giây và track ID khi có. Model lỗi nạp/class/CBAM sẽ báo lỗi cụ thể, không giả thành UNKNOWN. Không yêu cầu last.pt.

Các file chính đã sửa:
- [app.py](../app.py): tích hợp vào pipeline sẵn có, job/lock/resource, codec/result URL, OCR/cache, cấu hình seed, ảnh/chứng cứ và timing; không tạo pipeline production thứ hai.
- [source/model_config.py](../source/model_config.py): đường dẫn và vai trò, class mapping, legacy rollback.
- [source/detection_types.py](../source/detection_types.py): raw class và hệ tọa độ nguồn.
- [source/violation_engine.py](../source/violation_engine.py): crossing nhiều frame và tín hiệu fail-safe.
- [templates/index.html](../templates/index.html): trạng thái upload/polling/codec, bảng kết quả tương thích, thời gian video riêng với ngày giờ; giữ bố cục.
- [tests/_test_support.py](../tests/_test_support.py), [tests/test_app_basic.py](../tests/test_app_basic.py): cô lập DB/upload/output từ trước import, cập nhật kỳ vọng vai trò.
- Test mới: [camera config](../tests/test_camera_config.py), [video delivery](../tests/test_video_delivery.py), [three-model runtime](../tests/test_three_model_runtime.py), [temporal sequences](../tests/test_temporal_evidence.py), [evidence persistence](../tests/test_evidence_persistence.py).
- [Harness kiểm thử web](../tests/integration_three_models/verify_web_video.py) và [config test-only](../tests/integration_three_models/configs/video_acceptance_zone.json).

Môi trường thực: Python 3.11.9 trong .venv; Flask 3.1.3, Torch 2.15.0+cpu, OpenCV 5.0.0.93, NumPy 2.4.6, Ultralytics 8.4.208, pytesseract 0.3.13. OpenCV/NumPy hiện cài khác pins trong requirements; không cài/nâng/hạ dependency trong nhiệm vụ này. FFmpeg có sẵn ở Python311/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v7.1.exe; không tải binary mới.

Mặc định runtime nay là `three_models` theo yêu cầu nhiệm vụ này. Có thể chọn `TRAFFIC_AI_MODEL_MODE=legacy`; legacy giữ vai trò A cũ kiêm đèn, C làm plate fallback khi B biển số cũ thiếu. Các biến `TRAFFIC_AI_VEHICLE_MODEL`, `TRAFFIC_AI_TRAFFIC_LIGHT_MODEL`, `TRAFFIC_AI_PLATE_MODEL` cấu hình thay thế rõ ràng; đường dẫn sai không fallback âm thầm.

## 3. Video thật, API và trình duyệt

| Ca | Kết quả thực |
|---|---|
| Clip ban đầu `datasets/test_videos/test_traffic.mp4`, 3840×2160, 8,292 s | 497/497 frame decode; 5.898 lượt detection xe, B=0, 541 lượt detection plate. Đây là lượt/frame, không phải số xe/biển số độc lập |
| CCTV 6 giây, 768×576, 16 FPS | 96/96 frame decode; 304 lượt xe, B=0, 223 lượt plate; 9 track trong bảng; tất cả biển số chưa chắc giữ UNKNOWN |
| Clip bầu trời thật crop từ video 4K, 5 s | 300/300 frame, zero detection và kết quả rỗng vẫn trả MP4. Dùng conf_a/conf_b=0,95 riêng cho ca này; web mặc định vẫn 0,35/0,25 |
| Monitoring CCTV với vạch/ROI test-only được bật | 96 frame, 304 lượt xe, 96 UNKNOWN, C/OCR không gọi, 0 hồ sơ; hoàn tất khoảng 14,615 s |
| Ảnh JPEG thật crop đèn từ Giai đoạn 2 | API done, ảnh kết quả; không có kết luận crossing từ ảnh tĩnh |
| File MP4 hỏng có sẵn trong results/web_outputs | Browser hiển thị lỗi giải mã, nút xử lý/chọn file được mở lại |

CCTV 6 giây được trích từ frame 0–95 của video nguồn cục bộ trong uploads, không resize, không tạo nội dung giả; có [provenance](../results/video_repair/inputs/cctv_6s.json). Bản H.264 chỉ đổi codec để kiểm tra trình duyệt. Crop bầu trời là vùng [0,0,640,240] của clip 4K, 5 giây đầu; không thay video gốc.

**Đã kiểm tra bằng trình duyệt Chromium/Electron thật của VS Code:** chọn file, gửi form, polling tiến độ, bảng kết quả, MP4 H.264 nạp đủ metadata/frame, tua tới 2 giây và phát bằng phím Space (currentTime 1 → 3,475294 s, paused=false, không media error). Browser nền có chính sách tự pause để tiết kiệm điện; đây không phải codec/inference lỗi. Chưa kiểm tra Edge/Chrome ngoài VS Code hoặc thiết bị di động.

Bằng chứng:
- [Ảnh giao diện kết quả MP4](../results/video_repair/browser_h264/browser_playback.png)
- [Browser verification — tiến độ, play/seek, MIME, HTTP 206](../results/video_repair/browser_h264/browser_verification.json)
- [API final acceptance](../results/video_repair/acceptance/api_verification.json)
- [API cùng clip 4K ban đầu](../results/video_repair/final_4k/api_verification.json)
- [API kết quả rỗng](../results/video_repair/empty_output/api_verification.json)
- [API monitoring B UNKNOWN](../results/video_repair/monitoring_unknown/api_verification.json)

## 4. Hiệu năng CPU — không đánh đồng với FPS nguồn

| Thành phần | Clip 4K, 497 frame | CCTV analysis, 96 frame, lần acceptance |
|---|---:|---:|
| A + tracking + framework | 37,487 s | 9,4133 s |
| B detection | 29,5347 s | 6,6806 s |
| C detection | 29,5541 s | 6,6657 s |
| OCR | 32,1234 s / 13 crop calls | 46,9846 s / 23 crop calls |
| Decode / ghi video | 11,5352 / 40,5456 s | 0,1441 / 0,3542 s |
| Chuyển H.264 | 18,769 s | 0,247 s |
| Tổng process_video | 206,628 s (~2,41 FPS) | 70,760 s (~1,36 FPS) |
| Upload → kết quả qua API | 208,262 s | 71,498 s |

Model-stage A+B+C tương ứng khoảng 5,15 FPS (4K) và 4,22 FPS (CCTV), **không bao gồm OCR/ghi/codec**. Các ca có tải CPU khác nhau, không phải benchmark realtime được kiểm soát.

Đã profile riêng worker monitoring thật: ByteTracker.update 96 lần, tổng cumulative **0,16245 s**, khoảng 1,69 ms/frame; không cộng lại các STrack.update bên trong để tránh đếm hai lần. [Profile](../results/video_repair/tracking_profile/worker_profile.json). OCR hiện vẫn là nút thắt analysis; chưa thể hứa realtime.

## 5. Test logic/chứng cứ và an toàn dữ liệu

[Final verification](../results/video_repair/audit/final_verification.json) và [log unittest](../results/video_repair/audit/unittest.log): **59/59 PASS**, exit 0.

Test chuỗi detection/timestamp/tín hiệu được gán trong test, **không phải kết quả B**:
- Đỏ và crossing nhanh/chậm, cả up/down; dừng trước vạch; track mới sau vạch.
- Xanh qua vạch rồi đỏ, crossing chưa xác nhận rồi lùi lại; không hồi tố.
- UNKNOWN/mâu thuẫn/chuyển màu; reset job và đứt quãng thời gian; chống trùng.
- Co giãn vạch/ROI theo kích thước tham chiếu; CAM-01 đọc/init nhiều lần không che cấu hình.
- OCR lỗi/độ tin cậy thấp → UNKNOWN; sự kiện hợp lệ vẫn giữ ảnh/crop.
- Ghi ảnh thất bại → không xác nhận đã lưu DB; timestamp/frame/crop, dedup session/track.
- Lỗi job giải phóng lock, 413/429 rõ thông báo, HTTP Range/tải file và codec-fallback contract.

Production DB chỉ đọc URI mode=ro để audit. Hash trước/sau toàn bộ kiểm thử vẫn:
`e6d76baf07321eedef3e42a38ab76a2ef5dac4117a2d8af688ba7a7269dfc33a`.
Integrity ok, violations=3, camera_zones=130, admin_accounts=1. Không có dòng stop_line_configured=1 trong DB hiện tại, nên không tự coi vạch mặc định là cấu hình nghiệp vụ. Không sửa/xóa/khôi phục DB thật. Mọi test seed/admin/config/hồ sơ dùng DB riêng hoặc TemporaryDirectory; tất cả best.pt/last.pt A/B/C và legacy không đổi hash.

Bản trước sửa các file lõi ở `.codex_backups/20261115_video_repair/`; giữ cả thay đổi/untracked có sẵn, không commit/reset/clean.

## 6. Chạy lại và phần chưa đạt

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py" -v
.venv\Scripts\python.exe tests\integration_three_models\verify_web_video.py --name acceptance_repeat --source results/video_repair/inputs/cctv_6s_h264.mp4
.venv\Scripts\python.exe tests\integration_three_models\verify_web_video.py --name isolated_web --serve --port 5058
```

Harness cô lập bằng TRAFFIC_AI_DB_PATH / UPLOAD_DIR / OUTPUT_DIR trước khi import ứng dụng. Để chạy web thật sau khi xem thay đổi, khởi động lại tiến trình Flask đang dùng code cũ. Không dùng server test hoặc dữ liệu test thay database nghiệp vụ.

| Hạng mục | Trạng thái |
|---|---|
| MP4 upload, tiến độ, trả kết quả, phát/tua H.264 | PASS trên clip/browser nêu trên |
| Video zero detection vẫn có kết quả | PASS qua API trên video crop thật, ngưỡng riêng được ghi rõ |
| Runtime A/B/C và Tesseract | PASS với log checkpoint/class thực |
| Lưu config, fail-safe, gating, chứng cứ và dedup | PASS unit/component; monitoring UNKNOWN thực không tạo hồ sơ |
| Độ chính xác B / OCR / toàn hệ thống | Chưa nghiệm thu; không train hay chẩn đoán sâu B |
| Vượt đỏ thực có ground truth → C/OCR → hồ sơ | NOT RUN; cần clip gán nhãn theo thời gian, vạch và signal ROI đúng camera |
| RTSP/camera trực tiếp | Chưa triển khai/NOT RUN: hiện chỉ có cấu hình vùng và màn hình camera chưa khả dụng; thiếu ingest RTSP, vòng đời kết nối/reconnect, worker/stream output và thử nghiệm nguồn thật |
| Tự phát hiện vạch dừng trong đề cương | CHƯA CÓ; hiện là vạch thủ công cấu hình, không thêm model và không nhận đã đáp ứng phần tự động |
| Realtime, GPU, trình duyệt ngoài VS Code | NOT RUN; CPU hiện thấp hơn FPS nguồn |
| Độ bền job qua restart/multi-process | Chưa có; JOB_STATUS còn trong bộ nhớ, phù hợp thử nghiệm một process |

Ưu tiên tiếp: cấu hình vạch/ROI đúng từng nguồn trên Admin, cung cấp video vượt đỏ có nhãn thời gian để nghiệm thu sự kiện thật, rồi hoàn thiện RTSP và quyết định ngân sách CPU/GPU. Không quay lại train B trong nhiệm vụ này.

