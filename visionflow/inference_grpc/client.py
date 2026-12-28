"""gRPC client for calling VisionFlow's VisionInference service."""

from __future__ import annotations

from pathlib import Path
from typing import Self

import grpc

from visionflow.inference_grpc.detector import DetectionResult
from visionflow.inference_grpc.generated import vision_pb2, vision_pb2_grpc


class InferenceClient:
    """Context-managed gRPC client for sending frames to VisionInference."""

    def __init__(self, target: str = "localhost:50051", timeout: float = 10.0) -> None:
        self._target = target
        self._timeout = timeout
        self._channel = grpc.insecure_channel(
            target,
            options=[("grpc.enable_http_proxy", 0)],
        )
        self._stub = vision_pb2_grpc.VisionInferenceStub(self._channel)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying gRPC channel."""
        self._channel.close()

    def detect_frame_bytes(
        self,
        *,
        job_id: str,
        frame_number: int,
        image_bytes: bytes,
    ) -> tuple[str, list[DetectionResult]]:
        """Send raw image bytes over gRPC and return (model_name, detections)."""
        request = vision_pb2.FrameRequest(
            job_id=job_id,
            frame_number=frame_number,
            image_bytes=image_bytes,
        )
        response = self._stub.DetectFrame(request, timeout=self._timeout)
        detections = [
            DetectionResult(
                label=box.label,
                confidence=round(box.confidence, 4),
                bbox_x=box.bbox_x,
                bbox_y=box.bbox_y,
                bbox_w=box.bbox_w,
                bbox_h=box.bbox_h,
            )
            for box in response.detections
        ]
        return response.model_name, detections

    def detect_frame_file(
        self,
        *,
        job_id: str,
        frame_number: int,
        frame_path: Path,
    ) -> tuple[str, list[DetectionResult]]:
        """Read a frame image from disk and send it to the gRPC inference service."""
        return self.detect_frame_bytes(
            job_id=job_id,
            frame_number=frame_number,
            image_bytes=frame_path.read_bytes(),
        )
