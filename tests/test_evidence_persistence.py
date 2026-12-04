"""Isolated persistence tests with simulated detections/capture, not real violations."""
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

from _test_support import app_module as runtime
from test_three_model_runtime import result


class EvidencePersistenceTests(unittest.TestCase):
    def run_sequence(self, directory, fail_write=False):
        frame = np.full((200, 300, 3), 100, dtype=np.uint8)
        vehicle, signal, plate = MagicMock(), MagicMock(), MagicMock()
        vehicle.names = {0:'bus',1:'car',2:'motorbike',3:'truck'}
        vehicle.track.side_effect = [[result(frame, vehicle.names, [[40,y-20,100,y+20,7,.9,1]])] for y in (60,70,120,125)]
        signal.predict.return_value = [result(frame, {0:'green',1:'red',2:'yellow'}, [[5,5,30,30,.9,1]])]
        plate.predict.return_value = [result(frame, {0:'license_plate'}, [[5,10,35,25,.9,0]])]
        cap = MagicMock()
        cap.isOpened.return_value = True
        cap.get.side_effect = lambda key: {cv2.CAP_PROP_FPS:10,cv2.CAP_PROP_FRAME_WIDTH:300,cv2.CAP_PROP_FRAME_HEIGHT:200,cv2.CAP_PROP_FRAME_COUNT:4}.get(key, 0)
        cap.read.side_effect = [(True,frame.copy()) for _ in range(4)] + [(False,None)]
        writer = MagicMock()
        writer.isOpened.return_value = True
        output = Path(directory) / 'outputs'
        output.mkdir()
        db_path = Path(directory) / 'evidence.db'
        with ExitStack() as stack:
            stack.enter_context(patch.object(runtime, 'DB_PATH', db_path))
            stack.enter_context(patch.object(runtime, 'OUTPUT_DIR', output))
            stack.enter_context(patch.object(runtime, 'load_models', return_value=runtime.LoadedModels(vehicle, signal, plate, None, 'cpu')))
            reset_tracker = stack.enter_context(patch.object(runtime, 'reset_tracking_state'))
            stack.enter_context(patch.object(runtime, 'get_camera_zone', return_value={'stop_line_ratio':.5,'stop_line_x1':0,'stop_line_x2':300,'stop_line_configured':True,'signal_roi':[0,0,50,50],'lane_roi':[0,0,300,200],'allowed_direction':'down'}))
            stack.enter_context(patch.object(runtime.cv2, 'VideoCapture', return_value=cap))
            stack.enter_context(patch.object(runtime.cv2, 'VideoWriter', return_value=writer))
            stack.enter_context(patch.object(runtime, 'transcode_video_for_web', return_value={'path':str(output/'simulated.mp4'),'web_ready':False}))
            stack.enter_context(patch.object(runtime, 'ocr_plate_details', return_value={'raw_ocr':'?', 'normalized_ocr':'UNKNOWN','validation_status':'unverified'}))
            if fail_write:
                stack.enter_context(patch.object(runtime, 'write_evidence_image', side_effect=RuntimeError('disk failure')))
            runtime.initialize_evidence_db()
            if fail_write:
                with self.assertRaisesRegex(RuntimeError, 'disk failure'):
                    runtime.process_video(Path(directory)/'simulated_input.mp4', output/'simulated.mp4', .35,.25,640,640,persist_events=True,session_id='test-sequence')
                with runtime.get_db_connection() as connection:
                    self.assertEqual(connection.execute('SELECT COUNT(*) FROM violations').fetchone()[0],0)
            else:
                summary = runtime.process_video(Path(directory)/'simulated_input.mp4', output/'simulated.mp4', .35,.25,640,640,persist_events=True,session_id='test-sequence')
                self.assertEqual(summary['persisted_event_count'],1)
                self.assertEqual(vehicle.track.call_count, 4)
                self.assertTrue(all(call.kwargs['persist'] is True for call in vehicle.track.call_args_list))
                self.assertEqual(reset_tracker.call_count, 2, 'Tracker must reset at video start and end.')
                self.assertEqual(summary['timings']['plate_event_calls'],1)
                with runtime.get_db_connection() as connection:
                    row = dict(connection.execute('SELECT * FROM violations').fetchone())
                self.assertEqual(row['plate'],'UNKNOWN')
                self.assertEqual(row['track_id'],7)
                self.assertEqual(row['frame_index'],2)
                self.assertEqual(row['source_timestamp_seconds'],.2)
                self.assertIn('T',row['violation_time'])
                self.assertEqual(json.loads(row['raw_metadata'])['time_basis'],'relative_video_timestamp')
                for key in ('evidence_path','vehicle_crop_path','plate_crop_path'):
                    image = cv2.imdecode(np.frombuffer((output/row[key]).read_bytes(),dtype=np.uint8),cv2.IMREAD_COLOR)
                    self.assertIsNotNone(image)
                duplicate = runtime.record_violation({'session_id':'test-sequence','track_id':7,'plate':'UNKNOWN'})
                self.assertTrue(duplicate['duplicate'])
                with runtime.get_db_connection() as connection:
                    self.assertEqual(connection.execute('SELECT COUNT(*) FROM violations').fetchone()[0],1)
            cap.release.assert_called()
            writer.release.assert_called()

    def test_ocr_failure_keeps_valid_event_images_timestamp_and_dedup(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_sequence(directory)

    def test_failed_evidence_write_never_claims_saved_record(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_sequence(directory, fail_write=True)

    def test_unicode_image_path_and_empty_image(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'chứng_cứ' / 'xe.png'
            runtime.write_evidence_image(path,np.zeros((20,30,3),dtype=np.uint8))
            self.assertTrue(path.is_file())
            with self.assertRaises(RuntimeError):
                runtime.write_evidence_image(Path(directory)/'empty.png',np.empty((0,0,3),dtype=np.uint8))


if __name__ == '__main__':
    unittest.main()
