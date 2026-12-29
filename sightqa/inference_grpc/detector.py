"""Object detector wrapper supporting Gemini Vision and local YOLO-World fallback."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import urllib.error
import urllib.request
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
        self._gemini_api_key = ""
        self._gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

        weights_path = model_weights or os.getenv("MODEL_PATH", "yolov8s-worldv2.pt")
        backend = os.getenv("DETECTOR_BACKEND", "auto").lower()
        if backend == "fallback":
            logger.info("DETECTOR_BACKEND=fallback; using lightweight fallback detector")
            return

        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        if gemini_key:
            self._gemini_api_key = gemini_key
            self.model_name = f"gemini:{self._gemini_model}"
            logger.info("Loaded Gemini Vision detector: %s", self._gemini_model)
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
            if self._gemini_api_key:
                return self._run_gemini(img.convert("RGB"))
            if self._model is not None:
                return self._run_yolo(img.convert("RGB"))
            return self._run_fallback(width=width, height=height, frame_number=frame_number)

    def _run_gemini(self, img: Image.Image) -> list[DetectionResult]:
        """Run Gemini Vision 2D object detection for Bare Hand vs Glove."""
        orig_w, orig_h = img.size
        send_img = img.copy()
        if send_img.width > 768:
            send_img.thumbnail((768, 768))

        buf = io.BytesIO()
        send_img.save(buf, format="JPEG", quality=80)
        b64_img = base64.b64encode(buf.getvalue()).decode("ascii")

        prompt = (
            "Detect ONLY actual human hands in this kitchen image (do NOT box bare forearms, "
            "sleeves, utensils, or food). For each visible hand, classify it as:\n"
            '- "Bare Hand": ONLY if the hand is bare skin with NO glove.\n'
            '- "Glove": if the hand is wearing ANY glove (black, blue, white, brown, clear plastic, latex, or nitrile).\n'
            "Return a JSON array of objects with keys: "
            '{"label": "Bare Hand" | "Glove", "confidence": float (0..1), "box_2d": [ymin, xmin, ymax, xmax]} '
            "where box_2d uses 0-1000 normalized coordinates. Return [] if no hands are clearly visible."
        )
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": "image/jpeg", "data": b64_img}},
                    ]
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.0,
            },
        }
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._gemini_model}:generateContent"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._gemini_api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_detail = exc.read().decode("utf-8", errors="ignore")[:300]
            logger.warning("Gemini API HTTP %s: %s", exc.code, err_detail)
            return []
        except Exception as exc:
            logger.warning("Gemini API request failed: %s", exc)
            return []

        try:
            text = body["candidates"][0]["content"]["parts"][0]["text"]
            items = json.loads(text)
            if not isinstance(items, list):
                return []
        except Exception as exc:
            logger.warning("Gemini API response parse error: %s", exc)
            return []

        detections: list[DetectionResult] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).strip()
            if label not in self._allowed_labels:
                continue
            box = item.get("box_2d")
            if not isinstance(box, list) or len(box) != 4:
                continue
            try:
                ymin, xmin, ymax, xmax = [max(0.0, min(1000.0, float(v))) for v in box]
                conf = max(0.0, min(1.0, float(item.get("confidence", 0.9))))
            except (TypeError, ValueError):
                continue
            if ymax <= ymin or xmax <= xmin:
                continue
            x1 = (xmin / 1000.0) * orig_w
            y1 = (ymin / 1000.0) * orig_h
            x2 = (xmax / 1000.0) * orig_w
            y2 = (ymax / 1000.0) * orig_h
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
        logger.info("Gemini detections -> %s", [(d.label, d.confidence) for d in detections])
        return detections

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
        logger.info("YOLO detections -> %s", [(d.label, d.confidence) for d in detections])
        return detections

    def _run_fallback(self, *, width: int, height: int, frame_number: int) -> list[DetectionResult]:
        """Deterministic lightweight gloves detections for CI/unit tests without PyTorch."""
        base_x = float((frame_number * 37) % max(width - 120, 1))
        base_y = float((frame_number * 23) % max(height - 90, 1))
        return [
            DetectionResult("Bare Hand", 0.78, base_x, base_y, 85.0, 70.0),
            DetectionResult("Glove", 0.91, base_x + 110.0, base_y + 15.0, 80.0, 65.0),
        ]
