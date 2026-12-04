> **BÁO CÁO KIỂM THỬ LỊCH SỬ:** Môi trường, checkpoint path và hash được ghi bên dưới thuộc lần kiểm thử trước. Không coi các kết quả này là kết quả của gói project 19/11/2026; xem [CURRENT_PROJECT_AUDIT](CURRENT_PROJECT_AUDIT_20261119.md).

# Test report

## Environment

- Project root: `D:\\ADMIN\\Documents\\Nhận dạng biển số xe vi phạm vượt đèn đỏ`
- Python: 3.11.9
- Runtime: CPU only; CUDA was not tested.
- Tesseract: `C:\\Program Files\\Tesseract-OCR\\tesseract.exe` was detected and used for OCR tests.
- YOLO weights: `models/yolo-A/best.pt` and `models/yolo-B/best.pt`; unchanged.
- FFmpeg executable: not found on PATH; OpenH264 encoder is unavailable in the current OpenCV runtime.

## Automated tests

Command:

```powershell
.\\.venv\\Scripts\\python.exe -m unittest discover -s tests -v
```

Result: **35 tests passed**.

The model compatibility smoke test also passed: both YOLO11 + CBAM models loaded, class mappings were valid, and the expected detection inputs were accepted.

## Image and OCR integration

- Independent vehicle image: YOLO-B detected the plate at confidence `0.766`; OCR returned `51A-17556`, with six agreeing variants and a valid format result.
- Traffic-scene image: YOLO-A did not provide a reliable foreground vehicle/plate result for OCR; the small false OCR candidate was normalized to `UNKNOWN` and not treated as valid evidence.
- Latest image smoke: `results/web_outputs/master_scope_image.png` completed through the current pipeline. The returned rows were explicitly `plate_detected_unassigned` with `normalized_ocr=UNKNOWN`; raw candidates such as `HA` and `X D` were not exposed as valid plates.

## Video integration

The latest sample clip completed in analysis mode:

```text
resolution 768x576
source_fps 16.0
processed_frames 281
persisted_events False
output_frames 281
output_resolution 768x576
output_mime video/mp4
output_byte_ranges bytes
```

Output: `results/web_outputs/master_scope_video.mp4`. OpenCV reopened the file successfully with 281 frames at 768x576/16 FPS, and Flask returned `video/mp4` with byte-range support. H.264 conversion could not run because FFmpeg/OpenH264 is not installed; integrated-browser playback therefore remains unverified and is reported as a codec limitation.

OCR samples were collected without writing business violations. This confirms the pipeline can process a long clip, but it is not an accuracy benchmark because no labeled ground truth is available.

Latest video smoke:

```text
source_frames 281
resolution 768x576
source_fps 16.0
persisted_events False
output results/web_outputs/master_scope_video.mp4
web_ready False
codec warning FFmpeg/OpenH264 unavailable; downloadable native MP4 retained
```

The current video result contains explicit unassigned plate rows where YOLO-A did not provide a reliable vehicle box. Track aggregation and best-crop persistence are covered by the regression test; this clip did not produce an associated vehicle/plate track to display as a crop.

## Live Web smoke test

Verified in the local Flask Web app:

- four-tab navigation: lookup, analysis, cameras, guide;
- public AI upload control accepts images and video for analysis;
- Admin route retains image/video upload, monitoring, and debug controls;
- `.jpe` image upload support;
- image output and video output/download flow;
- progress/status response;
- OCR result panel sourced from the processing job;
- camera-zone GET/POST API and ROI editor;
- monitoring mutation endpoints require configured authentication.
- public analysis contains no ROI/stop-line controls;
- public summary contains only STT, vehicle type, plate and recognition status;
- public monitoring mode returns HTTP 403 while public analysis mode accepts decodable video;
- Admin route and protected event/zone APIs were tested with hashed credentials;
- wrong password and post-logout requests were rejected;
- both demo plates were searchable only with `TRAFFIC_AI_DEMO_MODE=1`, marked `test_only`, and were hidden when disabled.
- browser lookup rendered the explicit test-data warning and loaded `/static/demo-illustration.svg`; no Admin login was required.
- a real `pending` row was hidden from public lookup while a `verified` row remained visible;
- browser video upload completed with a downloadable output and an explicit FFmpeg/OpenH264 warning; no Chrome playback claim was made.

## Video delivery smoke test

- FFmpeg executable: `FFMPEG_NOT_FOUND`.
- Existing MP4 output returned `Content-Type: video/mp4`, `Accept-Ranges: bytes`, and `206 Partial Content` for `Range: bytes=0-99`.
- H.264/Chrome playback remains **PARTIAL/BLOCKED by the environment** until an approved FFmpeg or OpenH264 encoder is available.

## Remaining validation

- A labeled independent set of 15-20 or more plate images is still needed for OCR precision/recall.
- A labeled red-light video set is needed to validate event precision/recall and evidence deduplication.
- RTSP/live-camera testing is not yet completed and remains outside this iteration.
- YOLO-A misses that remain after inference-configuration comparison may require additional dataset coverage rather than a Web or tracking fix.
- YOLO-A fine-tune is not claimed: the reviewed source labels and Colab/T4 environment are unavailable. Preparation and acceptance gates are documented in `docs/YOLO_A_FINETUNE_PLAN.md`.

## Controlled cleanup audit (2026-11-14)

- The test files still contain 35 tests: 7 admin, 4 application smoke, 15 pipeline/component, and 9 violation-logic tests.
- Baseline test command was attempted before code changes in both existing environments. It could not start because `pytest` is not installed; the model-load command also could not start because `ultralytics` is not installed. This was not repaired by installing packages, per task scope.
- Post-change BOM-aware compilation passed for all 11 project Python files. A dependency-free smoke check passed for the functional model configuration, detection metadata contract, and `ViolationEngine` track-stability path.
- The generated cache cleanup removed only 174,666 bytes outside `.venv*` and `.codex_backups`; no files under `models/`, `uploads/`, `results/`, `data/`, `tests/`, or `.codex_backups/` were deleted.
- `models/yolo-B/best.pt` remained in place with SHA256 `41652FC8A0C83E675DF6F29F60E3F63746FB841C0BBA65F72BFCFD6045E9077D`; its protected copy has the same hash.
- Checkpoint metadata remains: YOLO-A is the seven-class baseline (`car`, `motorcycle`, `truck`, `bus`, `red_light`, `yellow_light`, `green_light`); YOLO-C is the one-class `license_plate` detector, 5,481,035 bytes.
- Full regression, Flask startup, browser upload, Admin login/logout, ByteTrack video, Tesseract, and both YOLO load checks remain pending until the existing environment is restored with its original dependencies. The previous 35-pass result remains historical evidence, not a claim about this execution.
