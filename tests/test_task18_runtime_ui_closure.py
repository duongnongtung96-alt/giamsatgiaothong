from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np

import app as traffic_app


class TestTask18RuntimeUIClosure(unittest.TestCase):
    def test_api_invalid_string_violation_id_returns_json_404_not_html(self) -> None:
        client = traffic_app.app.test_client()
        resp = client.get("/api/admin/violations/PUBLIC-UPLOAD_journey_3_frame_70")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("application/json", resp.content_type)
        data = resp.get_json()
        self.assertIsInstance(data, dict)
        self.assertIn("error", data)
        self.assertNotIn(b"<!doctype", resp.data.lower())

    def test_draw_confirmed_violation_annotation_applies_visual_padding_within_bounds(self) -> None:
        canvas = np.zeros((360, 640, 3), dtype=np.uint8)
        traffic_app.draw_confirmed_violation_annotation(
            canvas,
            bbox=(200.0, 150.0, 300.0, 250.0),
            class_name="car",
            track_id=5,
            plate_crop=None,
            plate_text="UNKNOWN",
        )
        # Raw box is (200..300, 150..250); 9% padding expands to (191..309, 141..259).
        # Verify red rectangle pixels exist at the padded border x=191 and x=309 (outside raw 200..300).
        self.assertGreater(int(canvas[200, 191, 2]), 200)
        self.assertGreater(int(canvas[200, 309, 2]), 200)
        # Verify exact road-contact marker stays at raw bottom-center (250, 250).
        self.assertGreater(int(canvas[250, 250, 2]), 200)

    def test_ui_cleanup_and_admin_diagnostic_toggle_contract(self) -> None:
        html = Path(traffic_app.BASE_DIR, "templates", "index.html").read_text(encoding="utf-8")
        # Admin toggle present
        self.assertIn('id="showAiOverlay"', html)
        self.assertIn("Hiển thị kết quả phân tích AI", html)
        # Cluttered debug banner & Journey "?" removed
        self.assertNotIn("Pipeline: '+(stats.models", html)
        self.assertNotIn("? Journey", html)
        # Clean insufficient-geometry notice present
        self.assertIn("Chưa đủ dữ liệu để xác minh hành vi vượt đèn đỏ trên video này.", html)
        # Public HTML must NOT expose Admin diagnostic toggle
        pub_html = traffic_app.app.test_client().get("/").get_data(as_text=True)
        self.assertNotIn('id="showAiOverlay"', pub_html)

    def test_recognition_result_table_has_exact_5_columns_and_no_detail_button(self) -> None:
        html = Path(traffic_app.BASE_DIR, "templates", "index.html").read_text(encoding="utf-8")
        expected_header = (
            "<thead><tr><th>STT</th><th>Thời gian</th><th>Phương tiện</th>"
            "<th>Biển số</th><th>Chứng cứ</th></tr></thead>"
        )
        self.assertIn(expected_header, html)
        self.assertNotIn("<th>Chi tiết</th>", html)
        self.assertNotIn("data-event-detail", html)
        # Admin violation records tab still keeps its detail modal & handler
        self.assertIn('id="violationDetailBody"', html)
        self.assertIn("openViolationDetailModal", html)


if __name__ == "__main__":
    unittest.main()
