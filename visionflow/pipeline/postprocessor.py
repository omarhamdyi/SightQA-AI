"""NumPy + Cython post-processing engine for filtering and summarizing AI detections."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from visionflow.inference_grpc.detector import DetectionResult

VEHICLE_LABELS = {"car", "bus", "truck", "motorcycle", "bicycle"}

try:
    from visionflow.pipeline.fast_iou import compute_iou_fast as _compute_iou  # type: ignore[import-not-found]

    USING_CYTHON = True
except ImportError:
    USING_CYTHON = False

    def _compute_iou(
        x1: float, y1: float, w1: float, h1: float,
        x2: float, y2: float, w2: float, h2: float,
    ) -> float:
        """Pure-Python IoU fallback when Cython extension is not yet compiled."""
        inter_x1 = max(x1, x2)
        inter_y1 = max(y1, y2)
        inter_x2 = min(x1 + w1, x2 + w2)
        inter_y2 = min(y1 + h1, y2 + h2)
        inter_w = max(0.0, inter_x2 - inter_x1)
        inter_h = max(0.0, inter_y2 - inter_y1)
        inter_area = inter_w * inter_h
        if inter_area <= 0.0:
            return 0.0
        union_area = (w1 * h1) + (w2 * h2) - inter_area
        return inter_area / union_area if union_area > 0.0 else 0.0


@dataclass(frozen=True)
class ConfidenceStats:
    """Vectorized NumPy confidence statistics across a batch of detections."""

    count: int
    mean: float
    median: float
    std: float
    p90: float


def compute_confidence_stats(detections: list[DetectionResult]) -> ConfidenceStats:
    """Compute vectorized NumPy statistics on detection confidence scores."""
    if not detections:
        return ConfidenceStats(count=0, mean=0.0, median=0.0, std=0.0, p90=0.0)

    scores = np.array([d.confidence for d in detections], dtype=np.float64)
    return ConfidenceStats(
        count=int(scores.size),
        mean=round(float(np.mean(scores)), 4),
        median=round(float(np.median(scores)), 4),
        std=round(float(np.std(scores)), 4),
        p90=round(float(np.percentile(scores, 90)), 4),
    )


def apply_nms(
    detections: list[DetectionResult],
    *,
    min_confidence: float = 0.5,
    iou_threshold: float = 0.5,
) -> list[DetectionResult]:
    """Filter low-confidence boxes and suppress overlapping same-label duplicates."""
    filtered = [d for d in detections if d.confidence >= min_confidence]
    filtered.sort(key=lambda d: d.confidence, reverse=True)

    kept: list[DetectionResult] = []
    for candidate in filtered:
        is_duplicate = any(
            existing.label == candidate.label
            and _compute_iou(
                existing.bbox_x, existing.bbox_y, existing.bbox_w, existing.bbox_h,
                candidate.bbox_x, candidate.bbox_y, candidate.bbox_w, candidate.bbox_h,
            )
            >= iou_threshold
            for existing in kept
        )
        if not is_duplicate:
            kept.append(candidate)
    return kept


def summarize_traffic_counts(detections: list[DetectionResult]) -> dict[str, int]:
    """Summarize total vehicles and people detected across frames."""
    vehicles = sum(1 for d in detections if d.label in VEHICLE_LABELS)
    people = sum(1 for d in detections if d.label == "person")
    return {"vehicles": vehicles, "people": people, "total": len(detections)}
