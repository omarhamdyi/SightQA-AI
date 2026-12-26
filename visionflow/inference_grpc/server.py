"""gRPC server exposing the VisionInference service on port 50051."""

from __future__ import annotations

import logging
import os
from concurrent import futures

import grpc

from visionflow.core.logging import setup_logging
from visionflow.inference_grpc.detector import VisionDetector
from visionflow.inference_grpc.generated import vision_pb2, vision_pb2_grpc

logger = logging.getLogger("inference_grpc")


class VisionInferenceServicer(vision_pb2_grpc.VisionInferenceServicer):
    """Implements the DetectFrame unary RPC."""

    def __init__(self, detector: VisionDetector | None = None) -> None:
        self._detector = detector or VisionDetector()

    def DetectFrame(
        self,
        request: vision_pb2.FrameRequest,
        context: grpc.ServicerContext,
    ) -> vision_pb2.FrameResponse:
        if not request.image_bytes:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "image_bytes must not be empty")

        try:
            detections = self._detector.detect(
                request.image_bytes,
                frame_number=request.frame_number,
            )
        except Exception as exc:
            logger.error("Inference failed for job_id=%s frame=%s: %s", request.job_id, request.frame_number, exc)
            context.abort(grpc.StatusCode.INTERNAL, f"Inference error: {exc}")

        proto_boxes = [
            vision_pb2.DetectionBox(
                label=d.label,
                confidence=d.confidence,
                bbox_x=d.bbox_x,
                bbox_y=d.bbox_y,
                bbox_w=d.bbox_w,
                bbox_h=d.bbox_h,
            )
            for d in detections
        ]
        logger.info(
            "Detected %d objects for job_id=%s frame=%d (%s)",
            len(proto_boxes),
            request.job_id,
            request.frame_number,
            self._detector.model_name,
        )
        return vision_pb2.FrameResponse(
            job_id=request.job_id,
            frame_number=request.frame_number,
            detections=proto_boxes,
            model_name=self._detector.model_name,
        )


def create_grpc_server(
    address: str = "[::]:50051",
    max_workers: int = 4,
    detector: VisionDetector | None = None,
) -> tuple[grpc.Server, int]:
    """Create, configure, and bind a gRPC server; returns (server, bound_port)."""
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=max_workers))
    vision_pb2_grpc.add_VisionInferenceServicer_to_server(
        VisionInferenceServicer(detector=detector),
        server,
    )
    bound_port = server.add_insecure_port(address)
    return server, bound_port


def serve() -> None:
    """Start the gRPC inference server and block until termination."""
    setup_logging()
    port = os.getenv("GRPC_PORT", "50051")
    server, bound_port = create_grpc_server(f"[::]:{port}")
    server.start()
    logger.info("VisionInference gRPC server listening on port %d", bound_port)
    server.wait_for_termination()


if __name__ == "__main__":
    serve()
