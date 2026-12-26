"""Object detector wrapper supporting real YOLOv8n inference with a fast fallback."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from PIL import Image

logger = logging.getLogger("inference_grpc")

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
    """Runs YOLOv8n (when `ultralytics` is installed) or a deterministic fallback detector."""

    def __init__(self, model_weights: str = "yolov8n.pt") -> None:
        self._model = None
        self.model_name = "visionflow-fallback-v1"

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
        """Run real Ultralytics YOLOv8n inference and filter for traffic/crowd classes."""
        results = self._model.predict(img, verbose=False)
        detections: list[DetectionResult] = []
        for res in results:
            names = res.names
            for box in res.boxes:
                cls_id = int(box.cls[0].item())
                label = str(names[cls_id])
                if label not in TRAFFIC_AND_CROWD_LABELS:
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
        """Deterministic lightweight detections for CI/unit tests without PyTorch."""
        base_x = float((frame_number * 37) % max(width - 120, 1))
        base_y = float((frame_number * 23) % max(height - 90, 1))
        return [
            DetectionResult("car", 0.94, base_x, base_y, 120.0, 75.0),
            DetectionResult("person", 0.89, base_x + 40.0, base_y + 15.0, 45.0, 90.0),
            DetectionResult("car", 0.42, base_x + 10.0, base_y + 5.0, 110.0, 70.0),
        ]
