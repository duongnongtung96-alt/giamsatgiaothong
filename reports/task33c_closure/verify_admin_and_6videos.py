from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "reports" / "task33c_closure"
OUT_DIR.mkdir(parents=True, exist_ok=True)
ISOLATED_DB = OUT_DIR / "task33c_e2e_isolated.db"
ISOLATED_OUT = OUT_DIR / "e2e_outputs"
ISOLATED_UP = OUT_DIR / "e2e_uploads"
ISOLATED_OUT.mkdir(parents=True, exist_ok=True)
ISOLATED_UP.mkdir(parents=True, exist_ok=True)
if ISOLATED_DB.exists():
    ISOLATED_DB.unlink()

os.environ["TRAFFIC_AI_DB_PATH"] = str(ISOLATED_DB)
os.environ["TRAFFIC_AI_OUTPUT_DIR"] = str(ISOLATED_OUT)
os.environ["TRAFFIC_AI_UPLOAD_DIR"] = str(ISOLATED_UP)
sys.path.insert(0, str(ROOT))

import app as traffic_app


def main() -> None:
    videos = sorted((ROOT / "datasets" / "test_videos").glob("*.mp4"))
    results = []
    with traffic_app.app.test_client() as client:
        with patch.object(traffic_app, "admin_is_authenticated", return_value=True):
            for vpath in videos:
                t0 = time.perf_counter()
                with vpath.open("rb") as fh:
                    resp = client.post(
                        "/api/upload",
                        data={
                            "mode": "monitoring",
                            "camera_id": "CAM-01",
                            "conf_a": "0.35",
                            "conf_b": "0.25",
                            "imgsz_a": "640",
                            "imgsz_b": "640",
                            "source_file": (fh, vpath.name),
                        },
                        content_type="multipart/form-data",
                    )
                payload = resp.get_json() or {}
                job_id = payload.get("job_id")
                final_data: dict = {}
                if resp.status_code == 200 and job_id:
                    for _ in range(240):
                        jresp = client.get(f"/api/jobs/{job_id}")
                        final_data = jresp.get_json() or {}
                        if final_data.get("status") in {"completed", "failed", "needs_confirmation", "ready_to_confirm"}:
                            break
                        time.sleep(0.5)
                elapsed = round(time.perf_counter() - t0, 2)
                stats = final_data.get("stats") or {}
                events = stats.get("violation_events") or []
                ev_summary = []
                for ev in events:
                    ocr_d = ev.get("ocr_details") or {}
                    ev_summary.append({
                        "track_id": ev.get("track_id"),
                        "vehicle_type": ev.get("vehicle_type"),
                        "plate": ev.get("plate"),
                        "raw_ocr": ocr_d.get("raw_ocr"),
                        "ocr_reason": ocr_d.get("ocr_reason"),
                        "crossing_timestamp_seconds": ev.get("crossing_timestamp_seconds"),
                        "has_original": bool(ev.get("original_frame_path")),
                        "has_annotated": bool(ev.get("evidence_path")),
                        "has_vehicle_crop": bool(ev.get("vehicle_crop_path")),
                        "has_plate_crop": bool(ev.get("plate_crop_path")),
                    })
                results.append({
                    "filename": vpath.name,
                    "upload_http_status": resp.status_code,
                    "job_status": final_data.get("status"),
                    "elapsed_s": elapsed,
                    "geometry_decision": (final_data.get("geometry") or {}).get("geometry_decision") or (stats.get("geometry") or {}).get("geometry_decision"),
                    "violations": len(events),
                    "events": ev_summary,
                    "output_url": final_data.get("output_url"),
                    "error": final_data.get("error"),
                })

    summary = {
        "runtime_tmp_dir": str(traffic_app.RUNTIME_TMP_DIR),
        "official_6_videos_admin_api": results,
    }
    out_json = OUT_DIR / "verify_admin_and_6videos.json"
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
