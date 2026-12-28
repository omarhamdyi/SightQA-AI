"""Object detector wrapper supporting real YOLOv8 hygiene inference with a fast fallback."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from PIL import Image

logger = logging.getLogger("inference_grpc")

HYGIENE_LABELS = {"Bare Hand", "Glove"}
TRAFFIC_AND_CROWD_LABELS = {"person", "bicycle", "car", "motorcycle", "bus", "truck"}


@dataclass(frozen=True)
class DetectionResult:
    """Single object detection returned by the vision model."""

    label: str
    confidence: float
    bbox_x: float
    bbox_y: float
    bbox_w: float
    bbox_h: float


class VisionDetector:
    """Runs YOLOv8 (when `ultralytics` is installed) or a deterministic fallback detector."""

    def __init__(
        self,
        model_weights: str = "yolov8n.pt",
        allowed_labels: set[str] | None = None,
    ) -> None:
        self._model = None
        self._allowed_labels = allowed_labels if allowed_labels is not None else HYGIENE_LABELS
        self.model_name = "sightqa-gloves-fallback-v1"

        try:
            from ultralytics import YOLO  # type: ignore[import-not-found]

            self._model = YOLO(model_weights)
            self.model_name = model_weights
            logger.info("Loaded real YOLO model: %s", model_weights)
        except Exception as exc:
            logger.warning("Ultralytics YOLO unavailable (%s); using lightweight fallback detector", exc)

    def detect(self, image_bytes: bytes, frame_number: int = 1) -> list[DetectionResult]:
        """Run object detection on raw JPEG/PNG bytes and return traffic/crowd boxes."""
        with Image.open(io.BytesIO(image_bytes)) as img:
            width, height = img.size
            if self._model is not None:
                return self._run_yolo(img)
            return self._run_fallback(width=width, height=height, frame_number=frame_number)

    def _run_yolo(self, img: Image.Image) -> list[DetectionResult]:
        """Run real Ultralytics YOLO inference and filter for configured labels."""
        results = self._model.predict(img, verbose=False)
        detections: list[DetectionResult] = []
        for res in results:
            names = res.names
            for box in res.boxes:
                cls_id = int(box.cls[0].item())
                label = str(names[cls_id])
                if label not in self._allowed_labels:
                    continue
                conf = float(box.conf[0].item())
                x1, y1, x2, y2 = [float(v) for v in box.xyxy[0].tolist()]
                detections.append(
                    DetectionResult(
                        label=label,
                        confidence=round(conf, 4),
                        bbox_x=round(x1, 1),
                        bbox_y=round(y1, 1),
                        bbox_w=round(x2 - x1, 1),
                        bbox_h=round(y2 - y1, 1),
                    )
                )
        return detections

    def _run_fallback(self, *, width: int, height: int, frame_number: int) -> list[DetectionResult]:
        """Deterministic lightweight gloves detections for CI/unit tests without PyTorch."""
        base_x = float((frame_number * 37) % max(width - 120, 1))
        base_y = float((frame_number * 23) % max(height - 90, 1))
        return [
            DetectionResult("Bare Hand", 0.78, base_x, base_y, 85.0, 70.0),
            DetectionResult("Glove", 0.91, base_x + 110.0, base_y + 15.0, 80.0, 65.0),
        ]
