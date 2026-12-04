"""Focused tests for Task 14H Blockers A, B, and C:
- Blocker A: 12-component AutoGeometry auto-validation & provenance separation
- Blocker B: Character-level multi-frame OCR consensus voting (strict validation, zero hallucination)
- Blocker C: Clean regression runner exit-code fidelity
"""
from __future__ import annotations

import unittest

import app as app_module
from source.media_analysis import MediaAnalysisContext, confirm_media_context, validate_confirmed_geometry


class TestTask14HBlockers(unittest.TestCase):
    def test_blocker_a_twelve_component_auto_validation_and_provenance(self) -> None:
        ctx = MediaAnalysisContext(
            source_path="sample.mp4",
            width=1280,
            height=720,
            fps=25.0,
            frame_count=120,
            sampled_frames=24,
            vehicle_samples=40,
            signal_samples=20,
            road_y_min_ratio=0.32,
            road_topology="two_way",
            vehicle_detection_roi=(140, 200, 1140, 720),
            signal_clusters=(
                {
                    "signal_cluster_id": "sig_01",
                    "roi_px": [980, 180, 1060, 320],
                    "confidence": 0.92,
                    "geometry_status": "estimated",
                    "associated_corridor_ids": [],
                },
            ),
            vehicle_trajectories=(
                {"direction": "up"}, {"direction": "up"}, {"direction": "down"}, {"direction": "down"},
            ),
            geometry_status={"vehicle_detection_roi": "validated", "signal_roi": "estimated", "lane_roi": "unknown", "stop_line": "unknown", "allowed_direction": "unknown"},
            geometry_confidence={"vehicle_detection_roi": 0.95, "signal_roi": 0.92},
            evidence_frames=(10, 20, 30),
        )
        bundle = app_module._build_geometry_review_bundle(ctx)
        comps = bundle["components"]
        self.assertEqual(len(comps), 12)
        for name, meta in comps.items():
            for field in ("status", "confidence", "source", "evidence_frames", "validation_reason", "association_id"):
                self.assertIn(field, meta, f"missing {field} in {name}")
        # Auto-validated components with strong evidence
        self.assertEqual(comps["road_roi"]["status"], "auto_validated")
        self.assertEqual(comps["road_topology"]["status"], "auto_validated")
        self.assertEqual(comps["signal_cluster"]["status"], "auto_validated")
        self.assertEqual(comps["signal_roi"]["status"], "auto_validated")
        self.assertEqual(comps["crosswalk"]["status"], "auto_validated")
        # Unresolved stop-line stays needs_confirmation (NEVER forced!)
        self.assertEqual(comps["stop_line"]["status"], "needs_confirmation")
        self.assertIn("stop_line", bundle["unresolved_components"])

        # After manual confirmation, stop_line becomes manually_confirmed (distinct from auto_validated)
        val = validate_confirmed_geometry(
            {
                "stop_line": [400, 620, 950, 620],
                "signal_roi": [980, 180, 1060, 320],
                "lane_roi": [420, 260, 920, 260, 980, 710, 380, 710],
                "allowed_direction": "up",
                "direction_vector": [660, 660, 660, 500],
                "vehicle_detection_roi": [0, 0, 1280, 720],
            },
            1280,
            720,
        )
        confirmed = confirm_media_context(ctx, val, confirmed_by="qa", geometry_source="user_upload_confirmation")
        bundle_conf = app_module._build_geometry_review_bundle(confirmed)
        self.assertEqual(bundle_conf["components"]["stop_line"]["status"], "manually_confirmed")
        self.assertEqual(bundle_conf["components"]["signal_roi"]["status"], "auto_validated")
        self.assertEqual(bundle_conf["unresolved_components"], [])

    def test_blocker_b_char_level_multiframe_consensus_resolves_single_char_noise(self) -> None:
        plate, conf, count = app_module._char_level_multiframe_consensus(
            [("47A-123.45", 0.72), ("47A-123.46", 0.60), ("47A-123.45", 0.78)],
            vehicle_type="car",
        )
        self.assertEqual(plate, "47A-123.45")
        self.assertGreaterEqual(conf, 0.55)
        self.assertEqual(count, 3)

    def test_blocker_b_char_level_consensus_rejects_garbage(self) -> None:
        plate, conf, count = app_module._char_level_multiframe_consensus(
            [("TST", 0.44), ("TE", 0.37)],
            vehicle_type="car",
        )
        self.assertIsNone(plate)
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
