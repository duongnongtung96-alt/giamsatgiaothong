> **LƯU Ý VỀ ĐƯỜNG DẪN CHECKPOINT:** Kế hoạch này được lập khi checkpoint còn được ghi là `models/yolo-A/best.pt`. Runtime ba model hiện tại dùng `models/yoloA/best.pt`; không copy hoặc fine-tune chồng checkpoint cũ theo đường dẫn trong phần lịch sử.

# YOLO11-A fine-tune preparation

## Current status

Fine-tune has **not** been run. The original checkpoint `models/yolo-A/best.pt` is preserved. The workspace contains no reviewed YOLO-A train/validation dataset; it contains a test video and historical training artifacts whose `args.yaml` points to an old `/content/...` path. Google Colab/T4 is also not attached to this workspace, so the work is blocked at dataset preparation and independent evaluation.

The runnable preparation is [finetune_colab_t4.yaml](../training_results/yolo_A/finetune_colab_t4.yaml). It writes to a new candidate directory and never overwrites the current checkpoint.

## Data groups to add and review

Collect and label real frames, then remove near-duplicates across splits:

- small and distant cars/motorcycles near the stop line;
- partial occlusion, dense traffic, glare, rain, night and backlight;
- different camera heights, focal lengths, viewpoints and lane directions;
- white/black vehicles, vehicle colors and motorcycle silhouettes that are under-represented;
- trucks and buses at different scales so recall improvements do not collapse the other vehicle classes;
- red/yellow/green light states with the same camera/domain variation;
- hard negatives: signs, reflections, parked vehicles, shadows and plate-like rectangles.

Keep the seven classes exactly:

`car, motorcycle, truck, bus, red_light, yellow_light, green_light`

Every label must be checked against the frame, with no labels inferred from OCR or tracker output. Split by scene/camera/time, not by adjacent frames, and reserve an independent test set that is never used for tuning.

## Domain-shift audit

For every candidate image record camera/source, time and conditions (day/night, weather, glare, occlusion, distance, viewpoint, density). Compare class counts and object-size distributions against the historical training report. The known symptom is vehicle recall loss across multiple scenes, so the first audit target is the small/occluded/distant vehicle groups rather than simply lowering inference confidence.

## T4 run and acceptance gates

1. Validate the seven names and CBAM layer compatibility before training.
2. Run the candidate from the original checkpoint with `imgsz=960`, AMP and a new output directory.
3. Evaluate both the current checkpoint and candidate on the same independent test set.
4. Report per-class precision, recall, mAP50, mAP50-95, small-object recall, false positives per frame and signal-class confusion.
5. Promote the candidate only if vehicle recall improves on the hard groups without unacceptable false positives or signal regressions. Otherwise retain the current model.

No replacement checkpoint should be copied into `models/yolo-A/best.pt` before those comparisons are reviewed.
