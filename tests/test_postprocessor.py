"""Unit tests for NumPy statistics and IoU/NMS post-processing."""

from __future__ import annotations

from visionflow.inference_grpc.detector import DetectionResult
from visionflow.pipeline.postprocessor import (
    apply_nms,
    compute_confidence_stats,
    summarize_traffic_counts,
)


def test_postprocessor_stats_nms_and_counts() -> None:
    detections = [
        DetectionResult("car", 0.95, 100.0, 100.0, 80.0, 50.0),
        DetectionResult("car", 0.85, 102.0, 101.0, 80.0, 50.0),  # duplicate overlap -> suppressed
        DetectionResult("car", 0.30, 300.0, 200.0, 60.0, 40.0),  # below min_confidence -> dropped
        DetectionResult("person", 0.91, 250.0, 120.0, 40.0, 90.0),
    ]

    stats = compute_confidence_stats(detections)
    assert stats.count == 4
    assert stats.p90 > 0.9

    kept = apply_nms(detections, min_confidence=0.5, iou_threshold=0.5)
    assert len(kept) == 2
    assert [d.label for d in kept] == ["car", "person"]

    counts = summarize_traffic_counts(kept)
    assert counts == {"vehicles": 1, "people": 1, "total": 2}
