"""Task 33F: E2E preservation audit on all videos in datasets/test_videos (zero geometry override)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as app_mod  # noqa: E402

OUT_DIR = ROOT / "reports" / "task33f_closure" / "official_regression_e2e"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def main() -> None:
    loaded = app_mod.load_models()
    results: dict[str, dict] = {}
    for vp in sorted((ROOT / "datasets" / "test_videos").glob("*.mp4")):
        t0 = time.perf_counter()
        ctx = app_mod.estimate_upload_context(
            vp, loaded.vehicle_detector, conf=0.35, imgsz=640,
            signal_detector=loaded.signal_detector,
            stop_line_detector=loaded.stop_line_detector,
        )
        out_mp4 = OUT_DIR / (vp.stem + "_e2e.mp4")
        res = app_mod.process_video(
            vp, out_mp4, 0.35, 0.25, 640, 640,
            session_id="reg33f-" + vp.stem[:12].replace(" ", "_"),
            persist_events=False,
            camera_id="CAM-01",
            source_mode="upload",
            media_context_override=ctx,
        )
        evs = res.get("violation_events") or []
        summary = {
            "decision_state": ctx.decision_state,
            "is_violation_ready": ctx.is_violation_ready,
            "stop_line": list(ctx.stop_line) if ctx.stop_line else None,
            "signal_roi": list(ctx.signal_roi) if ctx.signal_roi else None,
            "signal_state_counts": res.get("signal_state_counts"),
            "violation_count": len(evs),
            "violations": [
                {
                    "track_id": e.get("track_id"),
                    "vehicle_type": e.get("vehicle_type"),
                    "crossing_frame": e.get("crossing_frame_index"),
                    "confirm_frame": e.get("frame_index"),
                    "crossing_signal": e.get("crossing_signal_state"),
                    "plate": e.get("plate"),
                    "raw_ocr": e.get("raw_ocr"),
                    "ocr_confidence": e.get("ocr_confidence"),
                    "vehicle_crop_path": e.get("vehicle_crop_path"),
                    "plate_crop_path": e.get("plate_crop_path"),
                }
                for e in evs
            ],
            "elapsed_s": round(time.perf_counter() - t0, 2),
        }
        results[vp.name] = summary
        plates = [e.get("plate") for e in evs]
        print(
            f"{vp.name[:34]:34s} | {ctx.decision_state:18s} | viol={len(evs)} | plates={plates} "
            f"| sig={res.get('signal_state_counts')} | {summary['elapsed_s']}s",
            flush=True,
        )
    (OUT_DIR / "all_official_e2e_summary.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("SAVED all_official_e2e_summary.json")


if __name__ == "__main__":
    main()
