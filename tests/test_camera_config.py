import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from _test_support import app_module as runtime
from source.violation_engine import crossed_stop_line


class CameraConfigTests(unittest.TestCase):
    def test_cam01_versions_survive_repeated_reads_and_initialization(self):
        payload = {'stop_line_x1': 10, 'stop_line_x2': 600, 'stop_line_y1': 150, 'stop_line_y2': 220, 'reference_width': 640, 'reference_height': 480, 'direction': 'up', 'allowed_direction': 'up', 'direction_vector': [300, 100, 300, 400], 'signal_roi': [30, 40, 110, 140], 'lane_roi': [0, 100, 620, 100, 610, 470, 10, 470], 'location': 'test-only'}
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DB_PATH', Path(directory) / 'zone.db'):
            runtime.initialize_evidence_db()
            saved = runtime.save_camera_zone('CAM-01', payload)
            for _ in range(4):
                runtime.initialize_evidence_db()
                current = runtime.get_camera_zone('CAM-01')
                self.assertTrue(current['stop_line_configured'])
                for key, value in payload.items():
                    if key == 'allowed_direction':
                        continue
                    self.assertEqual(current[key], ('down' if key == 'direction' else value), key)
            with runtime.get_db_connection() as connection:
                count = connection.execute("SELECT COUNT(*) FROM camera_zones WHERE camera_id='CAM-01'").fetchone()[0]
            self.assertEqual(count, 2, 'One seed and one saved version; reads must not append defaults')
            self.assertEqual(saved['signal_roi'], payload['signal_roi'])
            self.assertEqual(saved['allowed_direction'], 'down', 'The drawn vector determines allowed_direction.')
            self.assertEqual(current['direction_vector'], payload['direction_vector'])
            self.assertEqual(current['lane_roi'], payload['lane_roi'])

    def test_each_camera_source_keeps_its_own_calibration(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DB_PATH', Path(directory) / 'zone.db'):
            runtime.save_camera_zone('CAM-A', {'reference_width': 640, 'reference_height': 480, 'lane_roi': [10, 20, 600, 20, 600, 450, 10, 450], 'allowed_direction': 'down'})
            runtime.save_camera_zone('CAM-B', {'reference_width': 1920, 'reference_height': 1080, 'lane_roi': [100, 200, 1800, 200, 1800, 900, 100, 900], 'allowed_direction': 'left'})
            self.assertEqual(runtime.get_camera_zone('CAM-A')['reference_width'], 640)
            self.assertEqual(runtime.get_camera_zone('CAM-A')['allowed_direction'], 'down')
            self.assertEqual(runtime.get_camera_zone('CAM-B')['reference_width'], 1920)
            self.assertEqual(runtime.get_camera_zone('CAM-B')['allowed_direction'], 'left')

    def test_vehicle_detection_roi_round_trips_and_scales_per_camera(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DB_PATH', Path(directory) / 'zone.db'):
            zone = runtime.save_camera_zone('CAM-ROI', {
                'reference_width': 640, 'reference_height': 480,
                'vehicle_detection_roi': [40, 60, 600, 440],
            })
            self.assertEqual(zone['vehicle_detection_roi'], [40, 60, 600, 440])
            scaled = runtime.scale_camera_roi(zone['vehicle_detection_roi'], zone, 1280, 960)
            self.assertEqual(scaled, (80, 120, 1200, 880))

    def test_incomplete_zone_does_not_enable_stop_line(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DB_PATH', Path(directory) / 'zone.db'):
            saved = runtime.save_camera_zone('CAM-PARTIAL', {
                'stop_line_x1': 10, 'stop_line_x2': 600, 'stop_line_y1': 200, 'stop_line_y2': 210,
                'reference_width': 640, 'reference_height': 480,
            })
            self.assertFalse(saved['stop_line_configured'])
            self.assertIsNone(saved['lane_roi'])
            self.assertIsNone(saved['signal_roi'])

    def test_invalid_allowed_direction_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DB_PATH', Path(directory) / 'zone.db'):
            with self.assertRaisesRegex(ValueError, 'allowed_direction'):
                runtime.save_camera_zone('CAM-TEST', {
                    'stop_line_x1': 10, 'stop_line_x2': 600,
                    'stop_line_y1': 150, 'stop_line_y2': 220,
                    'reference_width': 640, 'reference_height': 480,
                    'allowed_direction': 'anywhere',
                })

    def test_line_and_signal_roi_scale_with_reference_resolution(self):
        line, roi = runtime.scale_camera_zone({'reference_width':640,'reference_height':480,'stop_line_x1':0,'stop_line_x2':600,'stop_line_y1':150,'stop_line_y2':220,'stop_line_configured':True,'signal_roi':[30,40,110,140]}, 1280, 960)
        self.assertEqual((line.stop_line_x1,line.stop_line_x2,line.stop_line_y1,line.stop_line_y2), (0,1200,300,440))
        self.assertEqual(roi, (60,80,220,280))
        self.assertTrue(line.enabled)

    def test_lane_roi_scales_from_reference_size(self):
        self.assertEqual(runtime.scale_camera_roi([10, 20, 100, 120], {'reference_width': 640, 'reference_height': 480}, 1280, 960), (20, 40, 200, 240))
        self.assertEqual(runtime.scale_camera_roi([10, 20, 100, 20, 100, 120, 10, 120], {'reference_width': 640, 'reference_height': 480}, 1280, 960), (20, 40, 200, 40, 200, 240, 20, 240))

    def test_two_point_stop_line_keeps_crossing_direction(self):
        self.assertTrue(crossed_stop_line((300, 400), (300, 460), stop_y=430, x1=40, x2=720, y1=430, y2=430, direction='down', hysteresis_px=8))
        self.assertFalse(crossed_stop_line((300, 460), (300, 400), stop_y=430, x1=40, x2=720, y1=430, y2=430, direction='down', hysteresis_px=8))

    def test_vertical_stop_line_and_left_right_crossing_direction_are_saved(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DB_PATH', Path(directory) / 'zone.db'):
            zone = runtime.save_camera_zone('CAM-SIDE', {
                'stop_line_x1': 320, 'stop_line_x2': 320,
                'stop_line_y1': 40, 'stop_line_y2': 440,
                'reference_width': 640, 'reference_height': 480,
                'direction': 'right', 'allowed_direction': 'left',
                'direction_vector': [500, 240, 100, 240],
                'signal_roi': [20, 20, 100, 100],
                'lane_roi': [100, 100, 600, 100, 600, 400, 100, 400],
            })
            self.assertTrue(zone['stop_line_configured'])
            self.assertEqual(zone['direction'], 'left')
            self.assertEqual(zone['allowed_direction'], 'left')
            line, _ = runtime.scale_camera_zone(zone, 640, 480)
            self.assertEqual(line.direction, 'left')
            self.assertEqual((line.stop_line_x1, line.stop_line_x2), (320, 320))


if __name__ == '__main__':
    unittest.main()
