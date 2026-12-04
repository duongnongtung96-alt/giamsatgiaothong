"""Real MP4 upload/poll/download verification using isolated storage only."""
from __future__ import annotations

import argparse
import cProfile
import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import threading
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit_results(runtime, run_dir: Path) -> None:
    """Run final regression and decode every output frame; no production writes."""
    baseline = json.loads((ROOT/'results/video_repair/baseline/api_verification.json').read_text(encoding='utf-8'))
    protected = {name: digest(ROOT/name) for name in baseline['protected_before']}
    environment = dict(os.environ, PYTHONIOENCODING='utf-8')
    command = [sys.executable,'-m','unittest','discover','-s','tests','-p','test*.py','-v']
    completed = subprocess.run(command,cwd=ROOT,env=environment,capture_output=True,encoding='utf-8',errors='replace',timeout=120)
    log = completed.stdout+'\n'+completed.stderr
    (run_dir/'unittest.log').write_text(log,encoding='utf-8')
    cases = []
    for name in ('final_4k','final_h264','empty_output','acceptance'):
        path = ROOT/'results/video_repair'/name/'api_verification.json'
        if not path.is_file():
            continue
        result = json.loads(path.read_text(encoding='utf-8'))
        stats = result['job'].get('stats',{})
        video_path = Path(stats.get('output_video',{}).get('path',''))
        cap = runtime.cv2.VideoCapture(str(video_path))
        decoded = 0
        first = None
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                if first is None:
                    first = frame.copy()
                decoded += 1
        finally:
            cap.release()
        if first is not None:
            runtime.write_evidence_image(run_dir/f'{name}_preview.jpg',first)
        cases.append({'name':name,'job_status':result['job'].get('status'),'frames_reported':stats.get('total_frames'),'frames_decoded':decoded,'all_frames_decoded':decoded==stats.get('total_frames'),'result_path':str(video_path),'detection_counts':stats.get('detection_counts'),'signal_state_counts':stats.get('signal_state_counts'),'total_seconds':stats.get('total_seconds'),'transcode_seconds':stats.get('transcode_seconds'),'timings':stats.get('timings'),'range_response':result.get('range_response')})
    db=sqlite3.connect(f'{(ROOT/"data/traffic_evidence.db").as_uri()}?mode=ro',uri=True)
    try:
        counts={table:db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in ('violations','camera_zones','admin_accounts')}
        integrity=db.execute('PRAGMA integrity_check').fetchone()[0]
    finally:
        db.close()
    after={name:digest(ROOT/name) for name in protected}
    import importlib.metadata
    import pytesseract
    runtime.configure_tesseract_if_available()
    packages={name:importlib.metadata.version(name) for name in ('Flask','opencv-python','torch','numpy','ultralytics','pytesseract')}
    match=re.search(r'Ran (\d+) tests',log)
    summary={'unittest_command':command,'unittest_exit_code':completed.returncode,'unittest_count':int(match.group(1)) if match else None,'unittest_log':str(run_dir/'unittest.log'),'cases':cases,'production_db_counts':counts,'production_db_integrity':integrity,'protected_unchanged_since_baseline':after==baseline['protected_before'],'protected_unchanged_during_audit':after==protected,'protected_hashes':after,'python':sys.executable,'python_version':sys.version,'packages':packages,'ffmpeg':runtime.FFMPEG_BIN,'tesseract':str(pytesseract.get_tesseract_version()),'device':runtime.get_runtime_device()}
    (run_dir/'final_verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=True,indent=2),flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--name', default='baseline')
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--port', type=int, default=5057)
    parser.add_argument('--source', default='datasets/test_videos/test_traffic.mp4')
    parser.add_argument('--prepare-short', action='store_true')
    parser.add_argument('--conf-a', type=float, default=.35)
    parser.add_argument('--conf-b', type=float, default=.25)
    parser.add_argument('--audit', action='store_true')
    parser.add_argument('--mode', choices=('analysis','monitoring'), default='analysis')
    parser.add_argument('--config', type=Path)
    parser.add_argument('--profile', action='store_true', help='Profile the real background worker, including ByteTrack.update')
    args = parser.parse_args()
    run_dir = ROOT / 'results' / 'video_repair' / args.name
    for folder in ('uploads', 'outputs', 'data'):
        (run_dir / folder).mkdir(parents=True, exist_ok=True)
    os.environ['TRAFFIC_AI_DB_PATH'] = str(run_dir / 'data/evidence.db')
    os.environ['TRAFFIC_AI_UPLOAD_DIR'] = str(run_dir / 'uploads')
    os.environ['TRAFFIC_AI_OUTPUT_DIR'] = str(run_dir / 'outputs')
    os.environ['TRAFFIC_AI_MODEL_MODE'] = 'three_models'
    logging.basicConfig(level=logging.INFO, handlers=[logging.FileHandler(run_dir / 'server.log', encoding='utf-8'), logging.StreamHandler()])
    import app as runtime
    if args.prepare_short:
        source = ROOT / 'uploads/03f9a57f860c4a179c6def130c5f275b_videoTest (1).mp4'
        destination = ROOT / 'results/video_repair/inputs/cctv_6s.mp4'
        destination.parent.mkdir(parents=True, exist_ok=True)
        cap = runtime.cv2.VideoCapture(str(source))
        fps = cap.get(runtime.cv2.CAP_PROP_FPS)
        size = (int(cap.get(runtime.cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(runtime.cv2.CAP_PROP_FRAME_HEIGHT)))
        writer = runtime.cv2.VideoWriter(str(destination), runtime.cv2.VideoWriter_fourcc(*'mp4v'), fps, size)
        if not writer.isOpened():
            raise RuntimeError('Cannot prepare real CCTV excerpt')
        count = 0
        try:
            for _ in range(int(fps * 6)):
                ok, frame = cap.read()
                if not ok:
                    break
                writer.write(frame)
                count += 1
        finally:
            cap.release()
            writer.release()
        destination.with_suffix('.json').write_text(json.dumps({'source': str(source.relative_to(ROOT)), 'source_sha256': digest(source), 'first_frame': 0, 'last_frame': count - 1, 'fps': fps, 'frames': count, 'resize': False, 'synthetic': False}, indent=2), encoding='utf-8')
        print(str(destination))
        return
    # Also protect baseline code which predates the environment overrides.
    runtime.DB_PATH = run_dir / 'data/evidence.db'
    runtime.UPLOAD_DIR = run_dir / 'uploads'
    runtime.OUTPUT_DIR = run_dir / 'outputs'
    profiler = cProfile.Profile() if args.profile else None
    profile_done = threading.Event()
    if profiler is not None:
        original_worker = runtime.process_uploaded_file
        def profiled_worker(*worker_args):
            try:
                return profiler.runcall(original_worker,*worker_args)
            finally:
                profiler.dump_stats(str(run_dir/'worker_profile.pstats'))
                profile_done.set()
        runtime.process_uploaded_file = profiled_worker
    if args.audit:
        audit_results(runtime,run_dir)
        return
    if args.serve:
        runtime.app.run(host='127.0.0.1', port=args.port, debug=False, use_reloader=False, threaded=True)
        return
    protected = [ROOT / 'data/traffic_evidence.db', *sorted((ROOT / 'models').glob('**/*.pt'))]
    before = {str(path.relative_to(ROOT)): digest(path) for path in protected}
    db = sqlite3.connect(f'{(ROOT / "data/traffic_evidence.db").as_uri()}?mode=ro', uri=True)
    schema = [dict(zip(('name', 'sql'), row)) for row in db.execute("SELECT name, sql FROM sqlite_master WHERE type='table'")]
    db.close()
    client = runtime.app.test_client()
    camera_id = 'CAM-01'
    if args.config:
        zone = json.loads(args.config.read_text(encoding='utf-8'))
        camera_id = zone.pop('camera_id')
        runtime.save_camera_zone(camera_id,zone)
    if args.mode == 'monitoring':
        password = secrets.token_urlsafe(24)
        runtime.create_admin_account('integration_admin',password)
        login = client.post('/api/login',json={'username':'integration_admin','password':password})
        if login.status_code != 200:
            raise RuntimeError('Cannot authenticate isolated integration admin')
    source = ROOT / args.source
    started = time.perf_counter()
    with source.open('rb') as handle:
        uploaded = client.post('/api/upload', data={'source_file': (handle, source.name), 'mode': args.mode, 'camera_id':camera_id, 'conf_a': str(args.conf_a), 'conf_b': str(args.conf_b)}, content_type='multipart/form-data')
    payload = uploaded.get_json()
    history = []
    job = {}
    if uploaded.status_code == 200 and payload.get('job_id'):
        while time.perf_counter() - started < 1200:
            job = client.get('/api/jobs/' + payload['job_id']).get_json()
            stage = (job.get('status'), job.get('progress'), job.get('message'))
            if not history or tuple(history[-1]['stage']) != stage:
                history.append({'elapsed_s': round(time.perf_counter() - started, 3), 'stage': stage})
                print(json.dumps(history[-1], ensure_ascii=True), flush=True)
            if job.get('status') in {'done', 'error'}:
                break
            time.sleep(0.5)
    playback = {}
    if job.get('result_url'):
        with client.get(job['result_url'], headers={'Range': 'bytes=0-1023'}) as response:
            playback = {'status': response.status_code, 'mimetype': response.mimetype, 'bytes': len(response.data), 'content_range': response.headers.get('Content-Range')}
    after = {str(path.relative_to(ROOT)): digest(path) for path in protected}
    if profiler is not None:
        if not profile_done.wait(10):
            raise RuntimeError('Worker profile did not finish')
        import pstats
        stats=pstats.Stats(profiler)
        selected=[]
        for (file,line,function),(primitive,calls,own,cumulative,callers) in stats.stats.items():
            if (file.endswith('byte_tracker.py') and function=='update') or (file.endswith('app.py') and function in {'process_traffic_frame','ocr_plate_details','transcode_video_for_web'}):
                selected.append({'file':file,'line':line,'function':function,'calls':calls,'own_seconds':own,'cumulative_seconds':cumulative})
        (run_dir/'worker_profile.json').write_text(json.dumps(selected,indent=2),encoding='utf-8')
    report = {'source': str(source.relative_to(ROOT)), 'source_sha256': digest(source), 'upload_status': uploaded.status_code, 'upload_response': payload, 'job': job, 'history': history, 'elapsed_s': round(time.perf_counter() - started, 3), 'range_response': playback, 'production_schema': schema, 'protected_before': before, 'protected_after': after, 'protected_unchanged': before == after}
    (run_dir / 'api_verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': job.get('status'), 'message': job.get('message'), 'elapsed_s': report['elapsed_s'], 'protected_unchanged': before == after}, ensure_ascii=True), flush=True)


if __name__ == '__main__':
    main()
