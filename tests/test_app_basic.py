import unittest
from pathlib import Path

from _test_support import THREE_MODEL_PATHS, app_module
from source.model_config import THREE_MODELS_MODE


class AppSmokeTests(unittest.TestCase):
    def test_root_page_loads(self):
        client = app_module.app.test_client()
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("GIÁM SÁT", response.get_data(as_text=True).upper())

    def test_three_model_runtime_paths_and_checkpoints_are_present(self):
        self.assertEqual(app_module.MODEL_CONFIG.mode, THREE_MODELS_MODE)
        self.assertTrue(app_module.MODEL_CONFIG.three_models_ready)
        self.assertEqual(app_module.MODEL_PATHS.yolo_a, app_module.BASE_DIR / "models/yoloA/best.pt")
        self.assertEqual(app_module.MODEL_PATHS.yolo_b, app_module.BASE_DIR / "models/yoloB/best.pt")
        self.assertEqual(app_module.MODEL_PATHS.yolo_c, app_module.BASE_DIR / "models/yoloC/best.pt")
        self.assertEqual(app_module.MODEL_A_PATH, THREE_MODEL_PATHS['YOLO-A'])
        self.assertEqual(app_module.MODEL_B_PATH, THREE_MODEL_PATHS['YOLO-B'])
        self.assertEqual(app_module.MODEL_C_PATH, THREE_MODEL_PATHS['YOLO-C'])
        self.assertEqual(app_module.MODEL_B_PATH, app_module.BASE_DIR / "models/yoloB/best.pt")
        self.assertEqual(app_module.MODEL_CONFIG.traffic_light_detector.classes, ("green", "red", "yellow"))
        self.assertEqual(app_module.model_runtime_info()["traffic_light_profile"], "v2")
        for role, checkpoint in THREE_MODEL_PATHS.items():
            with self.subTest(role=role):
                self.assertTrue(checkpoint.is_file(), checkpoint)

    def test_gpu_status_shape(self):
        gpu_status = app_module.get_gpu_status()
        self.assertIn("available", gpu_status)
        self.assertIn("device", gpu_status)
        self.assertIn("cuda_version", gpu_status)

    def test_tesseract_configuration(self):
        tesseract_path = app_module.configure_tesseract_if_available()
        self.assertTrue(tesseract_path)
        self.assertTrue(Path(tesseract_path).exists())

        import pytesseract  # type: ignore

        pytesseract.pytesseract.tesseract_cmd = tesseract_path
        version = pytesseract.get_tesseract_version()
        self.assertTrue(version)
        langs = pytesseract.get_languages()
        self.assertIn("eng", langs)


if __name__ == "__main__":
    unittest.main()
