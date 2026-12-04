"""Component tests with explicitly simulated detector outputs, not video accuracy."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from ultralytics.engine.results import Results

from _test_support import app_module as runtime
from source.detection_types import normalize_result_boxes
from source.model_config import (
    build_functional_model_config,
    THREE_MODELS_MODE,
    TRAFFIC_LIGHT_V2_CLASSES,
    VEHICLE_CLASS_ALIASES,
    validate_class_mapping,
    validate_three_model_config,
    validate_cbam_compatibility,
)
from source.vehicle_zones import VehicleZoneFilter


def result(frame, names, boxes):
    value = Results(frame, path='simulated_component_input', names=names, boxes=np.array(boxes, dtype=np.float32).reshape(-1, 7 if boxes and len(boxes[0]) == 7 else 6))
    value.speed = {'preprocess': 0.0, 'inference': 0.0, 'postprocess': 0.0}
    return value


class ThreeModelRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((200, 300, 3), dtype=np.uint8)
        self.a, self.b, self.c = MagicMock(), MagicMock(), MagicMock()
        self.a.names = {0: 'bus', 1: 'car', 2: 'motorbike', 3: 'truck'}
        self.a.track.return_value = [result(self.frame, self.a.names, [[30, 20, 100, 70, 1, .9, 2]])]
        self.a.predict.return_value = [result(self.frame, self.a.names, [[30, 20, 100, 70, .9, 2]])]
        self.b.predict.return_value = [result(self.frame, {0: 'green', 1: 'red', 2: 'yellow'}, [])]
        self.c.predict.return_value = [result(self.frame, {0: 'license_plate'}, [])]

    def _loaded_models(self, stop_line_detector=None, *, stop_line_status="missing", stop_line_error=None):
        return runtime.LoadedModels(
            vehicle_detector=self.a,
            signal_detector=self.b,
            plate_detector=self.c,
            stop_line_detector=stop_line_detector,
            device='cpu',
            stop_line_status="loaded" if stop_line_detector is not None else stop_line_status,
            stop_line_error=stop_line_error,
        )

    def test_unknown_signal_does_not_drop_vehicles_or_call_monitoring_plate_detector(self):
        metadata, rows = {}, []
        with patch.object(runtime, 'load_models', return_value=self._loaded_models()):
            image, events = runtime.process_traffic_frame(self.frame, .35, .25, 640, 640, use_tracking=True, analysis_mode=False, ocr_results=rows, frame_metadata=metadata, source_id='job-one', frame_index=8, timestamp_seconds=.5, signal_roi=(0, 0, 100, 100))
        self.assertEqual(image.shape, self.frame.shape)
        self.assertEqual(events, [])
        self.assertEqual(metadata['signal_state'], 'unknown')
        self.assertEqual(rows[0]['vehicle_type'], 'motorcycle')
        self.assertEqual(rows[0]['track_id'], 1)
        self.assertEqual(metadata['detections'][0]['raw_class_name'], 'motorbike')
        self.assertEqual(metadata['detections'][0]['timestamp'], .5)
        self.assertEqual(metadata['detections'][0]['source_id'], 'job-one')
        self.assertEqual(metadata['detections'][0]['coordinate_space'], 'source_frame_pixels_xyxy')
        self.c.predict.assert_not_called()

    def test_signal_mapping_roi_conflict_and_missing_detection(self):
        names = {0: 'green', 1: 'red', 2: 'yellow'}
        red = result(self.frame, names, [[5, 5, 30, 30, .9, 1]])
        self.assertEqual(runtime.detect_signal_state(red, (0, 0, 50, 50)), 'red')
        self.assertEqual(runtime.detect_signal_state(red, None), 'unknown')
        conflict = result(self.frame, names, [[5, 5, 30, 30, .9, 0], [10, 10, 35, 35, .8, 1]])
        self.assertEqual(runtime.detect_signal_state(conflict, (0, 0, 50, 50)), 'unknown')
        empty = result(self.frame, names, [])
        self.assertEqual(runtime.detect_signal_state(empty, (0, 0, 50, 50)), 'unknown')

    def test_v2_is_the_only_three_model_traffic_light_checkpoint(self):
        with patch.dict('os.environ', {'TRAFFIC_AI_TRAFFIC_LIGHT_MODEL': ''}):
            config = build_functional_model_config(runtime.BASE_DIR, mode=THREE_MODELS_MODE)
        self.assertEqual(config.traffic_light_detector.classes, TRAFFIC_LIGHT_V2_CLASSES)
        self.assertEqual(config.traffic_light_detector.checkpoint, runtime.BASE_DIR / 'models/yoloB/best.pt')

    def test_wrong_v2_class_mapping_fails_visibly(self):
        with self.assertRaisesRegex(ValueError, 'Class mapping'):
            validate_class_mapping(type('WrongModel', (), {'names': {0: 'green', 1: 'yellow', 2: 'red'}})(), TRAFFIC_LIGHT_V2_CLASSES)

    def test_runtime_info_reports_selected_light_profile(self):
        v2_config = build_functional_model_config(runtime.BASE_DIR, mode=THREE_MODELS_MODE)
        config = replace(runtime.MODEL_CONFIG, traffic_light_detector=replace(v2_config.traffic_light_detector, classes=TRAFFIC_LIGHT_V2_CLASSES))
        with patch.object(runtime, 'MODEL_CONFIG', config):
            self.assertEqual(runtime.model_runtime_info()['traffic_light_profile'], 'v2')

    def test_v2_adapter_preserves_id_raw_name_confidence_and_maps_all_states(self):
        v2_config = build_functional_model_config(runtime.BASE_DIR, mode=THREE_MODELS_MODE)
        v2_spec = replace(v2_config.traffic_light_detector, classes=TRAFFIC_LIGHT_V2_CLASSES)
        config = replace(runtime.MODEL_CONFIG, traffic_light_detector=v2_spec)
        names = {0: 'green', 1: 'red', 2: 'yellow'}
        with patch.object(runtime, 'MODEL_CONFIG', config):
            expected = [('green', 'green_light'), ('red', 'red_light'), ('yellow', 'yellow_light')]
            for class_id, (raw_name, internal_name) in enumerate(expected):
                output = result(self.frame, names, [[5, 5, 30, 30, .81, class_id]])
                detections = runtime.normalize_signal_detections(output)
                self.assertEqual(detections[0].class_id, class_id)
                self.assertEqual(detections[0].raw_class_name, raw_name)
                self.assertEqual(detections[0].class_name, internal_name)
                self.assertAlmostEqual(detections[0].confidence, .81, places=5)
                self.assertEqual(runtime.detect_signal_state(output, (0, 0, 50, 50), detections=detections), raw_name)

    def test_signal_state_roi_confidence_no_detection_and_conflict_are_safe(self):
        v2_config = build_functional_model_config(runtime.BASE_DIR, mode=THREE_MODELS_MODE)
        config = replace(runtime.MODEL_CONFIG, traffic_light_detector=replace(v2_config.traffic_light_detector, classes=TRAFFIC_LIGHT_V2_CLASSES))
        with patch.object(runtime, 'MODEL_CONFIG', config):
            names = {0: 'green', 1: 'red', 2: 'yellow'}
            empty = result(self.frame, names, [])
            self.assertEqual(runtime.detect_signal_state(empty, (0, 0, 100, 100)), 'unknown')
            outside = result(self.frame, names, [[110, 110, 150, 150, .9, 1]])
            self.assertEqual(runtime.detect_signal_state(outside, (0, 0, 100, 100)), 'unknown')
            weak = result(self.frame, names, [[5, 5, 30, 30, .24, 1]])
            self.assertEqual(runtime.detect_signal_state(weak, (0, 0, 100, 100)), 'unknown')
            conflict = result(self.frame, names, [[5, 5, 30, 30, .8, 0], [10, 10, 35, 35, .75, 1]])
            self.assertEqual(runtime.detect_signal_state(conflict, (0, 0, 100, 100)), 'unknown')

    def test_v2_profile_passes_normalized_state_and_traceable_box_to_engine(self):
        v2_config = build_functional_model_config(runtime.BASE_DIR, mode=THREE_MODELS_MODE)
        config = replace(runtime.MODEL_CONFIG, traffic_light_detector=replace(v2_config.traffic_light_detector, classes=TRAFFIC_LIGHT_V2_CLASSES))
        self.b.predict.return_value = [result(self.frame, {0: 'green', 1: 'red', 2: 'yellow'}, [[5, 5, 30, 30, .9, 1]])]
        engine = MagicMock()
        metadata = {}
        with patch.object(runtime, 'MODEL_CONFIG', config), patch.object(runtime, 'load_models', return_value=self._loaded_models()):
            runtime.process_traffic_frame(
                self.frame, .35, .25, 640, 640, use_tracking=True,
                violation_engine=engine, signal_roi=(0, 0, 100, 100),
                frame_metadata=metadata, frame_index=4, source_id='v2-test', timestamp_seconds=.4,
            )
        engine.evaluate.assert_called_once()
        self.assertEqual(engine.evaluate.call_args.kwargs['signal_state'], 'red')
        self.assertEqual(metadata['raw_signal_state'], 'red')
        signal = next(item for item in metadata['detections'] if item['model_type'] == 'traffic_light_detector')
        self.assertEqual(signal['class_id'], 1)
        self.assertEqual(signal['class_name'], 'red_light')
        self.assertEqual(signal['raw_class_name'], 'red')
        self.assertAlmostEqual(signal['confidence'], .9, places=5)
        self.assertEqual(signal['bbox'], [5.0, 5.0, 30.0, 30.0])

    def test_unconfigured_lane_blocks_violation_engine(self):
        engine = MagicMock()
        with patch.object(runtime, 'load_models', return_value=self._loaded_models()):
            runtime.process_traffic_frame(
                self.frame, .35, .25, 640, 640, use_tracking=True,
                violation_engine=engine, vehicle_zone_filter=VehicleZoneFilter(None, None),
            )
        engine.evaluate.assert_not_called()

    def test_pending_direction_is_unknown_then_allowed_direction_reaches_engine(self):
        self.a.track.side_effect = [
            [result(self.frame, self.a.names, [[30, 20, 100, 70, 1, .9, 2]])],
            [result(self.frame, self.a.names, [[30, 40, 100, 90, 1, .9, 2]])],
        ]
        self.b.predict.return_value = [result(self.frame, {0: 'green', 1: 'red', 2: 'yellow'}, [[5, 5, 30, 30, .9, 1]])]
        engine = MagicMock()
        engine.evaluate.return_value = False
        gate = VehicleZoneFilter((0, 0, 200, 180), 'down')
        with patch.object(runtime, 'load_models', return_value=self._loaded_models()):
            runtime.process_traffic_frame(self.frame, .35, .25, 640, 640, use_tracking=True, violation_engine=engine, vehicle_zone_filter=gate, signal_roi=(0, 0, 100, 100), frame_index=0)
            runtime.process_traffic_frame(self.frame, .35, .25, 640, 640, use_tracking=True, violation_engine=engine, vehicle_zone_filter=gate, signal_roi=(0, 0, 100, 100), frame_index=1)
        # Task 02 (P0-2): real traffic-light state ('red') is NEVER corrupted to 'unknown' during direction_pending;
        # direction readiness is gated separately via direction_allowed/direction_status.
        self.assertEqual([call.kwargs['signal_state'] for call in engine.evaluate.call_args_list], ['red', 'red'])
        self.assertEqual([call.kwargs['direction_allowed'] for call in engine.evaluate.call_args_list], [False, True])
        self.assertEqual([call.kwargs['direction_status'] for call in engine.evaluate.call_args_list], ['direction_pending', 'allowed_direction'])

    def test_static_image_never_evaluates_temporal_engine(self):
        engine = MagicMock()
        with patch.object(runtime, 'load_models', return_value=self._loaded_models()):
            _, events = runtime.process_traffic_frame(self.frame, .35, .25, 640, 640, use_tracking=False, violation_engine=engine)
        self.assertEqual(events, [])
        engine.evaluate.assert_not_called()

    def test_missing_configured_model_raises_role_specific_error(self):
        missing = replace(runtime.MODEL_CONFIG.traffic_light_detector, checkpoint=Path('definitely_missing_light_checkpoint.pt'))
        config = replace(runtime.MODEL_CONFIG, traffic_light_detector=missing)
        with patch.object(runtime, 'MODEL_CONFIG', config), patch.object(runtime, 'YOLO') as factory:
            factory.return_value = self.a
            with patch.object(runtime, 'validate_class_mapping'), patch.object(runtime, 'validate_cbam_compatibility'):
                with self.assertRaisesRegex(FileNotFoundError, 'traffic_light_detector'):
                    runtime.load_models.__wrapped__()

    def test_legacy_mode_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'three_models'):
            build_functional_model_config(runtime.BASE_DIR, mode='legacy')

    def test_missing_checkpoint_is_rejected_for_each_role(self):
        for role in ('vehicle_detector', 'traffic_light_detector', 'plate_detector'):
            with self.subTest(role=role):
                spec = getattr(runtime.MODEL_CONFIG, role)
                config = replace(runtime.MODEL_CONFIG, **{role: replace(spec, checkpoint=Path(f'missing_{role}.pt'))})
                with self.assertRaisesRegex(FileNotFoundError, role):
                    validate_three_model_config(config)

    def test_checkpoint_overrides_must_use_approved_role_paths(self):
        overrides = {
            'TRAFFIC_AI_VEHICLE_MODEL': 'models/yoloB/best.pt',
            'TRAFFIC_AI_TRAFFIC_LIGHT_MODEL': 'models/yoloC/best.pt',
            'TRAFFIC_AI_PLATE_MODEL': 'models/yoloA/best.pt',
        }
        for variable, wrong_path in overrides.items():
            with self.subTest(variable=variable), patch.dict('os.environ', {variable: wrong_path}, clear=False):
                with self.assertRaisesRegex(ValueError, variable):
                    build_functional_model_config(runtime.BASE_DIR, mode=THREE_MODELS_MODE)

    def test_detector_roles_cannot_be_swapped(self):
        swapped = replace(
            runtime.MODEL_CONFIG,
            vehicle_detector=replace(
                runtime.MODEL_CONFIG.vehicle_detector,
                checkpoint=runtime.MODEL_CONFIG.traffic_light_detector.checkpoint,
            ),
        )
        with self.assertRaisesRegex(ValueError, 'unique|wrong role'):
            validate_three_model_config(swapped)

    def test_incompatible_cbam_architecture_fails(self):
        wrong_layers = [object() for _ in range(18)]
        wrong_model = type(
            'WrongModel',
            (),
            {'model': type('InnerModel', (), {'model': wrong_layers})()},
        )()
        with self.assertRaisesRegex(ValueError, 'CBAM'):
            validate_cbam_compatibility(wrong_model)

    def test_recent_track_ocr_is_reused_and_cache_is_per_job(self):
        self.c.predict.return_value = [result(self.frame, {0: 'license_plate'}, [[45, 50, 80, 65, .9, 0]])]
        cache = {}
        with patch.object(runtime, 'load_models', return_value=self._loaded_models()), patch.object(runtime, 'ocr_plate_details', return_value={'raw_ocr':'?', 'normalized_ocr':'UNKNOWN', 'validation_status':'unverified'}) as ocr:
            for timestamp in (0.0, .5):
                runtime.process_traffic_frame(self.frame, .35, .25, 640, 640, use_tracking=True, ocr_results=[], ocr_cache=cache, timestamp_seconds=timestamp)
            self.assertEqual(ocr.call_count, 1)
            runtime.process_traffic_frame(self.frame, .35, .25, 640, 640, use_tracking=True, ocr_results=[], ocr_cache={}, timestamp_seconds=0.0)
            self.assertEqual(ocr.call_count, 2)

    def test_repeated_low_confidence_tesseract_text_remains_unknown(self):
        with patch.object(runtime, 'configure_tesseract_if_available', return_value='test-tesseract'), patch('pytesseract.image_to_data', return_value={'text':['51A17556'],'conf':['10']}):
            details = runtime.ocr_plate_details(np.zeros((20,80,3),dtype=np.uint8))
        self.assertGreater(details['agreement_count'],1)
        self.assertEqual(details['normalized_ocr'],'UNKNOWN')
        self.assertEqual(details['validation_status'],'unverified')

    def test_loaded_models_contract_loads_core_and_optional_d_when_present(self):
        model_d = MagicMock()
        model_d.names = {0: 'stop_line'}
        model_d.task = 'segment'
        by_path = {
            str(runtime.MODEL_CONFIG.vehicle_detector.checkpoint): self.a,
            str(runtime.MODEL_CONFIG.traffic_light_detector.checkpoint): self.b,
            str(runtime.MODEL_CONFIG.plate_detector.checkpoint): self.c,
            str(runtime.MODEL_CONFIG.stop_line_detector.checkpoint): model_d,
        }
        with patch.object(runtime, 'YOLO', side_effect=lambda p: by_path[p]), \
             patch.object(runtime, 'validate_class_mapping'), \
             patch.object(runtime, 'validate_cbam_compatibility'), \
             patch.object(runtime, 'validate_segmentation_compatibility'):
            loaded = runtime.load_models.__wrapped__()
        self.assertIsInstance(loaded, runtime.LoadedModels)
        self.assertIs(loaded.vehicle_detector, self.a)
        self.assertIs(loaded.signal_detector, self.b)
        self.assertIs(loaded.plate_detector, self.c)
        self.assertIs(loaded.stop_line_detector, model_d)
        self.assertTrue(loaded.core_ready)
        self.assertTrue(loaded.optional_stop_line_ready)
        self.assertEqual(loaded.stop_line_status, "loaded")
        self.assertIsNone(loaded.stop_line_error)
        with self.assertRaises(TypeError):
            _a, _b, _c, _dev = loaded  # type: ignore[misc]

    def test_core_models_load_when_optional_yolo_d_is_missing(self):
        missing_d = replace(runtime.MODEL_CONFIG.stop_line_detector, checkpoint=None)
        config = replace(runtime.MODEL_CONFIG, stop_line_detector=missing_d)
        validate_three_model_config(config)
        self.assertTrue(config.three_models_ready)
        self.assertFalse(config.stop_line_model_ready)
        self.assertFalse(config.four_models_ready)
        self.assertIsNone(config.stop_line_detector.fallback_checkpoint)

        by_path = {
            str(config.vehicle_detector.checkpoint): self.a,
            str(config.traffic_light_detector.checkpoint): self.b,
            str(config.plate_detector.checkpoint): self.c,
        }
        with patch.object(runtime, 'MODEL_CONFIG', config), \
             patch.object(runtime, 'YOLO', side_effect=lambda p: by_path[p]) as factory, \
             patch.object(runtime, 'validate_class_mapping'), \
             patch.object(runtime, 'validate_cbam_compatibility'):
            loaded = runtime.load_models.__wrapped__()
        self.assertEqual(factory.call_count, 3)
        self.assertTrue(loaded.core_ready)
        self.assertIsNone(loaded.stop_line_detector)
        self.assertFalse(loaded.optional_stop_line_ready)
        self.assertEqual(loaded.stop_line_status, "missing")
        self.assertTrue(loaded.stop_line_error)

    def test_core_models_load_when_optional_yolo_d_fails_without_fallback(self):
        config = runtime.MODEL_CONFIG
        d_path = str(config.stop_line_detector.checkpoint)
        by_path = {
            str(config.vehicle_detector.checkpoint): self.a,
            str(config.traffic_light_detector.checkpoint): self.b,
            str(config.plate_detector.checkpoint): self.c,
        }

        def fake_yolo(path):
            if path == d_path:
                raise RuntimeError("corrupt optional YOLO-D checkpoint")
            return by_path[path]

        with patch.object(runtime, 'YOLO', side_effect=fake_yolo) as factory, \
             patch.object(runtime, 'validate_class_mapping'), \
             patch.object(runtime, 'validate_cbam_compatibility'):
            loaded = runtime.load_models.__wrapped__()
        self.assertEqual(factory.call_count, 4)
        self.assertTrue(loaded.core_ready)
        self.assertIsNone(loaded.stop_line_detector)
        self.assertFalse(loaded.optional_stop_line_ready)
        self.assertEqual(loaded.stop_line_status, "load_failed")
        self.assertIn("corrupt optional YOLO-D", loaded.stop_line_error or "")

    def test_no_fallback_to_yolo_d_last_or_unapproved_override(self):
        self.assertIsNone(runtime.MODEL_CONFIG.stop_line_detector.fallback_checkpoint)
        with patch.dict('os.environ', {'TRAFFIC_AI_STOP_LINE_MODEL': 'models/yoloD/last.pt'}, clear=False):
            with self.assertRaisesRegex(ValueError, 'TRAFFIC_AI_STOP_LINE_MODEL'):
                build_functional_model_config(runtime.BASE_DIR, mode=THREE_MODELS_MODE)
        bad_fallback = replace(
            runtime.MODEL_CONFIG,
            stop_line_detector=replace(
                runtime.MODEL_CONFIG.stop_line_detector,
                fallback_checkpoint=runtime.MODEL_PATHS.yolo_d_last,
            ),
        )
        with self.assertRaisesRegex(ValueError, 'fallback'):
            validate_three_model_config(bad_fallback)

    def test_callers_handle_optional_stop_line_detector_none(self):
        import io
        import cv2
        ok, encoded = cv2.imencode('.png', self.frame)
        self.assertTrue(ok)
        loaded_no_d = self._loaded_models(stop_line_detector=None)
        with patch.object(runtime, 'load_models', return_value=loaded_no_d):
            # process_traffic_frame
            annotated, events = runtime.process_traffic_frame(self.frame, .35, .25, 640, 640)
            self.assertEqual(annotated.shape, self.frame.shape)
            self.assertEqual(events, [])
            # plate_ocr_test route (authenticated admin)
            client = runtime.app.test_client()
            with client.session_transaction() as sess:
                sess["admin_username"] = "contract_admin"
                sess["role"] = "admin"
            with patch.object(runtime, 'admin_is_authenticated', return_value=True):
                resp = client.post(
                    "/api/plate-ocr-test",
                    data={"plate_test_image": (io.BytesIO(encoded.tobytes()), "plate.png")},
                    content_type="multipart/form-data",
                )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json()["status"], "no_plate_detected")

    def test_pretrack_pipeline_filters_before_bytetrack_and_hides_roi_and_outside_boxes_on_standard_overlay(self):
        from source.vehicle_zones import DetectionFilter, PreTrackByteTracker

        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        lane_poly = (80, 120, 280, 120, 300, 350, 60, 350)
        # Frame 0 & 1: one vehicle inside lane moving UP, one outside lane on the right, one moving opposite DOWN.
        self.a.predict.side_effect = [
            [result(frame, self.a.names, [
                [120, 220, 200, 310, 0.92, 1],  # inside lane -> kept
                [480, 220, 560, 310, 0.95, 1],  # outside lane -> filtered BEFORE ByteTrack
                [190, 140, 250, 210, 0.90, 2],  # inside lane moving DOWN (opposite)
            ])],
            [result(frame, self.a.names, [
                [120, 195, 200, 285, 0.92, 1],  # moved UP (allowed)
                [480, 220, 560, 310, 0.95, 1],  # outside lane
                [190, 175, 250, 245, 0.90, 2],  # moved DOWN (opposite -> rejected by Tracking Filter)
            ])],
        ]
        det_filter = DetectionFilter(lane_roi=lane_poly, enable_perspective_filter=True)
        tracker = PreTrackByteTracker(frame_rate=25.0)
        zone_filter = VehicleZoneFilter(lane_poly, "up")
        metadata_1: dict = {}

        with patch.object(runtime, 'load_models', return_value=self._loaded_models()):
            runtime.process_traffic_frame(
                frame, 0.35, 0.25, 640, 640,
                frame_index=0, use_tracking=True,
                detection_filter=det_filter, vehicle_tracker=tracker,
                vehicle_zone_filter=zone_filter,
            )
            annotated, events = runtime.process_traffic_frame(
                frame, 0.35, 0.25, 640, 640,
                frame_index=1, use_tracking=True,
                detection_filter=det_filter, vehicle_tracker=tracker,
                vehicle_zone_filter=zone_filter,
                frame_metadata=metadata_1,
            )

        self.assertEqual(events, [])
        # YOLO-A predict() was used (never full-frame track()).
        self.assertEqual(self.a.predict.call_count, 2)
        self.a.track.assert_not_called()
        # Outside detection rejected pre-track; opposite-direction rejected by Tracking Filter.
        self.assertEqual(metadata_1["raw_vehicle_detections_before_roi"], 3)
        self.assertEqual(metadata_1["filtered_vehicle_detections_before_track"], 2)
        self.assertEqual(metadata_1["detection_filter_counts"].get("outside_corridor_roi"), 1)
        self.assertEqual(len(metadata_1["tracking_filter_rejected"]), 1)
        self.assertEqual(metadata_1["tracking_filter_rejected"][0]["reason"], "opposite_direction")
        self.assertEqual(metadata_1["vehicle_detections"], 1)
        # Standard overlay must NOT draw the outside vehicle box (x=480..560) and must NOT draw purple ROI polygon.
        self.assertEqual(int(np.count_nonzero(annotated[220:310, 480:560])), 0)
        purple_mask = (annotated[:, :, 0] == 255) & (annotated[:, :, 1] == 0) & (annotated[:, :, 2] == 180)
        self.assertEqual(int(np.count_nonzero(purple_mask)), 0)

    def test_violation_eligibility_obeys_phase2_gate_with_pretrack_pipeline(self):
        from source.vehicle_zones import DetectionFilter, PreTrackByteTracker
        from source.violation_engine import StopLineConfig, ViolationEngine

        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        lane_poly = (80, 80, 280, 80, 280, 350, 80, 350)
        self.a.predict.side_effect = [
            [result(frame, self.a.names, [[120, 250, 200, 320, 0.92, 1]])],
            [result(frame, self.a.names, [[120, 150, 200, 220, 0.92, 1]])],
        ]
        self.b.predict.return_value = [result(frame, {0: 'green', 1: 'red', 2: 'yellow'}, [[10, 10, 50, 50, 0.95, 1]])]
        # Disabled stop_line (context.is_violation_ready=False) must NEVER emit violation or red alert.
        engine = ViolationEngine(StopLineConfig(stop_line_ratio=0.75, stop_line_x1=80, stop_line_x2=280, direction="up", enabled=False))
        tracker = PreTrackByteTracker(frame_rate=25.0)
        det_filter = DetectionFilter(lane_roi=lane_poly)
        zone_filter = VehicleZoneFilter(lane_poly, "up")
        with patch.object(runtime, 'load_models', return_value=self._loaded_models()):
            _, e0 = runtime.process_traffic_frame(
                frame, 0.35, 0.25, 640, 640, frame_index=0, use_tracking=True,
                stop_line_config=engine.stop_line, violation_engine=engine,
                signal_roi=(0, 0, 80, 80), detection_filter=det_filter,
                vehicle_tracker=tracker, vehicle_zone_filter=zone_filter,
            )
            _, e1 = runtime.process_traffic_frame(
                frame, 0.35, 0.25, 640, 640, frame_index=1, use_tracking=True,
                stop_line_config=engine.stop_line, violation_engine=engine,
                signal_roi=(0, 0, 80, 80), detection_filter=det_filter,
                vehicle_tracker=tracker, vehicle_zone_filter=zone_filter,
            )
        self.assertEqual(e0, [])
        self.assertEqual(e1, [])

    def test_direction_pending_preserves_real_signal_and_catches_crossing_on_transition(self):
        from source.violation_engine import StopLineConfig, ViolationEngine

        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        lane = (0, 0, 250, 190)
        stop_line = StopLineConfig(stop_line_ratio=0.5, stop_line_x1=0, stop_line_x2=250, direction="down", enabled=True)

        def run_scenario(boxes_per_frame, signal_ids_per_frame):
            self.a.track.side_effect = [
                [result(frame, self.a.names, [b])] for b in boxes_per_frame
            ]
            # class_id: 0=green, 1=red, None=empty(unknown)
            self.b.predict.side_effect = [
                [result(frame, {0: 'green', 1: 'red', 2: 'yellow'}, [] if sid is None else [[5, 5, 30, 30, 0.92, sid]])]
                for sid in signal_ids_per_frame
            ]
            engine = ViolationEngine(stop_line)
            gate = VehicleZoneFilter(lane, "down")
            events_all = []
            with patch.object(runtime, 'load_models', return_value=self._loaded_models()):
                for idx in range(len(boxes_per_frame)):
                    _, evs = runtime.process_traffic_frame(
                        frame, 0.35, 0.25, 640, 640,
                        frame_index=idx, timestamp_seconds=idx * 0.1,
                        use_tracking=True, analysis_mode=False, run_ocr=False,
                        stop_line_config=stop_line, violation_engine=engine,
                        vehicle_zone_filter=gate, signal_roi=(0, 0, 80, 80),
                    )
                    events_all.extend(evs)
            return events_all, engine

        # Case 1, 2, 3: direction_pending records real signal (red / green / unknown) without emitting violation.
        for label, sid, expected_sig in (("red", 1, "red"), ("green", 0, "green"), ("unknown", None, "unknown")):
            with self.subTest(pending_signal=label):
                evs, eng = run_scenario([[40, 40, 100, 80, 1, 0.9, 1]], [sid])
                self.assertEqual(evs, [])
                self.assertEqual(eng.history[1]["last_signal_state"], expected_sig)
                self.assertFalse(eng.history[1]["direction_allowed"])
                self.assertEqual(eng.history[1]["direction_status"], "direction_pending")

        # Case 4: direction_pending -> allowed_direction BEFORE crossing, then red crossing -> 1 violation.
        evs4, _ = run_scenario(
            [
                [40, 20, 100, 60, 1, 0.9, 1],   # f0: pending, y2=60
                [40, 45, 100, 85, 1, 0.9, 1],   # f1: allowed_direction, still before y=100
                [40, 75, 100, 115, 1, 0.9, 1],  # f2: crosses y=100 on red
            ],
            [1, 1, 1],
        )
        self.assertEqual(len(evs4), 1)
        self.assertEqual(evs4[0]["crossing_signal_state"], "red")

        # Case 5 & 7 (KEY P0-2 FIX): direction_pending -> allowed_direction RIGHT AT crossing frame on RED!
        evs5, _ = run_scenario(
            [
                [40, 45, 100, 85, 1, 0.9, 1],   # f0: direction_pending, real signal=red, armed before y=100
                [40, 75, 100, 115, 1, 0.9, 1],  # f1: becomes allowed_direction AT crossing, real signal=red -> MUST catch!
            ],
            [1, 1],
        )
        self.assertEqual(len(evs5), 1)
        self.assertEqual(evs5[0]["crossing_signal_state"], "red")

        # Case 6: crossing on GREEN (including transition from direction_pending) -> 0 violations.
        evs6, _ = run_scenario(
            [
                [40, 45, 100, 85, 1, 0.9, 1],
                [40, 75, 100, 115, 1, 0.9, 1],
            ],
            [0, 0],
        )
        self.assertEqual(evs6, [])

        # Case 8: GREEN at crossing -> RED after crossing -> NO retroactive violation!
        evs8, _ = run_scenario(
            [
                [40, 45, 100, 85, 1, 0.9, 1],
                [40, 75, 100, 115, 1, 0.9, 1],
                [40, 90, 100, 130, 1, 0.9, 1],
            ],
            [0, 0, 1],
        )
        self.assertEqual(evs8, [])

        # Case 9: Missing signal on one side of crossing (unknown -> red OR red -> unknown) -> 0 violations.
        evs9a, _ = run_scenario(
            [
                [40, 45, 100, 85, 1, 0.9, 1],
                [40, 75, 100, 115, 1, 0.9, 1],
            ],
            [None, 1],
        )
        self.assertEqual(evs9a, [])
        evs9b, _ = run_scenario(
            [
                [40, 45, 100, 85, 1, 0.9, 1],
                [40, 75, 100, 115, 1, 0.9, 1],
            ],
            [1, None],
        )
        self.assertEqual(evs9b, [])

        # Case 10: opposite_direction moving UP against "down" lane on RED -> 0 violations & track forgotten.
        evs10, eng10 = run_scenario(
            [
                [40, 85, 100, 125, 1, 0.9, 1],
                [40, 50, 100, 90, 1, 0.9, 1],
            ],
            [1, 1],
        )
        self.assertEqual(evs10, [])
        self.assertNotIn(1, eng10.history)

        # Case 11: cross_traffic moving RIGHT across "down" lane on RED -> 0 violations & track forgotten.
        evs11, eng11 = run_scenario(
            [
                [40, 45, 100, 85, 1, 0.9, 1],
                [90, 45, 150, 85, 1, 0.9, 1],
            ],
            [1, 1],
        )
        self.assertEqual(evs11, [])
        self.assertNotIn(1, eng11.history)


if __name__ == '__main__':
    unittest.main()
