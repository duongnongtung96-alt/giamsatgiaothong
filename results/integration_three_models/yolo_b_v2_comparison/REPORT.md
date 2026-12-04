# YOLO-B fine-tuned V2 diagnostic

## A. Environment and procedure

- Project environment: `.venv`, Python 3.11.9, PyTorch 2.15.0+cpu, Ultralytics 8.4.208, Windows 10, CPU.
- Existing integration harness uses CPU inference with `imgsz=640`, `conf=0.25`; this comparison follows those settings. Both models use the same 24 CCTV frames and identical settings.
- The checkpoints loaded independently. Each model was run against every frame. The detailed wall time and Ultralytics preprocessing/inference/postprocessing timings are in `comparison.json`.
- Both models have stride `[8, 16, 32]`; `imgsz=640` is divisible by the maximum stride 32. Both ran inference without Ultralytics/PyTorch compatibility errors.

## B–C. Load, architecture and class IDs

| Checkpoint | Load | Architecture / CBAM | Actual class IDs |
|---|---|---|---|
| V1 `models/yoloB/best.pt` | Success | YOLO11n, 25 layers, CBAM at layer 17, Detect head `nc=4` | `0 do`, `1 unknown`, `2 vang`, `3 xanh` |
| V2 `models/yoloB/yoloB_finetuned_v2.pt` | Success | YOLO11n, 25 layers, CBAM at layer 17, Detect head `nc=3` | `0 green`, `1 red`, `2 yellow` |

V2 therefore does not use the expected four-class mapping (`do`, `unknown`, `vang`, `xanh`) and omits `unknown`. The runtime's three-model config validates that exact four-class sequence, so V2 would fail the existing class-mapping validation if substituted as-is. No mapping or application code was changed.

## D. Inference results

The 24 frames come from two videos: `test_traffic.mp4` (12 frames) and `videoTest (1).mp4` (12 frames). Their extraction manifest marks every frame `NEEDS_HUMAN_LABEL`; no ground truth labels were available. The labeled Roboflow training dataset referenced by the prior phase-3 notes is absent from this workspace.

| Checkpoint | Frames with detections | No detections | Detections by actual model class |
|---|---:|---:|---|
| V1 | 0 / 24 | 24 / 24 | none |
| V2 | 16 / 24 | 8 / 24 | `red`: 25, `green`: 3, `yellow`: 0 |

V2 detections occurred on `b10861283b_02`, `_07`, `_09`, `_10` from the first video, and every sampled frame `_01`–`_12` from the second. There were no V2 detections on `b10861283b_01`, `_03`–`_06`, `_08`, `_11`, `_12`. The complete per-frame class, confidence, pixel `xyxy` box and timing records are in `comparison.json`.

Visual spot checks: frame `b10861283b_02` has a green prediction (`0.381`) whose box covers the visible green signal. The other three detections on that first clip (`_07`, `_09`, `_10`) are clear false positives on a motorcycle/scooter or vehicle area, not traffic lights. In the second clip, two overlapping red boxes are repeatedly placed on the visible signal column in all 12 sampled frames; without labels it is unclear whether each box corresponds to a distinct nearby signal head or is a duplicate. Other frames with visible distant signal heads received no V2 detection. The sampled set does not establish a yellow-active case. These are visual spot checks, not a labeled evaluation.

## E. Images

- [V1 contact sheet](./V1_contact_sheet.jpg)
- [V2 contact sheet](./V2_contact_sheet.jpg)
- Per-frame annotated images are in `V1/annotated/` and `V2/annotated/`.
- Original extracted frames and source metadata are in `../yolo_b_phase3/cctv_samples/` and `../yolo_b_phase3/cctv_extraction_manifest.json`.

## F. Is V2 better?

On this unlabelled qualitative sample, V2 produces more candidates than V1 at the unchanged `conf=0.25` threshold: 28 detections across 16 frames versus none for V1. Visual inspection confirms one green detection on a signal, but also three clear false positives in the first clip. V2 misses visible signal heads in several other frames, and its overlapping red boxes in the second clip need label-based review. Its three-class IDs also conflict with the runtime's four-class contract. The evidence therefore does not establish that V2 is better overall or ready to replace V1; it establishes only that V1 yielded no candidates and V2 yielded a mixture of plausible signal detections and false positives on this sample. No mAP or accuracy is reported.

Timing is diagnostic rather than a benchmark: mean per-frame wall time was 0.224 s for V1 and 0.117 s for V2 in this sequential run. V1's first call was a 2.85 s cold call; per-frame raw wall and Ultralytics component timings are retained in the JSON. Do not treat this small, non-repeated CPU run as a reliable speed comparison.

## G. Failure classification

- **Load / compatibility:** no failure for either checkpoint.
- **No detection:** V1 had no detections in any of the 24 frames at `conf=0.25`. V2 had no detections in 8 frames.
- **Wrong class:** cannot be conclusively measured without labels. V2 emits `red/green/yellow`; those names are different from the expected runtime labels even where the color semantics are similar.
- **Bounding box:** one checked V2 box covers a visible signal; three first-clip boxes are false positives over vehicles. The repeated overlapping boxes over the second clip's signal column need label review to determine duplicate versus adjacent heads. No numeric localization accuracy can be asserted without ground truth.
- **Yellow / small distant signal coverage:** no verified yellow-active sample or labels are present, so those cases remain unevaluated. Some distant visible heads are missed.

## H. Suggested next step (not performed)

Human-label a representative set with red, green, yellow, unknown, small/distant, and no-signal examples; separate train/validation by source video. Then evaluate both checkpoints with matching class semantics and the same operating threshold. Resolve the V2 class-contract discrepancy before considering runtime integration. This diagnostic did not change the application, configuration, class mapping, pipeline, packages, or checkpoint files.
