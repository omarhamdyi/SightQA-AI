"""End-to-end tests for the VisionInference gRPC server and client."""

from __future__ import annotations

from io import BytesIO

import grpc
import pytest
from PIL import Image

from visionflow.inference_grpc.client import InferenceClient
from visionflow.inference_grpc.server import create_grpc_server


def test_grpc_detect_frame_roundtrip() -> None:
    server, port = create_grpc_server("[::]:0", max_workers=2)
    server.start()
    try:
        buf = BytesIO()
        Image.new("RGB", (640, 480), color=(40, 80, 120)).save(buf, format="JPEG")

        with InferenceClient(target=f"localhost:{port}") as client:
            model_name, detections = client.detect_frame_bytes(
                job_id="vf-101",
                frame_number=1,
                image_bytes=buf.getvalue(),
            )
            assert model_name
            assert len(detections) >= 1
            assert all(0.0 <= d.confidence <= 1.0 for d in detections)

            with pytest.raises(grpc.RpcError) as exc_info:
                client.detect_frame_bytes(job_id="vf-101", frame_number=2, image_bytes=b"")
            assert exc_info.value.code() == grpc.StatusCode.INVALID_ARGUMENT
    finally:
        server.stop(grace=0)
