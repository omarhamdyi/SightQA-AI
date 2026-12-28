"""Gloves Rule Engine and evidence snapshot annotator for SightQA."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw

from visionflow.inference_grpc.detector import DetectionResult

COLOR_BARE_HAND = "#EF4444"
COLOR_GLOVE = "#22C55E"


def evaluate_gloves_rule(
    detections: list[DetectionResult],
    rules_enabled: list[str],
    *,
    conf_threshold: float = 0.45,
) -> DetectionResult | None:
    """Return the highest-confidence `Bare Hand` violation if `no_gloves` is enabled."""
    if "no_gloves" not in rules_enabled:
        return None
    matches = [
        d
        for d in detections
        if d.label == "Bare Hand" and d.confidence >= conf_threshold
    ]
    if not matches:
        return None
    return max(matches, key=lambda d: d.confidence)


def annotate_and_save_snapshot(
    image_bytes: bytes,
    detections: list[DetectionResult],
    output_path: Path,
) -> Path:
    """Draw bounding boxes (`Bare Hand` red, `Glove` green) and save as JPEG."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb_img = img.convert("RGB")
        draw = ImageDraw.Draw(rgb_img)
        for det in detections:
            if det.label not in {"Bare Hand", "Glove"}:
                continue
            color = COLOR_BARE_HAND if det.label == "Bare Hand" else COLOR_GLOVE
            x1 = det.bbox_x
            y1 = det.bbox_y
            x2 = det.bbox_x + det.bbox_w
            y2 = det.bbox_y + det.bbox_h
            draw.rectangle([x1, y1, x2, y2], outline=color, width=3)
            label_text = f"{det.label} {det.confidence:.2f}"
            text_y = max(y1 - 14, 0.0)
            draw.text((x1 + 2, text_y), label_text, fill=color)
        rgb_img.save(output_path, format="JPEG", quality=85)
    return output_path
