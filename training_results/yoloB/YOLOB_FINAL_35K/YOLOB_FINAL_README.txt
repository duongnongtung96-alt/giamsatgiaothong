
YOLO-B FINAL EXPERIMENT BACKUP
================================

Model: Hybrid YOLO11n + CBAM
Training epochs: 50
GPU: NVIDIA A100

Dataset:
Total: 35,000 images
Train: 24,500
Validation: 7,000
Test: 3,500

Classes:
0 = Green
1 = Red
2 = Yellow

Training checkpoint:
best.pt
last.pt

Independent test results:
Precision: 0.955995
Recall: 0.869029
mAP50: 0.903106
mAP50-95: 0.705798

Per-class results:
{
  "green": {
    "precision": 0.953905728555528,
    "recall": 0.8084581973208805,
    "mAP50": 0.8541800566673169,
    "mAP50_95": 0.6653630859575915
  },
  "red": {
    "precision": 0.9373665886708024,
    "recall": 0.874758407421724,
    "mAP50": 0.9073261660505407,
    "mAP50_95": 0.6646493400485332
  },
  "yellow": {
    "precision": 0.9767137112090969,
    "recall": 0.9238709116039797,
    "mAP50": 0.9478115520508074,
    "mAP50_95": 0.7873827569350531
  }
}

Files:
- weights/best.pt
- weights/last.pt
- results.csv
- training plots
- independent test evaluation
- independent_test_metrics.json
- data.yaml
- manifest.csv
- model architecture YAML

Note:
Original dataset images are not included in this ZIP.
The dataset must remain available separately.
