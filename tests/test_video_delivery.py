import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from _test_support import app_module as runtime
from source.media_analysis import MediaAnalysisContext


class VideoDeliveryTests(unittest.TestCase):
    def login_admin(self, client):
        runtime.create_admin_account("test_admin_delivery", "Strong-delivery-password!")
        response = client.post(
            "/api/login",
            data={"employeeCode": "test_admin_delivery", "password": "Strong-delivery-password!"},
        )
        self.assertIn(response.status_code, {200, 302})
        return client

    def test_upload_page_contains_geometry_confirmation_controls(self):
        response = runtime.app.test_client().get('/')
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertNotIn('geometryConfirmPanel', body)
        self.assertNotIn('uploadGeometryCanvas', body)
        self.assertNotIn('/confirm-geometry', body)

    def test_oversized_request_returns_json_error(self):
        client = self.login_admin(runtime.app.test_client())
        with patch.dict(runtime.app.config, MAX_CONTENT_LENGTH=64):
            response = client.post('/api/upload', data={'source_file': (io.BytesIO(b'x' * 128), 'large.mp4')})
        self.assertEqual(response.status_code, 413)
        self.assertIn('100', response.get_json()['error'])

    def test_uncertain_video_geometry_runs_auto_analysis_without_persisting_results(self):
        import cv2
        import numpy as np
        from source.media_analysis import MediaAnalysisContext
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / 'codec_case.mp4'
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'mp4v'), 5, (64, 48))
            self.assertTrue(writer.isOpened())
            writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
            writer.release()
            context = MediaAnalysisContext(source_path=video.name, width=64, height=48, fps=5, frame_count=1)
            with patch.object(runtime, 'UPLOAD_DIR', root), \
                 patch.object(runtime, 'load_models', return_value=runtime.LoadedModels(object(), object(), object(), None, 'cpu')), \
                 patch.object(runtime, 'estimate_upload_context', return_value=context), \
                 patch.object(runtime, 'process_video', return_value={
                     'output_video': {'path': str(root / 'result.mp4'), 'web_ready': True},
                 }) as official_run:
                runtime.process_uploaded_file('codec-case', video, .35, .25, 640, 640)
                official_run.assert_called_once()
                self.assertFalse(official_run.call_args.kwargs['persist_events'])
            job = runtime.JOB_STATUS.pop('codec-case')
            self.assertEqual(job['status'], 'done')
            self.assertIn('result_url', job)
            runtime.UPLOAD_JOB_CONTEXTS.pop('codec-case', None)
            runtime.UPLOAD_JOB_RUNTIME.pop('codec-case', None)

    def test_geometry_confirmation_queues_official_restart_only_after_validation(self):
        context = MediaAnalysisContext(source_path='source.mp4', width=640, height=360, fps=25, frame_count=100)
        runtime.JOB_STATUS['confirm-case'] = {'status': 'needs_confirmation'}
        runtime.UPLOAD_JOB_CONTEXTS['confirm-case'] = context
        runtime.UPLOAD_JOB_RUNTIME['confirm-case'] = {'mode': 'analysis', 'file_path': Path('source.mp4'), 'preview_path': Path('preview.jpg')}
        class DeferredThread:
            def __init__(self, *args, **kwargs): self.started = False
            def start(self): self.started = True
        payload = {
            'vehicle_detection_roi': [0, 0, 640, 360], 'signal_roi': [500, 0, 630, 100],
            'stop_line': [50, 250, 600, 255], 'lane_roi': [100, 100, 550, 100, 600, 350, 80, 350],
            'allowed_direction': 'down', 'direction_vector': [300, 120, 300, 220],
        }
        try:
            with patch.object(runtime.threading, 'Thread', DeferredThread):
                client = self.login_admin(runtime.app.test_client())
                response = client.post('/api/jobs/confirm-case/confirm-geometry', json=payload)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(runtime.JOB_STATUS['confirm-case']['phase'], 'official')
            self.assertEqual(runtime.UPLOAD_JOB_CONTEXTS['confirm-case'].decision_state, 'ADMIN_CONFIRMED')
            self.assertTrue(runtime.UPLOAD_JOB_CONTEXTS['confirm-case'].is_violation_ready)
        finally:
            runtime.JOB_STATUS.pop('confirm-case', None)
            runtime.UPLOAD_JOB_CONTEXTS.pop('confirm-case', None)
            runtime.UPLOAD_JOB_RUNTIME.pop('confirm-case', None)

    def test_geometry_confirmation_rejects_missing_stop_line_without_starting(self):
        context = MediaAnalysisContext(source_path='source.mp4', width=640, height=360, fps=25, frame_count=100)
        runtime.JOB_STATUS['confirm-invalid'] = {'status': 'needs_confirmation'}
        runtime.UPLOAD_JOB_CONTEXTS['confirm-invalid'] = context
        runtime.UPLOAD_JOB_RUNTIME['confirm-invalid'] = {'mode': 'analysis'}
        try:
            client = self.login_admin(runtime.app.test_client())
            response = client.post('/api/jobs/confirm-invalid/confirm-geometry', json={})
            self.assertEqual(response.status_code, 400)
            self.assertEqual(runtime.JOB_STATUS['confirm-invalid']['status'], 'needs_confirmation')
        finally:
            runtime.JOB_STATUS.pop('confirm-invalid', None)
            runtime.UPLOAD_JOB_CONTEXTS.pop('confirm-invalid', None)
            runtime.UPLOAD_JOB_RUNTIME.pop('confirm-invalid', None)

    def test_pending_geometry_job_can_be_cancelled_without_deleting_source(self):
        with tempfile.TemporaryDirectory() as directory:
            preview = Path(directory) / 'preview.jpg'
            source = Path(directory) / 'source.mp4'
            preview.write_bytes(b'preview')
            source.write_bytes(b'kept')
            runtime.JOB_STATUS['cancel-case'] = {'status': 'needs_confirmation'}
            runtime.UPLOAD_JOB_CONTEXTS['cancel-case'] = MediaAnalysisContext(source_path='source.mp4', width=10, height=10, fps=1, frame_count=1)
            runtime.UPLOAD_JOB_RUNTIME['cancel-case'] = {'preview_path': preview, 'file_path': source}
            try:
                client = self.login_admin(runtime.app.test_client())
                response = client.post('/api/jobs/cancel-case/cancel-geometry')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(runtime.JOB_STATUS['cancel-case']['status'], 'cancelled')
                self.assertFalse(preview.exists())
                self.assertTrue(source.exists())
            finally:
                runtime.JOB_STATUS.pop('cancel-case', None)
                runtime.UPLOAD_JOB_CONTEXTS.pop('cancel-case', None)
                runtime.UPLOAD_JOB_RUNTIME.pop('cancel-case', None)

    def test_job_error_releases_inference_lock(self):
        with patch.object(runtime, 'process_image', side_effect=RuntimeError('readable error')):
            runtime.run_uploaded_job('error-case', runtime.UPLOAD_DIR / 'input.png', .35, .25, 640, 640)
        self.assertEqual(runtime.JOB_STATUS.pop('error-case')['status'], 'error')
        acquired = []
        def check():
            ok = runtime.INFERENCE_LOCK.acquire(timeout=1)
            acquired.append(ok)
            if ok:
                runtime.INFERENCE_LOCK.release()
        thread = threading.Thread(target=check)
        thread.start()
        thread.join(2)
        self.assertEqual(acquired, [True])

    def test_results_support_range_and_download(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'OUTPUT_DIR', Path(directory)):
            (Path(directory) / 'range.mp4').write_bytes(b'0123456789abcdef')
            client = self.login_admin(runtime.app.test_client())
            with client.get('/results/range.mp4', headers={'Range': 'bytes=3-7'}) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.data, b'34567')
                self.assertEqual(response.mimetype, 'video/mp4')
            with client.get('/results/range.mp4?download=1') as response:
                self.assertIn('attachment', response.headers['Content-Disposition'])

    def test_queue_limit_has_explanatory_error(self):
        import cv2
        import numpy as np
        _, encoded = cv2.imencode('.png',np.zeros((8,8,3),dtype=np.uint8))
        with patch.dict(runtime.JOB_STATUS, {'one':{'status':'queued'},'two':{'status':'processing'}}, clear=True):
            client = self.login_admin(runtime.app.test_client())
            response = client.post('/api/upload',data={'source_file':(io.BytesIO(encoded.tobytes()),'queue_test.png')})
        self.assertEqual(response.status_code,429)
        self.assertTrue(response.get_json()['error'])

    def test_video_duration_limit_is_enforced_before_queueing(self):
        fake_info = {"readable": True, "frames": 1810, "width": 640, "height": 360, "fps": 10.0}
        with patch.object(runtime, 'inspect_video_file', return_value=fake_info):
            with self.assertRaisesRegex(ValueError, '180 giây'):
                runtime.validate_media_file(Path('over_limit.mp4'), 'video/mp4')

    def test_video_duration_limit_accepts_exact_boundary(self):
        fake_info = {"readable": True, "frames": 1800, "width": 640, "height": 360, "fps": 10.0}
        with patch.object(runtime, 'inspect_video_file', return_value=fake_info):
            result = runtime.validate_media_file(Path('at_limit.mp4'), 'video/mp4')
        self.assertEqual(result['duration_seconds'], 180.0)


if __name__ == '__main__':
    unittest.main()
