"""Object detector wrapper supporting real YOLO-World inference with a fast fallback."""

from __future__ import annotations

import io
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

logger = logging.getLogger("inference_grpc")

HYGIENE_LABELS = {"Bare Hand", "Glove"}
YOLO_WORLD_PROMPTS = ["bare hand", "black glove", "clear plastic glove", "hand wearing glove"]
GLOVE_CONFIDENT_THRESHOLD = 0.65
MIN_DETECTION_CONFIDENCE = 0.25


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
    """Runs YOLO-World (`yolov8s-worldv2.pt`) on CPU or a deterministic fallback for CI tests."""

    def __init__(
        self,
        model_weights: str | None = None,
        allowed_labels: set[str] | None = None,
    ) -> None:
        self._model = None
        self._allowed_labels = allowed_labels if allowed_labels is not None else HYGIENE_LABELS
        self.model_name = "sightqa-gloves-fallback-v1"

        weights_path = model_weights or os.getenv("MODEL_PATH", "yolov8s-worldv2.pt")
        backend = os.getenv("DETECTOR_BACKEND", "auto").lower()
        if backend == "fallback":
            logger.info("DETECTOR_BACKEND=fallback; using lightweight fallback detector")
            return

        try:
            from ultralytics import YOLOWorld  # type: ignore[import-not-found]

            model = YOLOWorld(weights_path)
            model.set_classes(YOLO_WORLD_PROMPTS)
            self._model = model
            self.model_name = f"yolo-world:{Path(weights_path).name}"
            logger.info("Loaded real YOLO-World model: %s", weights_path)
        except Exception as exc:
            logger.warning("YOLO-World unavailable (%s); using lightweight fallback detector", exc)

    def detect(self, image_bytes: bytes, frame_number: int = 1) -> list[DetectionResult]:
        """Run object detection on raw JPEG/PNG bytes and return calibrated gloves/bare-hand boxes."""
        with Image.open(io.BytesIO(image_bytes)) as img:
            width, height = img.size
            if self._model is not None:
                return self._run_yolo(img.convert("RGB"))
            return self._run_fallback(width=width, height=height, frame_number=frame_number)

    def _run_yolo(self, img: Image.Image) -> list[DetectionResult]:
        """Run YOLO-World inference and map detections to calibrated `Glove` / `Bare Hand` classes."""
        results = self._model.predict(
            img,
            conf=MIN_DETECTION_CONFIDENCE,
            device="cpu",
            verbose=False,
        )
        detections: list[DetectionResult] = []
        for res in results:
            names = res.names
            for box in res.boxes:
                cls_id = int(box.cls[0].item())
                raw_label = str(names[cls_id]).lower()
                conf = float(box.conf[0].item())

                if raw_label == "bare hand" or conf < GLOVE_CONFIDENT_THRESHOLD:
                    label = "Bare Hand"
                else:
                    label = "Glove"

                if label not in self._allowed_labels:
                    continue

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
