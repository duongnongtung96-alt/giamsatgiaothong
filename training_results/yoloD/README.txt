
YOLO-D + CBAM - TRAINING PACKAGE

Project: Traffic Red-Light Violation Detection
Model: YOLO11n-Seg + CBAM
Task: Stop-line instance segmentation
Number of classes: 1
Class 0: stop_line

Dataset:
Train: 1516 images
Validation: 433 images
Test: 217 images
Split: 70 / 20 / 10

Training:
Epochs completed: 40
Image size: 640
Batch size: 8
GPU: NVIDIA Tesla T4
Ultralytics: 8.4.208
Seed: 42

Best checkpoint validation metrics:
Box Precision: 0.754
Box Recall: 0.780
Box mAP50: 0.819
Box mAP50-95: 0.487

Mask Precision: 0.648
Mask Recall: 0.701
Mask mAP50: 0.682
Mask mAP50-95: 0.269

Important:
- best.pt is the primary candidate checkpoint.
- last.pt is the final-epoch checkpoint.
- Model is NOT yet verified on independent traffic videos.
- Dataset images are not included in this package.
- Keep Ultralytics CBAM module available when loading
  the custom model architecture.
- Preserve the model YAML and compatible software version.
