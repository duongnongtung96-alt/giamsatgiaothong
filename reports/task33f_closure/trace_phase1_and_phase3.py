from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import pytesseract

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as a
from source.crossing_gate import CrossingGateRegistry
from source.media_analysis import MediaAnalysisContext, confirm_media_context, validate_confirmed_geometry
from source.spatial_intelligence import build_spatial_model_from_upload_context
from source.vehicle_zones import DetectionFilter, PreTrackByteTracker, VehicleZoneFilter
from source.violation_engine import SignalStateSmoother, StopLineConfig, ViolationEngine

OUT_DIR = ROOT / "reports" / "task33f_closure"
DUMP_DIR = OUT_DIR / "phase1_trace_dumps"
DUMP_DIR.mkdir(parents=True, exist_ok=True)
VIDEO_PATH = ROOT / "datasets" / "test_videos" / "Clip-12H-019.21-Vuot.mp4"


def imwrite_u(path: Path, img: np.ndarray) -> None:
    ok, enc = cv2.imencode(".png", img)
    if ok:
        path.write_bytes(enc.tobytes())


def main() -> None:
    a.configure_tesseract_if_available()
    loaded = a.load_models()
    ctx = MediaAnalysisContext(source_path=str(VIDEO_PATH), width=1572, height=1080, fps=29.88, frame_count=358)
    vg = validate_confirmed_geometry(
        {
            "vehicle_detection_roi": [400, 280, 1220, 1075],
            "signal_roi": [1190, 235, 1280, 415],
            "lane_roi": [460, 1070, 580, 320, 1060, 320, 1190, 1070],
            "allowed_direction": "up",
            "direction_vector": [820, 860, 820, 420],
            "stop_line": [610, 588, 1025, 588],
        },
        width=1572,
        height=1080,
    )
    cctx = confirm_media_context(ctx, vg, confirmed_by="admin_task33f")
    sm = build_spatial_model_from_upload_context(cctx)
    sl = StopLineConfig(stop_line_ratio=588 / 1080, stop_line_x1=610, stop_line_x2=1025, stop_line_y1=588, stop_line_y2=588, direction="up", enabled=True)
    df = DetectionFilter(lane_roi=cctx.lane_roi, corridor_rois=(cctx.lane_roi,), detection_roi=cctx.vehicle_detection_roi, road_y_min_ratio=0.18, enable_perspective_filter=True)
    trk = PreTrackByteTracker(frame_rate=29.88)
    vzf = VehicleZoneFilter(cctx.lane_roi, "up", corridor_rois=(cctx.lane_roi,), tracking_direction="up")
    ve = ViolationEngine(sl)
    cg = CrossingGateRegistry.from_spatial_model(sm, frame_shape=(1080, 1572))
    smoo = SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=4)
    ledger = a.VehicleTrackLedger()
    buf = a.TrackCropBuffer()
    thist: dict = {}

    trace_data: dict = {"case_b_pipeline": {}, "trajectory_f140_f210": []}

    # Instrument _ocr_multiframe_temporal_median to dump exact inputs & fused image
    orig_fused = a._ocr_multiframe_temporal_median

    def wrapped_fused(plate_candidates, *, vehicle_type=None):
        cands_meta = []
        patches = []
        aspects = []
        for idx, cand in enumerate(plate_candidates):
            pc = cand.get("plate_crop")
            fi = cand.get("frame_index")
            hsv = cv2.cvtColor(pc, cv2.COLOR_BGR2HSV) if (pc is not None and pc.ndim == 3) else None
            clipped = float(np.mean((hsv[:, :, 2] >= 245) & (hsv[:, :, 1] <= 35))) if hsv is not None else 0.0
            mean_sat = float(np.mean(hsv[:, :, 1])) if hsv is not None else 0.0
            pfile = DUMP_DIR / f"b_cand{idx}_f{fi}_w{pc.shape[1]}x{pc.shape[0]}_clip{int(clipped*100)}.png"
            imwrite_u(pfile, pc)
            patch = a._extract_deskewed_bright_plate_patch(pc) if (idx < 6 and clipped <= 0.45) else None
            if patch is not None:
                patches.append(patch)
                aspects.append(float(patch.shape[0]) / float(max(1, patch.shape[1])))
                imwrite_u(DUMP_DIR / f"b_patch{idx}_f{fi}_{patch.shape[1]}x{patch.shape[0]}.png", patch)
            cands_meta.append({
                "rank": idx,
                "frame_index": fi,
                "plate_wh": [int(pc.shape[1]), int(pc.shape[0])],
                "plate_conf": cand.get("plate_conf"),
                "plate_score": cand.get("plate_score"),
                "clipped_ratio": round(clipped, 3),
                "mean_sat": round(mean_sat, 1),
                "used_in_top6_median": patch is not None,
                "patch_wh": [int(patch.shape[1]), int(patch.shape[0])] if patch is not None else None,
            })
        fused_debug = []
        if len(patches) >= 3:
            med_asp = float(np.median(aspects))
            th = max(32, min(64, int(round(240 * med_asp))))
            aligned = [cv2.resize(p, (240, th), interpolation=cv2.INTER_LANCZOS4) for p in patches]
            fused = np.median(np.stack(aligned, axis=0), axis=0).astype(np.uint8)
            imwrite_u(DUMP_DIR / f"b_fused_240x{th}.png", fused)
            for sy in (1.0, 0.85, 0.72):
                v = fused if sy == 1.0 else cv2.resize(fused, (240, max(28, int(round(th * sy)))), interpolation=cv2.INTER_CUBIC)
                pad = cv2.copyMakeBorder(v, 32, 32, 32, 32, cv2.BORDER_CONSTANT, value=255)
                imwrite_u(DUMP_DIR / f"b_fused_sy{int(sy*100)}_{v.shape[1]}x{v.shape[0]}.png", pad)
                d = pytesseract.image_to_data(pad, config="--psm 7 --oem 3", output_type=pytesseract.Output.DICT, lang="eng")
                pairs = [(t, int(float(c))) for t, c in zip(d["text"], d["conf"]) if t.strip()]
                fused_debug.append({"sy": sy, "wh": [v.shape[1], v.shape[0]], "pairs": pairs})
        res = orig_fused(plate_candidates, vehicle_type=vehicle_type)
        trace_data["case_b_pipeline"]["called_temporal_median"] = True
        trace_data["case_b_pipeline"]["plate_candidates"] = cands_meta
        trace_data["case_b_pipeline"]["patches_used_count"] = len(patches)
        trace_data["case_b_pipeline"]["fused_debug"] = fused_debug
        trace_data["case_b_pipeline"]["temporal_median_return"] = res
        return res

    a._ocr_multiframe_temporal_median = wrapped_fused

    cap = cv2.VideoCapture(str(VIDEO_PATH))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 137)
    evs = []
    for fi in range(137, 212):
        ok, fr = cap.read()
        if not ok:
            break
        meta = {}
        _, e = a.process_traffic_frame(
            fr, 0.35, 0.25, 640, 640,
            source_id="task33f", frame_index=fi, timestamp_seconds=fi / 29.88,
            stop_line_config=sl, signal_roi=cctx.signal_roi, signal_roi_confirmed=True,
            violation_engine=ve, crossing_gates=cg, signal_smoother=smoo,
            detection_filter=df, vehicle_tracker=trk, vehicle_zone_filter=vzf,
            track_ledger=ledger, track_crop_buffer=buf, track_history=thist,
            spatial_model=sm, use_tracking=True, run_ocr=False, frame_metadata=meta,
        )
        if fi in range(140, 211):
            for tid, th_item in thist.items():
                if th_item.get("last_seen_frame") == fi:
                    trace_data["trajectory_f140_f210"].append({
                        "frame": fi,
                        "t_sec": round(fi / 29.88, 3),
                        "track_id": tid,
                        "cx": round(float(th_item["cx"]), 1),
                        "cy": round(float(th_item["cy"]), 1),
                        "signal": meta.get("signal_state"),
                    })
        if e:
            trace_data["case_b_pipeline"]["buffer_frames_at_event"] = [
                {"frame": c["frame_index"], "score": c["score"]}
                for c in buf.get_best_crops(track_id=e[0]["track_id"], journey_id=e[0].get("vehicle_journey_id"), limit=20)
            ]
            trace_data["case_b_pipeline"]["event_plate"] = e[0].get("plate")
            trace_data["case_b_pipeline"]["event_ocr_details"] = e[0].get("ocr_details")
            evs.extend(e)
    cap.release()

    # Compute movement vector & heading angle from trajectory f140..f210
    pts = trace_data["trajectory_f140_f210"]
    if len(pts) >= 2:
        p0, p_cross, p1 = pts[0], next((p for p in pts if p["frame"] == 180), pts[len(pts)//2]), pts[-1]
        dx = p1["cx"] - p0["cx"]
        dy = p1["cy"] - p0["cy"]
        # Angle relative to straight-up vector (0, -1)
        mag = math.hypot(dx, dy)
        cos_theta = (-dy) / max(1e-6, mag)
        angle_from_straight_deg = round(math.degrees(math.acos(max(-1.0, min(1.0, cos_theta)))), 2)
        trace_data["movement_analysis"] = {
            "start": p0,
            "crossing": p_cross,
            "end": p1,
            "dx_px": round(dx, 2),
            "dy_px": round(dy, 2),
            "angle_from_straight_up_deg": angle_from_straight_deg,
            "movement_classification": "STRAIGHT" if angle_from_straight_deg <= 15.0 else "TURN",
            "applicable_signal": "CIRCULAR_RED (straight)",
            "violation_valid_by_movement": angle_from_straight_deg <= 15.0,
        }

    out_json = OUT_DIR / "phase1_and_phase3_trace.json"
    out_json.write_text(json.dumps(trace_data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps({
        "movement_analysis": trace_data.get("movement_analysis"),
        "buffer_frames_at_event": trace_data["case_b_pipeline"].get("buffer_frames_at_event"),
        "plate_candidates": trace_data["case_b_pipeline"].get("plate_candidates"),
        "fused_debug": trace_data["case_b_pipeline"].get("fused_debug"),
        "event_plate": trace_data["case_b_pipeline"].get("event_plate"),
    }, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
