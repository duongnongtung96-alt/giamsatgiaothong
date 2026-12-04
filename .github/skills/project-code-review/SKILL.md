---
name: project-code-review
description: Review and safely improve the existing three-model YOLO11+CBAM red-light violation project, preserving its architecture and requiring truthful verification.
---

# Project Code Review

## Current architecture
The project uses three independent YOLO11+CBAM checkpoints:
- YOLO-A vehicle detector: bus/car/motorbike/truck, `models/yoloA/best.pt`.
- YOLO-B V2 traffic-light detector: green/red/yellow, `models/yoloB/best.pt`.
- YOLO-C license-plate detector: license_plate, `models/yoloC/best.pt`.

The default runtime is `three_models`. Legacy mode is compatibility-only. Do not conflate the two architectures.

## Review and implementation principles
- Read existing code and all related callers before editing.
- Continue on the existing project; do not rebuild it or create a second production pipeline.
- Prefer small, targeted changes and preserve existing APIs/functionality.
- Never silently change weights, class mappings, CBAM, OCR engine, thresholds, or dependency versions.
- Never overwrite production database/evidence/model files or create fake violation records.
- Every code change should have a reason, affected-file scope, regression test, result log, and rollback path.

## Critical violation semantics
- Use the vehicle bottom-center consistently for lane membership and crossing.
- Crossing is a finite stop-line segment with direction validation.
- Signal state is sampled at the physical crossing time, not the later debounce/confirmation frame.
- Red at crossing followed by green before confirmation remains a violation; green at crossing followed by red later is not; unknown/transition at crossing is inconclusive.
- Require stable track, valid lane/direction, and sufficient evidence. Never infer violation merely from a vehicle being inside an intersection.
- Do not link a plate to a vehicle using OCR text; use spatial/track association and preserve UNKNOWN when uncertain.

## Upload/live separation and access control
- Upload analysis is isolated per uploaded video and must not inherit camera calibration.
- Candidate geometry is not confirmed geometry. Uncertain geometry must not create business records.
- Live camera calibration is per camera and Admin-only.
- Public users can only access public lookup. Enforce access at server endpoints, not only in the UI.

## Verification requirements
For each change, run applicable syntax, import, unit, regression, integration, API, permission, media and database checks. Report the exact command and counts. Distinguish mocked logic tests from real model/video accuracy. If dependencies, GPU, camera, labeled data or real deployment environment are unavailable, mark the corresponding tests NOT RUN/NOT VERIFIED; never claim them as passed.

Detailed current contract: `docs/PROJECT_CONTRACT.md`. Current audit and test limitations: `docs/CURRENT_PROJECT_AUDIT_20261119.md`.
