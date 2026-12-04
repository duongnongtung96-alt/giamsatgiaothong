"""Central model/checkpoint configuration and compatibility checks."""

from __future__ import annotations

from dataclasses import dataclass
from os import environ
from pathlib import Path
from typing import Any

# Functional roles. Legacy symbols remain import-compatible, but production
# configuration accepts only the three-model pipeline.
LEGACY_MODEL_MODE = "legacy"
THREE_MODELS_MODE = "three_models"
VEHICLE_DETECTOR = "vehicle_detector"
TRAFFIC_LIGHT_DETECTOR = "traffic_light_detector"
PLATE_DETECTOR = "plate_detector"
STOP_LINE_DETECTOR = "stop_line_detector"

VEHICLE_DETECTOR_CLASSES = ("bus", "car", "motorbike", "truck")
# Class order is the checkpoint's actual ID order (0 green, 1 red, 2 yellow).
TRAFFIC_LIGHT_V2_CLASSES = ("green", "red", "yellow")
TRAFFIC_LIGHT_CONFIDENCE_THRESHOLD = 0.25
PLATE_DETECTOR_CLASSES = ("license_plate",)
STOP_LINE_DETECTOR_CLASSES = ("stop_line",)
VEHICLE_CLASS_ALIASES = {"motorbike": "motorcycle"}
TRAFFIC_LIGHT_V2_CLASS_ALIASES = {
    "red": "red_light",
    "green": "green_light",
    "yellow": "yellow_light",
}
SIGNAL_CLASS_STATES = {"unknown": "unknown", "red_light": "red", "yellow_light": "yellow", "green_light": "green"}

@dataclass(frozen=True, slots=True)
class DetectorSpec:
    """Functional detector contract for the three-core-model pipeline."""

    name: str
    classes: tuple[str, ...]
    checkpoint: Path | None
    enabled: bool = False
    architecture: Path | None = None
    task: str = "detect"
    fallback_checkpoint: Path | None = None
    required: bool = True

    @property
    def available(self) -> bool:
        return self.checkpoint is not None and self.checkpoint.is_file()


@dataclass(frozen=True, slots=True)
class FunctionalModelConfig:
    """Named model roles: required A/B/C core models plus optional YOLO-D."""

    mode: str
    vehicle_detector: DetectorSpec
    traffic_light_detector: DetectorSpec
    plate_detector: DetectorSpec
    stop_line_detector: DetectorSpec

    @property
    def core_specs(self) -> tuple[DetectorSpec, DetectorSpec, DetectorSpec]:
        return (
            self.vehicle_detector,
            self.traffic_light_detector,
            self.plate_detector,
        )

    @property
    def three_models_ready(self) -> bool:
        return self.mode == THREE_MODELS_MODE and all(spec.available for spec in self.core_specs)

    @property
    def stop_line_model_ready(self) -> bool:
        return bool(self.stop_line_detector.enabled and self.stop_line_detector.available)

    @property
    def four_models_ready(self) -> bool:
        return bool(self.three_models_ready and self.stop_line_model_ready)


@dataclass(frozen=True, slots=True)
class ModelPaths:
    base_dir: Path

    @property
    def yolo_a(self) -> Path:
        return self.base_dir / "models" / "yoloA" / "best.pt"

    @property
    def yolo_b(self) -> Path:
        return self.base_dir / "models" / "yoloB" / "best.pt"

    @property
    def yolo_c(self) -> Path:
        return self.base_dir / "models" / "yoloC" / "best.pt"

    @property
    def yolo_d(self) -> Path:
        return self.base_dir / "models" / "yoloD" / "best.pt"

    @property
    def yolo_d_last(self) -> Path:
        return self.base_dir / "models" / "yoloD" / "last.pt"

    @property
    def yolo_d_architecture(self) -> Path:
        return self.base_dir / "models" / "yoloD" / "yolo11n-seg-cbam.yaml"


def _configured_path(base_dir: Path, variable_name: str, approved: Path) -> Path:
    raw_value = environ.get(variable_name, "").strip()
    if not raw_value:
        return approved.resolve()
    candidate = Path(raw_value).expanduser()
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    candidate = candidate.resolve()
    if candidate != approved.resolve():
        raise ValueError(
            f"Override {variable_name} khong duoc phe duyet: "
            f"expected={approved.resolve()}, actual={candidate}"
        )
    return candidate


def build_functional_model_config(
    base_dir: Path,
    *,
    mode: str = THREE_MODELS_MODE,
) -> FunctionalModelConfig:
    """Select role-specific checkpoints; never guess a role from B's name.

    In three-model mode, YOLO-B V2 is the only supported traffic-light
    checkpoint contract. An explicit path override is still validated against
    V2's class mapping during model loading; there is no V1 fallback.
    """

    if "TRAFFIC_AI_LEGACY_PLATE_MODEL" in environ:
        raise ValueError("TRAFFIC_AI_LEGACY_PLATE_MODEL is not allowed")
    if mode != THREE_MODELS_MODE:
        raise ValueError(f"Production mode must be {THREE_MODELS_MODE}, got {mode}")

    paths = ModelPaths(base_dir)
    vehicle_checkpoint = _configured_path(base_dir, "TRAFFIC_AI_VEHICLE_MODEL", paths.yolo_a)
    traffic_light_checkpoint = _configured_path(base_dir, "TRAFFIC_AI_TRAFFIC_LIGHT_MODEL", paths.yolo_b)
    plate_checkpoint = _configured_path(base_dir, "TRAFFIC_AI_PLATE_MODEL", paths.yolo_c)
    stop_line_checkpoint = _configured_path(base_dir, "TRAFFIC_AI_STOP_LINE_MODEL", paths.yolo_d)
    stop_line_architecture = _configured_path(
        base_dir,
        "TRAFFIC_AI_STOP_LINE_ARCHITECTURE",
        paths.yolo_d_architecture,
    )

    config = FunctionalModelConfig(
        mode=mode,
        vehicle_detector=DetectorSpec(
            VEHICLE_DETECTOR,
            VEHICLE_DETECTOR_CLASSES,
            vehicle_checkpoint,
            enabled=True,
        ),
        traffic_light_detector=DetectorSpec(
            TRAFFIC_LIGHT_DETECTOR,
            TRAFFIC_LIGHT_V2_CLASSES,
            traffic_light_checkpoint,
            enabled=True,
        ),
        plate_detector=DetectorSpec(
            PLATE_DETECTOR,
            PLATE_DETECTOR_CLASSES,
            plate_checkpoint,
            enabled=True,
        ),
        stop_line_detector=DetectorSpec(
            STOP_LINE_DETECTOR,
            STOP_LINE_DETECTOR_CLASSES,
            stop_line_checkpoint,
            enabled=True,
            architecture=stop_line_architecture,
            task="segment",
            fallback_checkpoint=None,
            required=False,
        ),
    )
    validate_three_model_config(config)
    return config


def validate_three_model_config(config: FunctionalModelConfig) -> None:
    """Fail fast on required core A/B/C errors; keep optional YOLO-D non-blocking."""
    if config.mode != THREE_MODELS_MODE:
        raise ValueError(f"Production mode must be {THREE_MODELS_MODE}, got {config.mode}")

    expected_core = {
        VEHICLE_DETECTOR: ("models/yoloA/best.pt", VEHICLE_DETECTOR_CLASSES),
        TRAFFIC_LIGHT_DETECTOR: ("models/yoloB/best.pt", TRAFFIC_LIGHT_V2_CLASSES),
        PLATE_DETECTOR: ("models/yoloC/best.pt", PLATE_DETECTOR_CLASSES),
    }
    core_specs = (
        config.vehicle_detector,
        config.traffic_light_detector,
        config.plate_detector,
    )
    core_paths = [spec.checkpoint for spec in core_specs]
    if any(path is None for path in core_paths):
        role = next(spec.name for spec in core_specs if spec.checkpoint is None)
        raise FileNotFoundError(f"Missing checkpoint for role: {role}")
    if len(set(core_paths)) != len(core_paths):
        raise ValueError(f"Checkpoint paths must be unique: {core_paths}")

    root = config.vehicle_detector.checkpoint.parent.parent.parent  # type: ignore[union-attr]
    for spec in core_specs:
        relative_path, classes = expected_core[spec.name]
        if not spec.available:
            raise FileNotFoundError(f"Missing checkpoint for {spec.name}: {spec.checkpoint}")
        expected_path = root / relative_path
        if spec.checkpoint != expected_path:
            raise ValueError(
                f"Checkpoint has wrong role for {spec.name}: "
                f"expected={expected_path}, actual={spec.checkpoint}"
            )
        if spec.classes != classes:
            raise ValueError(f"Class contract is wrong for {spec.name}: {spec.classes}")
        if spec.task != "detect":
            raise ValueError(f"Unsupported task for {spec.name}: {spec.task}")

    stop_spec = config.stop_line_detector
    if stop_spec.name != STOP_LINE_DETECTOR:
        raise ValueError(f"Unexpected optional stop-line role: {stop_spec.name}")
    if stop_spec.required:
        raise ValueError("YOLO-D stop_line_detector must remain optional (required=False)")
    if stop_spec.classes != STOP_LINE_DETECTOR_CLASSES:
        raise ValueError(f"Class contract is wrong for {stop_spec.name}: {stop_spec.classes}")
    if stop_spec.task != "segment":
        raise ValueError("YOLO-D must use the segmentation task")
    if stop_spec.fallback_checkpoint is not None:
        raise ValueError(
            f"Automatic fallback checkpoint is not allowed for {stop_spec.name}: {stop_spec.fallback_checkpoint}"
        )
    if stop_spec.checkpoint is not None:
        if stop_spec.checkpoint in core_paths:
            raise ValueError(f"Checkpoint paths must be unique: {core_paths + [stop_spec.checkpoint]}")
        expected_stop_path = root / "models/yoloD/best.pt"
        if stop_spec.checkpoint != expected_stop_path:
            raise ValueError(
                f"Checkpoint has wrong role for {stop_spec.name}: "
                f"expected={expected_stop_path}, actual={stop_spec.checkpoint}"
            )
    if stop_spec.architecture is not None:
        expected_architecture = root / "models/yoloD/yolo11n-seg-cbam.yaml"
        if stop_spec.architecture != expected_architecture:
            raise ValueError(
                f"Architecture has wrong role for {stop_spec.name}: "
                f"expected={expected_architecture}, actual={stop_spec.architecture}"
            )


def validate_four_model_config(config: FunctionalModelConfig) -> None:
    """Strict validator requiring both core A/B/C and optional YOLO-D availability."""
    validate_three_model_config(config)
    if not config.stop_line_detector.available:
        raise FileNotFoundError(
            f"Missing checkpoint for {config.stop_line_detector.name}: {config.stop_line_detector.checkpoint}"
        )


def validate_class_mapping(model: Any, expected: tuple[str, ...]) -> None:
    """Fail early when a replacement checkpoint changes class semantics."""

    names = getattr(model, "names", {}) or {}
    actual = tuple(names[index] for index in sorted(names))
    if actual != expected:
        raise ValueError(f"Class mapping không tương thích: expected={expected}, actual={actual}")


def validate_segmentation_compatibility(model: Any) -> None:
    task = getattr(model, "task", None)
    if task != "segment":
        raise ValueError(f"YOLO-D is not a segmentation model: actual task={task!r}")


def validate_cbam_compatibility(model: Any, expected_layer: int = 17) -> None:
    layers = getattr(getattr(model, "model", None), "model", None)
    if layers is None or len(layers) <= expected_layer:
        raise ValueError("Checkpoint không có cấu trúc YOLO11-CBAM tương thích.")
    layer = layers[expected_layer]
    if layer.__class__.__name__ != "CBAM":
        raise ValueError(f"Không tìm thấy CBAM tại layer {expected_layer}.")
