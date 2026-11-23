"""Real-world dataset collection for API Sentinel (pilot v0.1).

Pipeline: discover (freeze candidate versions) -> collect (fetch, preprocess, validate,
dedupe, oasdiff, normalize) -> report (stats, annotation template).

Models here are DATASET-SPECIFIC and intentionally separate from the shared proposal in
``api_sentinel.schemas`` (see docs/SCHEMAS.md and the proposed changes listed in
docs/PILOT_REPORT.md). See data/real/pilot/v0.1/README.md for usage.
"""
