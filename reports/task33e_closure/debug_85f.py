from __future__ import annotations

import json
import sys
from pathlib import Path
import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import app as a
from source.media_analysis import MediaAnalysisContext, validate_confirmed_geometry, confirm_media_context
from source.vehicle_zones import DetectionFilter, PreTrackByteTracker, VehicleZoneFilter
from source.violation_engine import StopLineConfig, ViolationEngine, SignalStateSmoother
from source.crossing_gate import CrossingGateRegistry
from source.spatial_intelligence import build_spatial_model_from_upload_context

m = a.load_models()
vp = ROOT / "datasets" / "test_videos" / "Clip-12H-019.21-Vuot.mp4"
ctx = MediaAnalysisContext(source_path=str(vp), width=1572, height=1080, fps=29.88, frame_count=358)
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
cctx = confirm_media_context(ctx, vg, confirmed_by="admin")
sm = build_spatial_model_from_upload_context(cctx)
sl = StopLineConfig(stop_line_ratio=588 / 1080, stop_line_x1=610, stop_line_x2=1025, stop_line_y1=588, stop_line_y2=588, direction="up", enabled=True)
df = DetectionFilter(lane_roi=cctx.lane_roi, corridor_rois=(cctx.lane_roi,), detection_roi=cctx.vehicle_detection_roi, road_y_min_ratio=0.18, enable_perspective_filter=True)
trk = PreTrackByteTracker(frame_rate=29.88)
vzf = VehicleZoneFilter(cctx.lane_roi, "up", corridor_rois=(cctx.lane_roi,), tracking_direction="up")
ve = ViolationEngine(sl)
_orig_forget = ve.forget_track
_orig_eval = ve.evaluate
def _log_forget(tid):
    import traceback
    caller = traceback.extract_stack()[-2]
    print(f"  FORGET_TRACK({tid}) at {Path(caller.filename).name}:{caller.lineno}")
    return _orig_forget(tid)
def _log_eval(det, **kw):
    res = _orig_eval(det, **kw)
    if det.frame_index in {141, 145, 178, 179, 180, 181, 182, 183, 184, 185}:
        print(f"  EVAL f={det.frame_index} tid={det.track_id} sig={kw.get('signal_state')} dir_ok={kw.get('direction_allowed')} res={res} hist={ve.history.get(det.track_id, {}).get('event_state')}")
    return res
ve.forget_track = _log_forget
ve.evaluate = _log_eval
cg = CrossingGateRegistry.from_spatial_model(sm, frame_shape=(1080, 1572))
smoo = SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=4)
ledger = a.VehicleTrackLedger()
buf = a.TrackCropBuffer()
thist = {}

cap = cv2.VideoCapture(str(vp))
cap.set(cv2.CAP_PROP_POS_FRAMES, 140)
evs = []
for fi in range(140, 225):
    ok, fr = cap.read()
    if not ok:
        break
    meta = {}
    _, e = a.process_traffic_frame(
        fr, 0.35, 0.25, 640, 640,
        source_id="test", frame_index=fi, timestamp_seconds=fi / 29.88,
        stop_line_config=sl, signal_roi=cctx.signal_roi, signal_roi_confirmed=True,
        violation_engine=ve, crossing_gates=cg, signal_smoother=smoo,
        detection_filter=df, vehicle_tracker=trk, vehicle_zone_filter=vzf,
        track_ledger=ledger, track_crop_buffer=buf, track_history=thist, spatial_model=sm,
        use_tracking=True, run_ocr=False, frame_metadata=meta,
    )
    evs.extend(e)
    if fi in {178, 179, 180, 181, 182, 183, 184, 185}:
        print(f"F{fi}: sig={meta.get('signal_state')} ve_hist={ve.history.get(1)} evs={len(e)} rec_j={ve.recorded_journeys}")
cap.release()
print("EVENTS:", len(evs))
for ev in evs:
    print("EVENT DETAIL:", json.dumps({k: ev.get(k) for k in ("track_id", "vehicle_type", "plate", "crossing_timestamp_seconds", "signal_state", "ocr_details", "crop_meta")}, indent=2, default=str))
print("DF:", df.as_dict() if hasattr(df, "as_dict") else vars(df))
print("VZF:", vzf.as_dict() if hasattr(vzf, "as_dict") else vars(vzf))
for cid, g in cg.gates.items():
    print("GATE CANDIDATES", cid, {k: str(v) for k, v in g.candidates.items()})
print("VE DICT:", {k: str(v)[:300] for k, v in vars(ve).items() if k != "config"})
