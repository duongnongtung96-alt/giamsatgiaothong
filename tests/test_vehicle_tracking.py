import unittest

from source.detection_types import Detection
from source.track_ledger import VehicleTrackLedger
from source.vehicle_zones import (
    DetectionFilter,
    PreTrackByteTracker,
    RoiEvaluation,
    VehicleZoneFilter,
    bbox_roi_overlap_ratio,
    evaluate_bbox_in_roi,
    point_in_roi,
)
from source.violation_engine import StopLineConfig, ViolationEngine


def detection(track_id, bbox, frame_index, class_name="car"):
    return Detection(
        class_id=0,
        class_name=class_name,
        confidence=0.9,
        bbox=bbox,
        track_id=track_id,
        frame_index=frame_index,
        timestamp=frame_index / 30,
    )


class VehicleTrackingTests(unittest.TestCase):
    def test_repeated_boxes_for_one_track_count_as_one_vehicle(self):
        ledger = VehicleTrackLedger()
        for frame in range(100):
            stats = ledger.update([detection(7, (20, frame, 70, frame + 50), frame)], frame)
        self.assertEqual(stats["tracked_vehicle_detections"], 1)
        self.assertEqual(stats["unique_track_ids"], 1)
        self.assertEqual(stats["estimated_unique_vehicles"], 1)

    def test_nearby_short_gap_track_id_switch_is_merged(self):
        ledger = VehicleTrackLedger()
        ledger.update([detection(7, (20, 20, 70, 70), 0)], 0)
        stats = ledger.update([detection(8, (22, 22, 72, 72), 1)], 1)
        self.assertEqual(stats["unique_track_ids"], 2)
        self.assertEqual(stats["estimated_unique_vehicles"], 1)
        self.assertEqual(stats["id_switch_merges"], 1)

    def test_side_by_side_same_class_tracks_are_not_merged_by_proximity(self):
        ledger = VehicleTrackLedger()
        ledger.update([detection(7, (20, 20, 70, 70), 0)], 0)
        stats = ledger.update([detection(8, (72, 20, 122, 70), 1)], 1)
        self.assertEqual(stats["candidate_track_entities"], 2)
        self.assertEqual(stats["id_switch_merges"], 0)

    def test_reused_id_after_long_gap_starts_new_vehicle_generation(self):
        ledger = VehicleTrackLedger(max_gap_frames=5, switch_match_gap=2)
        ledger.update([detection(7, (10, 10, 50, 50), 0)], 0)
        stats = ledger.update([detection(7, (300, 300, 350, 350), 20)], 20)
        self.assertEqual(stats["candidate_track_entities"], 2)
        self.assertEqual(stats["estimated_unique_vehicles"], 0)
        self.assertEqual(stats["unconfirmed_short_track_entities"], 2)
        self.assertEqual(stats["long_gap_reappearances"], 1)

    def test_single_frame_track_is_not_counted_as_a_vehicle(self):
        ledger = VehicleTrackLedger()
        stats = ledger.update([detection(9, (10, 10, 40, 40), 0)], 0)
        self.assertEqual(stats["unique_track_ids"], 1)
        self.assertEqual(stats["estimated_unique_vehicles"], 0)
        self.assertEqual(stats["unconfirmed_short_track_entities"], 1)

    def test_lane_roi_and_cardinal_direction_are_required(self):
        unconfigured = VehicleZoneFilter(None, "down")
        self.assertEqual(unconfigured.update(1, (10, 10, 40, 40), 0).status, "needs_lane_and_direction_calibration")

        gate = VehicleZoneFilter((0, 0, 100, 100), "down")
        self.assertEqual(gate.update(1, (10, 10, 40, 40), 0).status, "direction_pending")
        self.assertEqual(gate.update(1, (10, 15, 40, 45), 1).status, "allowed_direction")
        # Once direction is confirmed, brief stationary frames retain it.
        self.assertEqual(gate.update(1, (10, 15, 40, 45), 2).status, "allowed_direction")
        self.assertEqual(gate.update(2, (120, 10, 150, 40), 2).status, "outside_lane")

    def test_reverse_direction_is_rejected_and_track_state_expires(self):
        gate = VehicleZoneFilter((0, 0, 100, 100), "down", max_gap_frames=3)
        gate.update(1, (10, 50, 40, 80), 0)
        reverse = gate.update(1, (10, 40, 40, 70), 1)
        self.assertEqual(reverse.status, "opposite_direction")
        self.assertEqual(gate.prune_stale(10), 1)
        self.assertEqual(gate.update(1, (10, 30, 40, 60), 10).status, "direction_pending")

    def test_polygon_lane_membership_uses_vehicle_bottom_center(self):
        gate = VehicleZoneFilter((20, 20, 180, 20, 140, 180, 60, 180), "down")
        self.assertEqual(gate.update(1, (75, 20, 105, 50), 0).status, "direction_pending")
        self.assertEqual(gate.update(2, (75, 30, 105, 60), 0).status, "direction_pending")
        outside = gate.update(3, (0, 0, 30, 30), 1)
        self.assertEqual(outside.status, "outside_lane")

    def test_lane_roi_point_check_accepts_rectangle_and_polygon(self):
        self.assertTrue(point_in_roi((0, 0, 100, 100), 50, 100))
        self.assertFalse(point_in_roi((0, 0, 100, 100), 120, 50))
        polygon = (20, 20, 180, 20, 140, 180, 60, 180)
        self.assertTrue(point_in_roi(polygon, 100, 100))
        self.assertFalse(point_in_roi(polygon, 10, 100))

    def test_violation_history_can_be_forgotten_and_pruned(self):
        engine = ViolationEngine(StopLineConfig(enabled=True, stop_line_x1=0, stop_line_x2=100))
        engine.evaluate(detection(2, (10, 10, 40, 40), 0), signal_state="unknown", frame_shape=(100, 100, 3))
        self.assertEqual(engine.prune_stale(31, max_missing_frames=30), 1)
        engine.evaluate(detection(3, (10, 10, 40, 40), 32), signal_state="unknown", frame_shape=(100, 100, 3))
        engine.forget_track(3)
        self.assertNotIn(3, engine.history)

    def test_detection_outside_polygon_roi_is_filtered_before_bytetrack(self):
        import numpy as np

        polygon = (100, 120, 300, 120, 340, 360, 60, 360)
        det_filter = DetectionFilter(lane_roi=polygon, enable_perspective_filter=True)
        tracker = PreTrackByteTracker(frame_rate=25.0)
        frame = np.zeros((360, 640, 3), dtype=np.uint8)

        inside = Detection(1, "car", 0.92, (160, 210, 240, 300), frame_index=0)
        outside = Detection(1, "car", 0.95, (480, 210, 560, 300), frame_index=0)
        filtered = det_filter.filter([inside, outside], frame.shape)

        self.assertEqual(len(filtered.kept), 1)
        self.assertEqual(filtered.kept[0].bbox, inside.bbox)
        self.assertEqual(filtered.counts.get("outside_corridor_roi"), 1)

        tracked = tracker.update(filtered.kept, frame)
        self.assertEqual(len(tracked), 1)
        self.assertIsNotNone(tracked[0].track_id)
        # Outside detection never entered ByteTrack and has no target track ID.
        self.assertEqual(tracked[0].bbox, inside.bbox)

    def test_perspective_far_background_filtering_scales_across_resolutions(self):
        det_filter = DetectionFilter(enable_perspective_filter=True)
        for width, height in ((640, 360), (1920, 1080)):
            with self.subTest(resolution=f"{width}x{height}"):
                # Tiny far vehicle near top of intersection (by_norm=0.30, rel_h=0.04, rel_w=0.03)
                far_box = (0.45 * width, 0.26 * height, 0.48 * width, 0.30 * height)
                # Foreground vehicle in approach region (by_norm=0.75, rel_h=0.18, rel_w=0.12)
                near_box = (0.42 * width, 0.57 * height, 0.54 * width, 0.75 * height)
                res = det_filter.filter(
                    [
                        Detection(1, "car", 0.85, far_box),
                        Detection(1, "car", 0.88, near_box),
                    ],
                    (height, width, 3),
                )
                self.assertEqual(len(res.kept), 1)
                self.assertEqual(res.kept[0].bbox, near_box)
                self.assertEqual(res.counts.get("far_background_perspective"), 1)

    def test_duplicate_overlapping_and_oversized_boxes_are_filtered_before_tracking(self):
        det_filter = DetectionFilter(detection_roi=(0, 0, 640, 360), enable_perspective_filter=True)
        high = Detection(1, "car", 0.92, (200, 180, 320, 300))
        dup = Detection(1, "car", 0.70, (203, 182, 319, 298))
        oversized = Detection(1, "truck", 0.60, (5, 5, 635, 355))
        res = det_filter.filter([high, dup, oversized], (360, 640, 3))
        self.assertEqual(len(res.kept), 1)
        self.assertEqual(res.kept[0].confidence, 0.92)
        self.assertEqual(res.counts.get("duplicate_overlap"), 1)
        self.assertEqual(res.counts.get("oversized_box"), 1)

    def test_pretrack_bytetracker_preserves_id_across_frames_short_occlusion_and_reset(self):
        import numpy as np

        tracker = PreTrackByteTracker(frame_rate=25.0)
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        ids_before_occlusion: list[int] = []
        for idx in range(5):
            y1 = 260 - idx * 6
            det = Detection(3, "truck", 0.91, (120, y1, 220, y1 + 80), frame_index=idx)
            out = tracker.update([det], frame)
            self.assertEqual(len(out), 1)
            self.assertIsNotNone(out[0].track_id)
            ids_before_occlusion.append(int(out[0].track_id))
        # Track ID must stay constant (never reset per frame).
        self.assertEqual(len(set(ids_before_occlusion)), 1)
        original_id = ids_before_occlusion[0]

        # Short 2-frame occlusion: tracker receives empty list, then vehicle reappears nearby.
        self.assertEqual(tracker.update([], frame), [])
        self.assertEqual(tracker.update([], frame), [])
        reappeared = tracker.update(
            [Detection(3, "truck", 0.90, (120, 220, 220, 300), frame_index=7)],
            frame,
        )
        self.assertEqual(len(reappeared), 1)
        self.assertEqual(reappeared[0].track_id, original_id)

        # Switching video/camera resets tracker state cleanly.
        tracker.reset()
        after_reset = tracker.update(
            [Detection(1, "car", 0.90, (300, 180, 380, 260), frame_index=0)],
            frame,
        )
        self.assertEqual(len(after_reset), 1)
        self.assertEqual(after_reset[0].track_id, 1)

    def test_cross_traffic_and_opposite_direction_are_classified_separately(self):
        # Multi-corridor same-direction filter (left truck lane + middle motorbike lane, both moving "up").
        left_lane = (60, 100, 240, 100, 240, 360, 60, 360)
        mid_lane = (260, 100, 440, 100, 440, 360, 260, 360)
        gate = VehicleZoneFilter(left_lane, "up", corridor_rois=(left_lane, mid_lane))

        # Truck in left lane moving UP -> allowed_direction.
        self.assertEqual(gate.update(1, (100, 240, 200, 330), 0).status, "direction_pending")
        d_truck = gate.update(1, (100, 210, 200, 300), 1)
        self.assertEqual(d_truck.status, "allowed_direction")
        self.assertTrue(d_truck.allowed)
        self.assertTrue(d_truck.display_eligible)

        # Motorbike in middle lane moving UP -> allowed_direction.
        gate.update(2, (320, 240, 380, 320), 0)
        d_moto = gate.update(2, (320, 210, 380, 290), 1)
        self.assertEqual(d_moto.status, "allowed_direction")
        self.assertTrue(d_moto.allowed)

        # Cross-traffic vehicle moving LEFT -> cross_traffic, NOT allowed, NOT display_eligible.
        gate.update(3, (360, 150, 420, 210), 0)
        d_cross = gate.update(3, (310, 150, 370, 210), 1)
        self.assertEqual(d_cross.status, "cross_traffic")
        self.assertFalse(d_cross.allowed)
        self.assertFalse(d_cross.display_eligible)

        # Opposite-direction vehicle moving DOWN -> opposite_direction, NOT allowed, NOT display_eligible.
        gate.update(4, (110, 150, 170, 210), 0)
        d_opp = gate.update(4, (110, 190, 170, 250), 1)
        self.assertEqual(d_opp.status, "opposite_direction")
        self.assertFalse(d_opp.allowed)
        self.assertFalse(d_opp.display_eligible)

    def test_unreliable_roi_emits_warning_and_keeps_zone_unconfigured(self):
        det_filter = DetectionFilter(lane_roi=None, corridor_rois=(), detection_roi=None)
        self.assertIsNotNone(det_filter.warning)
        self.assertFalse(det_filter.has_spatial_roi)
        gate = VehicleZoneFilter(None, None)
        self.assertFalse(gate.configured)

    def test_evaluate_bbox_in_roi_comprehensive_cases(self):
        poly = (100, 100, 300, 100, 340, 300, 60, 300)

        # 1. Completely inside ROI.
        inside = evaluate_bbox_in_roi((150, 150, 230, 250), poly)
        self.assertIsInstance(inside, RoiEvaluation)
        self.assertTrue(inside.center_in)
        self.assertTrue(inside.bottom_center_in)
        self.assertAlmostEqual(inside.overlap_ratio, 1.0, places=5)
        self.assertTrue(inside.accepted)
        self.assertIsNone(inside.rejection_reason)

        # 2. Completely outside ROI (8. no intersection with polygon).
        outside = evaluate_bbox_in_roi((400, 150, 480, 250), poly)
        self.assertFalse(outside.center_in)
        self.assertFalse(outside.bottom_center_in)
        self.assertEqual(outside.overlap_ratio, 0.0)
        self.assertFalse(outside.accepted)
        self.assertEqual(outside.rejection_reason, "no_overlap")

        # 3. Vehicle right on ROI edge (bottom-center on boundary y=300).
        on_edge = evaluate_bbox_in_roi((150, 220, 230, 300), poly)
        self.assertTrue(on_edge.bottom_center_in)
        self.assertTrue(on_edge.accepted)

        # 4. Bottom-center inside ROI, center outside ROI (tall vehicle entering top edge y=100).
        tall_top = evaluate_bbox_in_roi((160, 30, 240, 120), poly)
        self.assertFalse(tall_top.center_in)       # center y=75 < 100
        self.assertTrue(tall_top.bottom_center_in) # bottom y=120 inside
        self.assertAlmostEqual(tall_top.overlap_ratio, 20.0 / 90.0, places=4)
        self.assertTrue(tall_top.accepted)

        # 5. Center inside ROI but overlap very low (< 0.30) -> MUST BE REJECTED!
        narrow_roi = (195, 195, 205, 205)  # 10x10 inside a huge 200x200 box -> overlap = 100/40000 = 0.0025
        low_center = evaluate_bbox_in_roi((100, 100, 300, 300), narrow_roi)
        self.assertTrue(low_center.center_in)
        self.assertFalse(low_center.bottom_center_in)
        self.assertLess(low_center.overlap_ratio, 0.01)
        self.assertFalse(low_center.accepted)
        self.assertEqual(low_center.rejection_reason, "low_overlap_center_only")

        # 6. Bottom-center outside ROI but overlap sufficient (exact audit case: y2=575, polygon ends at y=571).
        audit_poly = (120, 120, 680, 120, 720, 571, 100, 571)
        audit_bbox = (468, 475, 537, 575)
        audit_eval = evaluate_bbox_in_roi(audit_bbox, audit_poly)
        self.assertTrue(audit_eval.center_in)
        self.assertFalse(audit_eval.bottom_center_in)
        self.assertAlmostEqual(audit_eval.overlap_ratio, 0.96, places=3)
        self.assertTrue(audit_eval.accepted)

        # Adjacent-lane wide box spilling ~32% without center/bottom inside -> REJECTED!
        adjacent_box = (275, 140, 425, 240)  # rect ROI (100,100,320,300) -> x overlap 45/150 = 0.30, center x=350 outside
        adj_eval = evaluate_bbox_in_roi(adjacent_box, (100, 100, 320, 300))
        self.assertFalse(adj_eval.center_in)
        self.assertFalse(adj_eval.bottom_center_in)
        self.assertAlmostEqual(adj_eval.overlap_ratio, 0.30, places=4)
        self.assertFalse(adj_eval.accepted)

        # 7. Exact geometric intersection with a concave L-shaped polygon (not a coarse 3x3 grid!).
        l_poly = (0, 0, 100, 0, 100, 50, 50, 50, 50, 100, 0, 100)
        # Bbox (0,0,100,100) has area 10000; L-polygon covers 7500 -> exact overlap = 0.75!
        l_eval = evaluate_bbox_in_roi((0, 0, 100, 100), l_poly)
        self.assertAlmostEqual(l_eval.overlap_ratio, 0.75, places=5)
        self.assertAlmostEqual(bbox_roi_overlap_ratio((0, 0, 100, 100), l_poly), 0.75, places=5)
        self.assertTrue(l_eval.accepted)

        # 9. Invalid bounding box coordinates (inverted, zero-area, NaN, Inf, wrong arity).
        for bad_box in (
            (100, 100, 100, 200),
            (200, 100, 100, 200),
            (10, 20, float("nan"), 40),
            (10, 20, float("inf"), 40),
            (10, 20, 30),
            None,
        ):
            bad_eval = evaluate_bbox_in_roi(bad_box, poly)
            self.assertFalse(bad_eval.accepted)
            self.assertEqual(bad_eval.overlap_ratio, 0.0)
            self.assertEqual(bad_eval.rejection_reason, "invalid_bbox")

        # 10. Invalid ROI polygons (collinear, empty, too few points, NaN, inverted rect).
        for bad_roi in (
            None,
            (),
            (100, 100, 50, 200),
            (10, 10, 20, 20, 30, 30),  # collinear zero-area triangle
            (10, 10, 100, 100, 100),   # odd length
        ):
            bad_roi_eval = evaluate_bbox_in_roi((150, 150, 230, 250), bad_roi)
            self.assertFalse(bad_roi_eval.accepted)
            self.assertEqual(bad_roi_eval.overlap_ratio, 0.0)
            self.assertEqual(bad_roi_eval.rejection_reason, "invalid_roi")

    def test_layer1_and_layer2_share_identical_roi_membership_including_audit_edge_case(self):
        # Exact audit polygon ending at y=571 vs vehicle with y2=575.
        audit_poly = (120, 120, 680, 120, 720, 571, 100, 571)
        det_filter = DetectionFilter(lane_roi=audit_poly, enable_perspective_filter=False)
        zone_filter = VehicleZoneFilter(audit_poly, "up")

        cases = [
            ("audit_y2_575_vs_571", (468.0, 475.0, 537.0, 575.0), True),
            ("fully_inside", (300.0, 250.0, 380.0, 350.0), True),
            ("far_outside", (10.0, 250.0, 70.0, 350.0), False),
            ("tiny_corner_touch", (85.0, 560.0, 115.0, 590.0), False),
            ("tall_top_bottom_in", (300.0, 40.0, 380.0, 145.0), True),
        ]
        for tid, (name, bbox, expected_inside) in enumerate(cases, start=1):
            with self.subTest(case=name):
                l1_res = det_filter.filter([detection(tid, bbox, 0)], (576, 768, 3))
                l1_inside = len(l1_res.kept) == 1
                l2_dec = zone_filter.update(tid, bbox, 0)
                l2_inside = l2_dec.inside_lane
                self.assertEqual(l1_inside, expected_inside)
                self.assertEqual(l2_inside, expected_inside)
                self.assertEqual(l1_inside, l2_inside)

    def test_edge_oscillation_grace_prevents_immediate_forget_but_blocks_outside_violation(self):
        poly = (100, 100, 300, 100, 300, 300, 100, 300)
        gate = VehicleZoneFilter(poly, "down", edge_grace_frames=2)

        # Vehicle moves inside ROI and establishes direction "down".
        self.assertEqual(gate.update(7, (150, 120, 210, 170), 0).status, "direction_pending")
        self.assertEqual(gate.update(7, (150, 140, 210, 190), 1).status, "allowed_direction")

        # Transient 2-frame detection noise pushes box outside ROI:
        # inside_lane=False (cannot violate while outside), should_forget=False (state kept!).
        out1 = gate.update(7, (310, 140, 370, 190), 2)
        self.assertEqual(out1.status, "outside_lane")
        self.assertFalse(out1.inside_lane)
        self.assertFalse(out1.should_forget)

        out2 = gate.update(7, (310, 150, 370, 200), 3)
        self.assertEqual(out2.status, "outside_lane")
        self.assertFalse(out2.should_forget)

        # Returning inside ROI on frame 4 retains confirmed direction immediately (not reset to pending).
        back = gate.update(7, (150, 160, 210, 210), 4)
        self.assertEqual(back.status, "allowed_direction")
        self.assertTrue(back.inside_lane)

        # Staying outside for 3 consecutive frames (> edge_grace_frames=2) triggers forget!
        self.assertFalse(gate.update(7, (350, 160, 410, 210), 5).should_forget)
        self.assertFalse(gate.update(7, (350, 170, 410, 220), 6).should_forget)
        out3 = gate.update(7, (350, 180, 410, 230), 7)
        self.assertTrue(out3.should_forget)
        self.assertNotIn(7, gate._confirmed_direction)

    def test_motion_reassociation_across_gaps_1_to_5_frames_and_123px_distance(self):
        # Cases 1..5: Missing detection for 1, 2, 3, 4, 5 frames along steady upward trajectory.
        for missing in (1, 2, 3, 4, 5):
            with self.subTest(missing_frames=missing):
                ledger = VehicleTrackLedger(fps=16.0)
                # Track 1 moves UP at -10 px/frame on frames 0, 1, 2.
                for f in (0, 1, 2):
                    y2 = 500.0 - f * 10.0
                    det = Detection(2, "motorcycle", 0.9, (480.0, y2 - 110.0, 525.0, y2), track_id=1, frame_index=f, timestamp=f / 16.0)
                    ledger.update([det], f, corridor_by_track={1: 0}, direction_by_track={1: "up"})
                # Missing for `missing` frames -> next observed frame is 2 + missing + 1.
                f_next = 2 + missing + 1
                y2_next = 500.0 - f_next * 10.0
                det_new = Detection(2, "motorcycle", 0.9, (482.0, y2_next - 105.0, 526.0, y2_next), track_id=9, frame_index=f_next, timestamp=f_next / 16.0)
                stats = ledger.update([det_new], f_next, corridor_by_track={9: 0}, direction_by_track={9: "up"})
                self.assertEqual(ledger.track_to_entity[9], ledger.track_to_entity[1])
                self.assertEqual(stats["id_switch_merges"], 1)

        # Case 6: ~123px displacement across a 13-frame gap at 16fps (0.8125s < 0.90s), mirroring cctv_6s_h264.mp4.
        ledger123 = VehicleTrackLedger(fps=16.0)
        for f, y2 in ((20, 576.0), (22, 556.0), (24, 536.0), (32, 478.0)):
            det = Detection(2, "motorcycle", 0.85, (478.0, y2 - 135.0, 524.0, y2), track_id=2, frame_index=f, timestamp=f / 16.0)
            ledger123.update([det], f, corridor_by_track={2: 0}, direction_by_track={2: "up"})
        # 13 frames later at f=45 (t=2.8125s): y2=355 (123px jump from y2=478, perspective shrunk 39x93).
        det_after = Detection(2, "motorcycle", 0.70, (489.0, 262.0, 528.0, 355.0), track_id=7, frame_index=45, timestamp=45 / 16.0)
        stats123 = ledger123.update([det_after], 45, corridor_by_track={7: 0}, direction_by_track={7: None})
        self.assertEqual(ledger123.track_to_entity[7], ledger123.track_to_entity[2])
        self.assertEqual(stats123["motion_reassociations"], 1)

    def test_motion_reassociation_rejects_ambiguous_and_unsafe_matches(self):
        def seed_up_track(ledger, tid=1, x1=200.0, corridor=0, cls="motorcycle"):
            for f in (0, 1, 2):
                y2 = 400.0 - f * 12.0
                d = Detection(2, cls, 0.9, (x1, y2 - 80.0, x1 + 40.0, y2), track_id=tid, frame_index=f, timestamp=f / 16.0)
                ledger.update([d], f, corridor_by_track={tid: corridor}, direction_by_track={tid: "up"})

        # Case 7: Two same-class motorcycles riding side-by-side -> MUST NOT merge across lanes.
        led7 = VehicleTrackLedger(fps=16.0)
        seed_up_track(led7, tid=1, x1=200.0, corridor=0)
        # Neighbor bike 75px to the right appears at f=6 while track 1 is lost.
        neighbor = Detection(2, "motorcycle", 0.9, (275.0, 248.0, 315.0, 328.0), track_id=2, frame_index=6, timestamp=6 / 16.0)
        led7.update([neighbor], 6, corridor_by_track={2: 0}, direction_by_track={2: "up"})
        self.assertNotEqual(led7.track_to_entity[2], led7.track_to_entity[1])

        # Case 8: Two crossing/intersecting vehicles -> perpendicular vehicle MUST NOT merge into upward track.
        led8 = VehicleTrackLedger(fps=16.0)
        seed_up_track(led8, tid=1, x1=200.0, corridor=0)
        crosser = Detection(2, "motorcycle", 0.9, (200.0, 248.0, 240.0, 328.0), track_id=2, frame_index=6, timestamp=6 / 16.0)
        led8.update([crosser], 6, corridor_by_track={2: 0}, direction_by_track={2: "right"})
        self.assertNotEqual(led8.track_to_entity[2], led8.track_to_entity[1])

        # Case 9: Opposite-direction vehicle near old track -> MUST NOT merge.
        led9 = VehicleTrackLedger(fps=16.0)
        seed_up_track(led9, tid=1, x1=200.0, corridor=0)
        opp = Detection(2, "motorcycle", 0.9, (200.0, 248.0, 240.0, 328.0), track_id=2, frame_index=6, timestamp=6 / 16.0)
        led9.update([opp], 6, corridor_by_track={2: 0}, direction_by_track={2: "down"})
        self.assertNotEqual(led9.track_to_entity[2], led9.track_to_entity[1])

        # Case 10: Two equally plausible old candidates -> ambiguous, MUST NOT merge!
        led10 = VehicleTrackLedger(fps=16.0)
        for f in (0, 1, 2):
            y2 = 400.0 - f * 12.0
            d1 = Detection(2, "motorcycle", 0.9, (192.0, y2 - 80.0, 232.0, y2), track_id=1, frame_index=f, timestamp=f / 16.0)
            d2 = Detection(2, "motorcycle", 0.9, (208.0, y2 - 80.0, 248.0, y2), track_id=2, frame_index=f, timestamp=f / 16.0)
            led10.update([d1, d2], f, corridor_by_track={1: 0, 2: 0}, direction_by_track={1: "up", 2: "up"})
        # Single detection centered symmetrically between track 1 and track 2 at f=6 -> tie score!
        amb = Detection(2, "motorcycle", 0.9, (200.0, 248.0, 240.0, 328.0), track_id=5, frame_index=6, timestamp=6 / 16.0)
        stats10 = led10.update([amb], 6, corridor_by_track={5: 0}, direction_by_track={5: "up"})
        self.assertNotIn(led10.track_to_entity[5], {led10.track_to_entity[1], led10.track_to_entity[2]})
        self.assertGreaterEqual(stats10["ambiguous_reassociation_rejections"], 1)

        # Case 11: Incompatible class (car vs motorcycle) -> MUST NOT merge.
        led11 = VehicleTrackLedger(fps=16.0)
        seed_up_track(led11, tid=1, x1=200.0, corridor=0, cls="motorcycle")
        car_det = Detection(1, "car", 0.9, (200.0, 248.0, 240.0, 328.0), track_id=2, frame_index=6, timestamp=6 / 16.0)
        led11.update([car_det], 6, corridor_by_track={2: 0}, direction_by_track={2: "up"})
        self.assertNotEqual(led11.track_to_entity[2], led11.track_to_entity[1])

        # Case 12: Incompatible corridor (0 vs 1) -> MUST NOT merge.
        led12 = VehicleTrackLedger(fps=16.0)
        seed_up_track(led12, tid=1, x1=200.0, corridor=0)
        other_corr = Detection(2, "motorcycle", 0.9, (200.0, 248.0, 240.0, 328.0), track_id=2, frame_index=6, timestamp=6 / 16.0)
        led12.update([other_corr], 6, corridor_by_track={2: 1}, direction_by_track={2: "up"})
        self.assertNotEqual(led12.track_to_entity[2], led12.track_to_entity[1])

        # Case 13: Incompatible direction (moving backwards relative to track velocity) -> MUST NOT merge.
        led13 = VehicleTrackLedger(fps=16.0)
        seed_up_track(led13, tid=1, x1=200.0, corridor=0)
        backward = Detection(2, "motorcycle", 0.9, (200.0, 360.0, 240.0, 440.0), track_id=2, frame_index=6, timestamp=6 / 16.0)
        led13.update([backward], 6, corridor_by_track={2: 0}, direction_by_track={2: None})
        self.assertNotEqual(led13.track_to_entity[2], led13.track_to_entity[1])

        # Case 14: Abnormal bbox size jump (3x wider & taller) -> MUST NOT merge.
        led14 = VehicleTrackLedger(fps=16.0)
        seed_up_track(led14, tid=1, x1=200.0, corridor=0)
        huge = Detection(2, "motorcycle", 0.9, (160.0, 168.0, 280.0, 408.0), track_id=2, frame_index=6, timestamp=6 / 16.0)
        led14.update([huge], 6, corridor_by_track={2: 0}, direction_by_track={2: "up"})
        self.assertNotEqual(led14.track_to_entity[2], led14.track_to_entity[1])

        # Case 15: Gap exceeds temporal limit (1.25s > 0.90s / > 14 frames) -> MUST NOT merge.
        led15 = VehicleTrackLedger(fps=16.0)
        seed_up_track(led15, tid=1, x1=200.0, corridor=0)
        too_late = Detection(2, "motorcycle", 0.9, (200.0, 100.0, 240.0, 180.0), track_id=2, frame_index=22, timestamp=22 / 16.0)
        led15.update([too_late], 22, corridor_by_track={2: 0}, direction_by_track={2: "up"})
        self.assertNotEqual(led15.track_to_entity[2], led15.track_to_entity[1])

    def test_reassociation_crossing_evidence_and_signal_consistency_gates(self):
        stop_line = StopLineConfig(stop_line_ratio=470 / 576, stop_line_x1=140, stop_line_x2=660, stop_line_y1=470, stop_line_y2=470, direction="up", enabled=True)

        # Case 16: Re-association succeeds BEFORE stop-line -> NO crossing event created.
        led16 = VehicleTrackLedger(fps=16.0)
        eng16 = ViolationEngine(stop_line)
        for f, tid, y2 in ((0, 1, 560.0), (1, 1, 550.0), (2, 1, 540.0), (7, 4, 490.0)):
            eng16.observe_signal(f, "red")
            det = Detection(2, "motorcycle", 0.9, (480.0, y2 - 100.0, 525.0, y2), track_id=tid, frame_index=f, timestamp=f / 16.0)
            led16.update([det], f, corridor_by_track={tid: 0}, direction_by_track={tid: "up"})
            jid = led16.track_to_entity[tid]
            self.assertFalse(eng16.evaluate(det, signal_state="red", frame_shape=(576, 768, 3), journey_id=jid, direction_allowed=True))
        self.assertEqual(led16.track_to_entity[4], led16.track_to_entity[1])

        # Case 17: Re-association succeeds ACROSS stop-line with continuous RED signal -> 1 valid interpolated crossing!
        led17 = VehicleTrackLedger(fps=16.0)
        eng17 = ViolationEngine(stop_line)
        evs17 = []
        for f in range(15):
            eng17.observe_signal(f, "red")
        for f, tid, y2 in ((0, 1, 520.0), (1, 1, 510.0), (2, 1, 500.0), (8, 5, 440.0), (9, 5, 430.0)):
            det = Detection(2, "motorcycle", 0.9, (480.0, y2 - 100.0, 525.0, y2), track_id=tid, frame_index=f, timestamp=f / 16.0)
            led17.update([det], f, corridor_by_track={tid: 0}, direction_by_track={tid: "up"})
            jid = led17.track_to_entity[tid]
            evs17.append(eng17.evaluate(det, signal_state="red", frame_shape=(576, 768, 3), journey_id=jid, direction_allowed=True))
        self.assertEqual(led17.track_to_entity[5], led17.track_to_entity[1])
        self.assertEqual(sum(evs17), 1)
        self.assertTrue(eng17.history[5]["crossing_interpolated"])
        self.assertEqual(eng17.history[5]["crossing_gap_frames"], 6)
        self.assertEqual(eng17.history[5]["crossing_timestamp_basis"], "interpolated_across_gap")

        # Case 18: Re-association succeeds ACROSS stop-line, but signal dipped to UNKNOWN during gap -> 0 violations!
        led18 = VehicleTrackLedger(fps=16.0)
        eng18 = ViolationEngine(stop_line)
        for f in range(15):
            eng18.observe_signal(f, "unknown" if f == 5 else "red")
        evs18 = []
        for f, tid, y2 in ((0, 1, 520.0), (1, 1, 510.0), (2, 1, 500.0), (8, 5, 440.0)):
            det = Detection(2, "motorcycle", 0.9, (480.0, y2 - 100.0, 525.0, y2), track_id=tid, frame_index=f, timestamp=f / 16.0)
            led18.update([det], f, corridor_by_track={tid: 0}, direction_by_track={tid: "up"})
            jid = led18.track_to_entity[tid]
            evs18.append(eng18.evaluate(det, signal_state="red", frame_shape=(576, 768, 3), journey_id=jid, direction_allowed=True))
        self.assertEqual(led18.track_to_entity[5], led18.track_to_entity[1])
        self.assertEqual(sum(evs18), 0)

    def test_p01_p02_integration_seams_inherit_dedup_and_deferred_pending_crossing(self):
        # Seam 1: inherit_track + same-frame update must not duplicate frame_index in trajectory deque.
        zf = VehicleZoneFilter((100, 100, 600, 571), "up")
        zf.update(1, (470.0, 480.0, 530.0, 570.0), 19)
        zf.update(1, (470.0, 440.0, 530.0, 530.0), 24)
        first_dec = zf.update(7, (489.0, 262.0, 528.0, 355.0), 45)
        self.assertEqual(first_dec.status, "direction_pending")
        self.assertTrue(zf.inherit_track(1, 7))
        second_dec = zf.update(7, (489.0, 262.0, 528.0, 355.0), 45)
        self.assertEqual(second_dec.status, "allowed_direction")
        frame_indices = [item[0] for item in zf._points[7]]
        self.assertEqual(frame_indices, [19, 24, 45])

        # Seam 2: Crossing while direction_status == 'direction_pending' defers consumption so
        # confirming allowed_direction on next frame still records the frozen RED crossing once.
        stop_line = StopLineConfig(
            stop_line_ratio=470 / 576, stop_line_x1=140, stop_line_x2=660,
            stop_line_y1=470, stop_line_y2=470, direction="up", enabled=True,
        )
        eng_red = ViolationEngine(stop_line)
        for f in range(6):
            eng_red.observe_signal(f, "red")
        r0 = eng_red.evaluate(
            Detection(2, "motorcycle", 0.9, (480.0, 380.0, 525.0, 480.0), track_id=1, frame_index=0, timestamp=0.0),
            signal_state="red", frame_shape=(576, 768, 3), journey_id=1,
            direction_allowed=False, direction_status="direction_pending",
        )
        r1 = eng_red.evaluate(
            Detection(2, "motorcycle", 0.9, (480.0, 360.0, 525.0, 460.0), track_id=1, frame_index=1, timestamp=0.1),
            signal_state="red", frame_shape=(576, 768, 3), journey_id=1,
            direction_allowed=False, direction_status="direction_pending",
        )
        self.assertFalse(r0)
        self.assertFalse(r1)
        self.assertFalse(eng_red.history[1]["crossing_consumed"])
        self.assertEqual(eng_red.history[1]["crossing_signal"], "red")
        self.assertEqual(eng_red.history[1]["state"], "crossing_pending_direction")
        frozen_crossing_ts = eng_red.history[1]["crossing_timestamp"]

        # Next frame confirms allowed_direction -> violation emitted once with original crossing timestamp.
        r2 = eng_red.evaluate(
            Detection(2, "motorcycle", 0.9, (480.0, 340.0, 525.0, 440.0), track_id=1, frame_index=2, timestamp=0.2),
            signal_state="red", frame_shape=(576, 768, 3), journey_id=1,
            direction_allowed=True, direction_status="allowed_direction",
        )
        r3 = eng_red.evaluate(
            Detection(2, "motorcycle", 0.9, (480.0, 320.0, 525.0, 420.0), track_id=1, frame_index=3, timestamp=0.3),
            signal_state="red", frame_shape=(576, 768, 3), journey_id=1,
            direction_allowed=True, direction_status="allowed_direction",
        )
        self.assertTrue(r2)
        self.assertFalse(r3)
        self.assertTrue(eng_red.history[1]["crossing_consumed"])
        self.assertEqual(eng_red.history[1]["crossing_timestamp"], frozen_crossing_ts)

        # Seam 3: GREEN crossing while direction_pending followed by RED when allowed_direction confirms
        # MUST NOT retroactively trigger a red-light violation!
        eng_green = ViolationEngine(stop_line)
        eng_green.observe_signal(0, "green")
        eng_green.observe_signal(1, "green")
        eng_green.observe_signal(2, "red")
        g0 = eng_green.evaluate(
            Detection(2, "motorcycle", 0.9, (480.0, 380.0, 525.0, 480.0), track_id=1, frame_index=0, timestamp=0.0),
            signal_state="green", frame_shape=(576, 768, 3), journey_id=1,
            direction_allowed=False, direction_status="direction_pending",
        )
        g1 = eng_green.evaluate(
            Detection(2, "motorcycle", 0.9, (480.0, 360.0, 525.0, 460.0), track_id=1, frame_index=1, timestamp=0.1),
            signal_state="green", frame_shape=(576, 768, 3), journey_id=1,
            direction_allowed=False, direction_status="direction_pending",
        )
        g2 = eng_green.evaluate(
            Detection(2, "motorcycle", 0.9, (480.0, 340.0, 525.0, 440.0), track_id=1, frame_index=2, timestamp=0.2),
            signal_state="red", frame_shape=(576, 768, 3), journey_id=1,
            direction_allowed=True, direction_status="allowed_direction",
        )
        self.assertEqual((g0, g1, g2), (False, False, False))
        self.assertTrue(eng_green.history[1]["crossing_consumed"])
        self.assertEqual(eng_green.history[1]["crossing_signal"], "green")


if __name__ == "__main__":
    unittest.main()
