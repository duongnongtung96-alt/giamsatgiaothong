"""Environment, checkpoint SHA-256, CBAM layer-17, and runtime verification script.

Safe to run locally (Windows/Linux) or inside a Modal container.
Does NOT modify database records, checkpoints, or secrets.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

EXPECTED_SHA256 = {
    "yoloA": "af0d61101f345b0034e2444514a20e2dc1c6c0608b5d5c58d7f54ce4c8197dc7",
    "yoloB": "e1a3490112b73544aaad8d0960c1c7d46185338b0a1fcaeed24d6caa3a44c2f0",
    "yoloC": "41652fc8a0c83e675df6f29f60e3f63746fb841c0bba65f72bfcfd6045e9077d",
    "yoloD": "68575df006a5d0a60693bd22418727d80735664545ecafcfba955f24e95aa066",
}


def sha256_file(path: Path) -> tuple[str, int, bool]:
    data = path.read_bytes()
    is_lfs = data[:40].startswith(b"version https://git-lfs.github.com")
    return hashlib.sha256(data).hexdigest(), len(data), is_lfs


def verify_all() -> dict:
    report: dict = {"ok": True, "checks": {}}

    # 1. Checkpoint integrity & SHA-256
    ckpt_results = {}
    for name, expected in EXPECTED_SHA256.items():
        path = BASE_DIR / "models" / name / "best.pt"
        required = name != "yoloD"
        if not path.is_file():
            ckpt_results[name] = {
                "exists": False,
                "required": required,
                "status": "FAIL" if required else "OPTIONAL_MISSING",
            }
            if required:
                report["ok"] = False
            continue
        actual, size_bytes, is_lfs = sha256_file(path)
        matched = (actual == expected) and (not is_lfs)
        ckpt_results[name] = {
            "exists": True,
            "required": required,
            "size_bytes": size_bytes,
            "is_lfs_pointer": is_lfs,
            "sha256": actual,
            "sha256_match": matched,
            "status": "PASS" if matched else "FAIL",
        }
        if not matched:
            report["ok"] = False
    report["checks"]["checkpoints"] = ckpt_results

    # 2. CBAM in Ultralytics
    try:
        import ultralytics
        from ultralytics.nn.modules import conv as u_conv

        has_cbam = hasattr(u_conv, "CBAM")
        report["checks"]["ultralytics_cbam"] = {
            "ultralytics_version": ultralytics.__version__,
            "has_cbam": has_cbam,
            "status": "PASS" if has_cbam else "FAIL",
        }
        if not has_cbam:
            report["ok"] = False
    except Exception as exc:
        report["checks"]["ultralytics_cbam"] = {"status": "FAIL", "error": str(exc)}
        report["ok"] = False

    # 3. Load models via app.load_models() and verify exact LoadedModels contract
    try:
        t0 = time.perf_counter()
        import app as traffic_app
        from source.model_config import validate_cbam_compatibility

        loaded = traffic_app.load_models()
        elapsed = round(time.perf_counter() - t0, 3)

        validate_cbam_compatibility(loaded.vehicle_detector, expected_layer=17)
        validate_cbam_compatibility(loaded.signal_detector, expected_layer=17)
        validate_cbam_compatibility(loaded.plate_detector, expected_layer=17)
        if loaded.optional_stop_line_ready and loaded.stop_line_detector is not None:
            validate_cbam_compatibility(loaded.stop_line_detector, expected_layer=17)

        models_ok = bool(loaded.core_ready)
        report["checks"]["load_models"] = {
            "core_ready": loaded.core_ready,
            "optional_stop_line_ready": loaded.optional_stop_line_ready,
            "stop_line_status": loaded.stop_line_status,
            "device": loaded.device,
            "load_seconds": elapsed,
            "classes": {
                "yoloA": loaded.vehicle_detector.names,
                "yoloB": loaded.signal_detector.names,
                "yoloC": loaded.plate_detector.names,
                "yoloD": loaded.stop_line_detector.names if loaded.stop_line_detector is not None else None,
            },
            "status": "PASS" if models_ok else "FAIL",
        }
        if not models_ok:
            report["ok"] = False
    except Exception as exc:
        report["checks"]["load_models"] = {"status": "FAIL", "error": str(exc)}
        report["ok"] = False

    # 4. System binaries (FFmpeg & Tesseract)
    ffmpeg_bin = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")
    try:
        import app as traffic_app

        ffmpeg_bin = ffmpeg_bin or traffic_app.FFMPEG_BIN
        tesseract_bin = traffic_app.configure_tesseract_if_available()
    except Exception:
        tesseract_bin = shutil.which("tesseract") or ""

    report["checks"]["system_tools"] = {
        "ffmpeg": bool(ffmpeg_bin),
        "tesseract": bool(tesseract_bin),
        "status": "PASS" if (ffmpeg_bin and tesseract_bin) else "WARN",
    }

    # 5. SQLite integrity (read-only PRAGMA check)
    try:
        import app as traffic_app

        db_path = Path(traffic_app.DB_PATH)
        if db_path.is_file():
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
                journal_mode = con.execute("PRAGMA journal_mode").fetchone()[0]
            finally:
                con.close()
            db_ok = str(integrity).lower() == "ok"
            report["checks"]["sqlite"] = {
                "db_exists": True,
                "integrity_check": integrity,
                "journal_mode": journal_mode,
                "status": "PASS" if db_ok else "FAIL",
            }
            if not db_ok:
                report["ok"] = False
        else:
            report["checks"]["sqlite"] = {"db_exists": False, "status": "WARN"}
    except Exception as exc:
        report["checks"]["sqlite"] = {"status": "FAIL", "error": str(exc)}
        report["ok"] = False

    return report


if __name__ == "__main__":
    result = verify_all()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    sys.exit(0 if result["ok"] else 1)
