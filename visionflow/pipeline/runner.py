"""End-to-end VisionFlow video processing pipeline runner."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

from visionflow.db.models import Detection, Job
from visionflow.db.session import SessionLocal
from visionflow.inference_grpc.client import InferenceClient
from visionflow.inference_grpc.detector import DetectionResult, VisionDetector
from visionflow.pipeline.postprocessor import apply_nms, compute_confidence_stats, summarize_traffic_counts
from visionflow.pipeline.preprocessor import extract_frames, preprocess_frames_parallel
from visionflow.utils.storage_manager import StorageManager

logger = logging.getLogger("worker")

DEFAULT_STORAGE_DIR = Path("storage")


def _detect_frames(
    *,
    job_id: int,
    frame_paths: list[Path],
    grpc_target: str | None = None,
) -> list[tuple[int, list[DetectionResult]]]:
    """Send frames to gRPC VisionInference, falling back to local VisionDetector if offline."""
    target = grpc_target or os.getenv("INFERENCE_GRPC_TARGET", "inference-grpc:50051")
    results: list[tuple[int, list[DetectionResult]]] = []

    try:
        with InferenceClient(target=target, timeout=15.0) as client:
            for idx, frame_path in enumerate(frame_paths, start=1):
                _, raw_dets = client.detect_frame_file(
                    job_id=f"vf-{job_id}",
                    frame_number=idx,
                    frame_path=frame_path,
                )
                results.append((idx, apply_nms(raw_dets)))
        return results
    except Exception as exc:
        logger.warning("gRPC inference at %s unavailable (%s); falling back to local detector", target, exc)

    local_detector = VisionDetector()
    for idx, frame_path in enumerate(frame_paths, start=1):
        raw_dets = local_detector.detect(frame_path.read_bytes(), frame_number=idx)
        results.append((idx, apply_nms(raw_dets)))
    return results


def run_job_pipeline(job_id: int, storage_dir: Path = DEFAULT_STORAGE_DIR) -> None:
    """Execute the full pipeline for a Job: FFmpeg -> MP -> gRPC -> Post -> DB + Reports."""
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        if job is None:
            logger.warning("Pipeline skipped: job id=%s not found", job_id)
            return

        job.status = "processing"
        db.commit()
        video_path = Path(job.video_source)

        try:
            with tempfile.TemporaryDirectory(prefix=f"vf_job_{job_id}_") as tmp_dir:
                tmp_path = Path(tmp_dir)
                raw_frames = extract_frames(video_path, tmp_path / "raw", fps=1.0)
                if not raw_frames:
                    raise RuntimeError(f"No frames extracted from {video_path}")

                prepped_frames, _ = preprocess_frames_parallel(raw_frames, tmp_path / "prepped")
                frame_detections = _detect_frames(job_id=job_id, frame_paths=prepped_frames)

            all_dets: list[DetectionResult] = []
            report_records: list[dict[str, object]] = []

            for frame_no, dets in frame_detections:
                for d in dets:
                    all_dets.append(d)
                    db.add(
                        Detection(
                            job_id=job_id,
                            frame_number=frame_no,
                            label=d.label,
                            confidence=d.confidence,
                            bbox_x=d.bbox_x,
                            bbox_y=d.bbox_y,
                            bbox_w=d.bbox_w,
                            bbox_h=d.bbox_h,
                        )
                    )
                    report_records.append(
                        {
                            "job_id": f"vf-{job_id}",
                            "frame": frame_no,
                            "detection": {
                                "label": d.label,
                                "confidence": d.confidence,
                                "bbox": {"x": d.bbox_x, "y": d.bbox_y, "w": d.bbox_w, "h": d.bbox_h},
                            },
                        }
                    )

            stats = compute_confidence_stats(all_dets)
            counts = summarize_traffic_counts(all_dets)
            storage = StorageManager(storage_dir)
            storage.save_json_report(
                f"job_{job_id}",
                {
                    "job_id": job_id,
                    "title": job.title,
                    "summary": counts,
                    "confidence_stats": stats.__dict__,
                    "detections": report_records,
                },
            )
            if report_records:
                storage.save_csv_report(f"job_{job_id}", report_records)

            job.status = "completed"
            db.commit()
            logger.info("Completed job id=%s summary=%s", job_id, counts)
        except Exception as exc:
            logger.error("Pipeline failed for job id=%s: %s", job_id, exc)
            job.status = "failed"
            db.commit()
