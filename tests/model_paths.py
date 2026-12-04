"""Centralized checkpoint paths for test and integration-only checks."""

from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]

# These are the official three-model checkpoints used by the current runtime.
THREE_MODEL_PATHS = {
    "YOLO-A": BASE_DIR / "models" / "yoloA" / "best.pt",
    "YOLO-B": BASE_DIR / "models" / "yoloB" / "best.pt",
    "YOLO-C": BASE_DIR / "models" / "yoloC" / "best.pt",
}

