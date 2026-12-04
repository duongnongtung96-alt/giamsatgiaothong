# YOLO-B V2 runtime compatibility review

Read-only follow-up. No application code, class mapping, checkpoint, package, or pipeline was changed.

## Checkpoint metadata observed in VS Code

The V2 checkpoint is readable with the project's configured Python 3.11.9 / PyTorch 2.15.0+cpu environment. `torch.load(..., weights_only=False)` exposed keys `model`, `ema`, `train_args`, `train_metrics`, `train_results`, `date`, `version`, `optimizer`, and others. Its metadata reports:

- Checkpoint date: `2026-11-15T18:38:24.459413+00:00`; checkpoint format reports Ultralytics `8.4.214` (local runtime is `8.4.208`).
- `train_args`: 30 epochs, `imgsz=640`, batch 8, seed 42, deterministic true, pretrained true, `cls_remap=true`, `val=true`, split `val`.
- Dataset YAML path recorded by Colab: `/content/traffic_light_new/data_finetune_checked.yaml`.
- Base model path recorded: `/content/yoloB_old/weights/best.pt`.
- Model YAML path recorded: `/content/drive/MyDrive/Traffic_AI_Graduation/training_results/yolo_B/yolo11n_cbam_traffic_light_B.yaml`.
- The serialized model itself reports `nc=3` and names `{0: green, 1: red, 2: yellow}`. It is YOLO11n with CBAM at layer 17 and detection strides `[8,16,32]`.
- Stored `train_metrics`: precision 0.94687, recall 0.91539, mAP50 0.95263, mAP50-95 0.71503, fitness 0.71503. The checkpoint also has per-epoch `train_results` for 30 epochs. These are checkpoint-reported training/validation metrics; this inspection cannot verify which images/split produced them or establish test-set performance.
- `epoch=-1`, `best_fitness=None`, and optimizer state absent, while the history and metrics remain present. This is consistent with a stripped/inference checkpoint, but Colab export details should confirm provenance.

The separate local `models/yoloB/model_info.json` instead says 40 epochs and lists the four-class `do/unknown/vang/xanh` mapping. Treat that sidecar as inconsistent/stale relative to the V2 checkpoint until its provenance is confirmed; the checkpoint payload is direct evidence of V2's three classes and 30-epoch run.

## Exact incompatibilities with the current runtime

1. `source.model_config` declares `TRAFFIC_LIGHT_DETECTOR_CLASSES = ("do", "unknown", "vang", "xanh")`. `TRAFFIC_AI_TRAFFIC_LIGHT_MODEL` changes the checkpoint path only; it does not change this expected tuple.
2. `app.load_models()` calls `validate_class_mapping()` before use. Given V2's actual names, this will raise a class-mapping `ValueError` (`expected` four Vietnamese names, `actual` three English names). V2 passes the layer-17 CBAM check; its 3-class head itself is a valid detector, but not the currently declared role contract.
3. Even if class validation were bypassed, `SIGNAL_CLASS_STATES` recognizes `do`, `vang`, `xanh`, `unknown`, and legacy `*_light` names, but not V2's literal `red`, `green`, `yellow`. `detect_signal_state()` would ignore the V2 detections and return `unknown`; the signal annotation filter would also discard those detections.
4. There is no V2 `unknown` output. The pipeline can still yield internal `unknown` when no candidate qualifies, when ROI is absent, or when class evidence conflicts, but that is derived uncertainty rather than a trained fourth class.

## Semantic normalization assessment

A model-specific adapter can normalize V2 names without changing the system's internal states or the V1 checkpoint:

| V2 class name | Internal recognized name | Internal state |
|---|---|---|
| `red` | `red_light` (or an equivalent adapter value) | `red` |
| `yellow` | `yellow_light` | `yellow` |
| `green` | `green_light` | `green` |
| no V2 class | — | `unknown` from existing uncertainty rules |

`normalize_result_boxes()` already has an optional per-call `class_aliases` parameter and preserves `raw_class_name`, so an isolated branch can use a role-local adapter and retain traceability. `detect_signal_state()` currently normalizes independently without aliases; it would need to consume that same adapted output or accept an equivalent local alias mapping. Do not add global aliases for the unadapted words unless all affected detector roles are intended to share those semantics.

The mapping is semantically straightforward but not evidence that V2 learned the same labeling policy. Colab class names, class IDs, and `cls_remap` behavior must be checked against its dataset YAML and annotation convention, especially because class ID order differs from V1.

## ROI, confidence, and ViolationEngine flow

- Inference uses `conf_b` (web default 0.25; accepted UI range 0.05–0.95) and `imgsz_b` (640/960/1280). Thus `conf_b` is the first candidate filter.
- `detect_signal_state()` only evaluates detections whose **bbox center** is inside the camera's `signal_roi`. The ROI is scaled from the camera zone's reference width/height to the current frame. No ROI returns `unknown`. A badly sized/located box can therefore be rejected even when part of it overlaps the ROI; V2's occasional oversized boxes make center-based filtering worth checking.
- State confidence is then independently gated at `>=0.25`; exactly one state must qualify or raw state becomes `unknown`. A lower UI `conf_b` does not lower this state floor. The configured 3-frame `SignalStateSmoother` requires two votes and resets on unknown.
- B boxes are normalized for annotations and metadata. The engine does **not** receive light boxes; it receives only the smoothed state string on each tracked vehicle detection. `ViolationEngine` also requires an enabled stop line, a valid stable vehicle track, a confirmed directional crossing and red state at the crossing, with gap/hysteresis safeguards.

## Minimal isolated-branch trial design

1. Keep the current branch/checkpoint selection as the V1 baseline; create a separate branch and select V2 only there through `TRAFFIC_AI_TRAFFIC_LIGHT_MODEL`.
2. In that branch, define a V2-specific expected class tuple and keep V1's four-class contract intact. Apply the three aliases above only to YOLO-B results used for display and state selection; preserve raw names/IDs.
3. Leave `conf_b=0.25` and the current state floor unchanged for the first comparison. Verify the real camera ROI in frame coordinates and record center-in/out decisions, raw state and smoothed state.
4. Run a bounded, non-persisting analysis with the same labeled video inputs/configuration on V1 and V2. Compare state sequence, signal false positives/misses and downstream engine outcomes; do not record production evidence during the trial.
5. Add focused branch tests for V2 class loading/aliasing, ROI inclusion/exclusion, confidence floor, contradictory states, smoother behavior, and a red crossing versus green/unknown crossing. Do not merge or change the default checkpoint based only on unlabelled visual samples.

## Information to retrieve from Colab for a quality assessment

The checkpoint contains useful self-reported validation metrics, but the local CCTV frames are not a substitute for Colab's evaluation split. Please retrieve the following from the Colab Drive/run directory:

1. Exact `data_finetune_checked.yaml` contents and a dataset/version identifier; class IDs/names, image/label counts per class and per split, image dimensions, annotation policy, and any filtering/remapping script.
2. A source-level split manifest (video/camera/source IDs) proving train/validation/test separation and that near-duplicate frames do not cross splits.
3. Full run artifacts: `args.yaml`, `results.csv`, plots, confusion matrix, per-class precision/recall/AP, validation image/label/prediction plots, and the exact metrics associated with the selected `best.pt` epoch.
4. A held-out **test** evaluation (not only `split=val`) with per-class AP50 and AP50-95, precision/recall at the deployment threshold, confusion matrix including background false positives, and counts/support per class. Include the evaluated checkpoint hash.
5. A reproducible V1-versus-V2 evaluation on the same held-out labeled images/video sources, same image size and confidence/NMS policy, plus examples of misses, false positives, wrong colors, and localization errors for small/distant lights.
6. The fine-tuning notebook/script and environment/package versions; clarify what `cls_remap=true` did, the source checkpoint's original class mapping, any layer freezing, and whether the saved model is the intended best or final epoch.

No dataset presence or absence is inferred from this VS Code workspace. The paths above are provenance strings stored in the checkpoint, not an attempt to inspect the Colab filesystem.
