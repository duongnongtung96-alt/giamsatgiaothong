# PROJECT CONTRACT — HỆ THỐNG GIÁM SÁT VI PHẠM VƯỢT ĐÈN ĐỎ

**Phiên bản hợp đồng hiện hành:** 19/11/2026  
**Nguyên tắc:** tiếp tục project hiện có; thay đổi tối thiểu, kiểm thử có bằng chứng, không tuyên bố hoàn thành khi chưa xác minh.

## 1. Mục tiêu

Phát triển hệ thống giám sát giao thông có khả năng phân tích video/camera, phát hiện phương tiện và đèn tín hiệu, tracking phương tiện, xác định crossing qua vạch dừng, phát hiện/đọc biển số xe nghi vi phạm, lưu chứng cứ và cung cấp giao diện Web phân quyền.

## 2. Kiến trúc model bắt buộc

| Model | Vai trò | Thứ tự class checkpoint | Checkpoint |
|---|---|---|---|
| YOLO-A | Phương tiện | `bus`, `car`, `motorbike`, `truck` | `models/yoloA/best.pt` |
| YOLO-B V2 | Đèn tín hiệu | `green`, `red`, `yellow` | `models/yoloB/best.pt` |
| YOLO-C | Biển số | `license_plate` | `models/yoloC/best.pt` |

Ba model là ba vai trò tách biệt trong runtime mặc định `three_models`. Legacy mode chỉ tồn tại để tương thích các đường chạy cũ; không được tự dùng legacy mode làm tiêu chuẩn nghiệm thu. Không tự ý đổi vai trò, class mapping, kiến trúc CBAM hoặc checkpoint. Không thay `best.pt` bằng `last.pt` nếu chưa được đánh giá và phê duyệt.

## 3. Pipeline

Video/camera → YOLO-A → ByteTrack/track ledger → YOLO-B → signal state theo thời gian → lane/direction/stop-line → violation engine → YOLO-C khi có nhu cầu → liên kết plate với đúng vehicle bằng hình học → Tesseract OCR → kiểm tra định dạng/chất lượng → evidence persistence → SQLite → Web.

Mọi nguồn có state tracking/session riêng. Không trộn track IDs hoặc signal state giữa video upload và live camera.

## 4. Quy tắc xác định vi phạm

Chỉ tạo sự kiện khi đồng thời thỏa mãn:

1. Track ID dương, đủ ổn định và không có discontinuity thời gian vượt ngưỡng.
2. Điểm tham chiếu là bottom-center của bounding box, thống nhất với lọc làn.
3. Xe thuộc lane/ROI được phép và hướng đi phù hợp với cấu hình.
4. Quỹ đạo cắt qua đoạn stop-line hữu hạn, không chỉ đi qua phần kéo dài vô hạn của đường thẳng.
5. Tín hiệu RED đã được xác nhận ở cả hai quan sát kẹp quanh thời điểm crossing; nếu chuyển trạng thái hoặc UNKNOWN tại thời điểm đó thì kết quả là inconclusive.
6. Một crossing chỉ được tiêu thụ một lần; track đã có hồ sơ không được tạo bản ghi lặp.

Các ca bắt buộc:
- RED tại crossing, GREEN trước confirmation: vẫn là vi phạm.
- GREEN tại crossing, RED sau crossing: không phải vi phạm.
- UNKNOWN/đang chuyển trạng thái tại crossing: không kết luận.
- Dừng trước vạch, đi song song vạch, crossing ngoài đoạn vạch hoặc chỉ hiện diện trong giao lộ: không phải bằng chứng vi phạm.
- Nếu track quay lại phía trước vạch trước khi crossing được xác nhận, attempt đó bị hủy; lần crossing sau phải lấy signal state riêng.

Các mốc phải phân biệt: `source_timestamp_seconds`, `crossing_timestamp_seconds`, `confirmation_timestamp_seconds`, frame index crossing/confirmation và thời điểm ghi DB.

## 5. Hình học và hướng

`VehicleZoneFilter` và `ViolationEngine` dùng chung bottom-center của bounding box. Stop line là đoạn hữu hạn, hỗ trợ up/down/left/right và đoạn nghiêng; hướng line phải cắt hướng xe, không song song với quỹ đạo. Nếu geometry không hợp lệ hoặc không đủ dữ liệu, không tạo hồ sơ. Hướng từ direction vector của camera là cấu hình chuẩn cho lane filter và crossing engine; hai nơi không được mâu thuẫn.

## 6. Video upload

Upload được phân tích độc lập trên chính video đó. Không đọc hoặc tái dùng camera calibration/ROI/vạch/làn đã lưu. AutoGeometry tạo candidate dựa trên các frame được lấy mẫu, detection và road markings. Chỉ đưa thành active/validated khi đủ hỗ trợ thời gian, quỹ đạo, lane/stop-line overlap và signal association. Không bắt buộc Admin vẽ geometry trước mỗi upload; cũng không được tự nâng candidate mơ hồ thành confirmed. Khi chưa đủ điều kiện, vẫn có thể cung cấp detection/analysis output nhưng không ghi violation business record.

## 7. Camera trực tiếp

Chỉ Admin đã xác thực mới được tạo/chọn camera và cấu hình Vehicle Detection ROI, Signal ROI, Lane ROI, Stop Line, direction vector. Cấu hình được lưu riêng từng camera. Mọi route thay đổi cần kiểm tra quyền phía server, không chỉ ẩn UI. Khách chỉ tra cứu dữ liệu được phép công khai, không được xem debug/OCR raw/internal evidence hay thay đổi dữ liệu.

## 8. Plate/OCR

YOLO-C chỉ được gọi ở giai đoạn hợp lý; việc gán biển số cho xe dựa vào spatial association và track/session, không dựa OCR string. Tesseract được ưu tiên. Giữ riêng detector confidence và OCR confidence. Hỗ trợ biển một dòng/hai dòng và định dạng biển số Việt Nam; không tự sửa ký tự thiếu căn cứ. Kết quả không xác minh được phải để `UNKNOWN`.

## 9. Database và chứng cứ

Giữ SQLite hiện tại và migration tương thích. Không xóa DB/dữ liệu cũ để làm test đạt. Test dùng DB tạm. Sự kiện chỉ được lưu sau khi ảnh evidence và vehicle crop cần thiết được ghi và giải mã kiểm tra thành công. Plate crop được lưu nếu có. Dữ liệu test/demo phải có cờ riêng và không trộn hồ sơ nghiệp vụ.

## 10. Security và Web

- Public: chỉ tra cứu/xem hồ sơ được phép công khai; không cấu hình camera, không xem internal evidence, không sửa/xóa dữ liệu.
- Admin: đăng nhập, quản lý camera, chạy monitoring, review/verify event và evidence theo quyền; session cookie HTTPOnly/SameSite và secret key triển khai phù hợp.
- Kiểm tra endpoint server-side; không dựa vào việc ẩn nút giao diện.
- Không hiển thị nút giả hoặc ghi tính năng chưa hoạt động là hoàn thành.

## 11. Hiệu năng và vận hành

Báo riêng source FPS, processed FPS, inference FPS từng model, latency, decode, OCR, encode, số frame vào/ra, CPU/RAM/GPU/VRAM. Không gọi FPS suy luận là FPS camera. Không tuyên bố CUDA/RTSP/HTML5 MP4 đã hoạt động nếu chưa test đúng môi trường. Không bỏ frame làm thay đổi crossing mà không đánh giá tác động.

## 12. Quy trình thay đổi và nghiệm thu

- Đọc file hiện tại và caller/callee trước khi sửa.
- Chỉ sửa file cần thiết; review diff và rủi ro hồi quy.
- Chạy syntax, unit, regression, integration, API, permissions và video tests tương ứng.
- Synthetic/mocked tests chỉ chứng minh logic/hợp đồng code, không chứng minh model AI chính xác.
- Test không chạy được do dependency/device/dataset phải ghi `NOT RUN` hoặc `NOT VERIFIED` cùng lý do.
- `COMPLETE` chỉ khi code, kiểm thử, đầu ra và regression có bằng chứng. `PARTIAL`, `BLOCKED`, `NOT STARTED` không được đánh đồng với hoàn thành.

## 13. Checkpoint provenance hiện tại

| Checkpoint | SHA-256 |
|---|---|
| YOLO-A | `576cabaf4dcc3db58b2a675999bce6552c31d5b14fe2ecc407186b03639e9cc7` |
| YOLO-B V2 | `e1a3490112b73544aaad8d0960c1c7d46185338b0a1fcaeed24d6caa3a44c2f0` |
| YOLO-C | `41652fc8a0c83e675df6f29f60e3f63746fb841c0bba65f72bfcfd6045e9077d` |

Các hash trên chỉ nhận dạng file checkpoint đã kiểm tra trong gói project ngày 19/11/2026; mọi lần thay đổi trọng số phải cập nhật provenance và đánh giá độc lập.
