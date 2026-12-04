# TASK 14H — CHANGE LOG

## Files Modified & Added

1. **`app.py`**
   - **Blocker A (AutoGeometry 12-Component Auto-Validation):** Extended `_build_geometry_review_bundle(context)` to produce explicit per-component metadata (`status`, `confidence`, `source`, `evidence_frames`, `validation_reason`, `association_id`) for all 12 geometry components (`road_roi`, `road_topology`, `approach`, `lane_boundaries`, `allowed_direction`, `signal_roi`, `signal_cluster`, `signal_to_approach`, `stop_line`, `crosswalk`, `post_line_violation_region`, `corridor_enforcement_binding`), strictly separating `auto_validated`, `manually_confirmed`, `candidate`, `estimated`, `needs_confirmation`, and `unknown`.
   - **Blocker B (Multi-Frame Character-Level OCR Consensus):** Added `_char_level_multiframe_consensus()` and integrated it into `resolve_violation_plate_from_crops()` so multi-frame OCR readings of the same vehicle track vote position-by-position (confidence-weighted) and re-validate strictly through `validate_vietnamese_plate(..., channel="ocr")` without loosening format/confidence rules or hallucinating plates on unreadable CCTV crops.

2. **`templates/index.html`**
   - Updated `openGeometryReviewUI()` in `#uploadGeometryReview` to explicitly show **AI đã tự xác nhận (`auto_validated_components`)** in green and **Chỉ cần xác nhận (`unresolved_components`)** in amber so users do not redraw components already auto-validated by AI.

3. **`scripts/run_regression.py`** *(new)*
   - **Blocker C (Regression Exit-Code Integrity):** Added a clean, zero-masking Python unittest runner that captures verbose test output into `--output`, writes the structured summary (`Total collected`, `Tests run`, `Passed`, `Failed`, `Errors`, `Skipped`, `ACTUAL_EXIT_CODE`) to stdout (avoiding Windows PowerShell 5.1's `2>&1 | Tee-Object` false `NativeCommandError` exit code 1), and exits with `0` iff `failed == 0 and errors == 0`.

4. **`tests/test_task14h_blockers.py`** *(new)*
   - Added 3 focused tests verifying 12-component AutoGeometry provenance/auto-validation separation and character-level multi-frame OCR consensus voting + garbage rejection.
