"""Async Vision Worker: RTSP live sampling, RabbitMQ clip jobs, gRPC inference, and cooldowns."""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from sightqa.core.config import settings
from sightqa.core.logging import setup_logging
from sightqa.db.models import Camera, Detection, Job, Violation
from sightqa.db.session import SessionLocal
from sightqa.inference_grpc.client import InferenceClient
from sightqa.infra.rabbitmq import VIDEO_JOBS_QUEUE, RabbitMQBroker
from sightqa.infra.redis_client import InMemoryRedisStore, RedisStore
from sightqa.worker.rule_engine import annotate_and_save_snapshot, evaluate_gloves_rule

logger = logging.getLogger("worker")

UPLOAD_CAMERA_RTSP_URL = "upload://local"


class VisionWorker:
    """Orchestrates RTSP frame sampling, clip analysis, gRPC inference, and violation persistence."""

    def __init__(
        self,
        *,
        db_factory: Callable[[], Session],
        inference_client: Any,
        redis_store: RedisStore | InMemoryRedisStore,
        storage_dir: Path | str = "storage",
        cooldown_seconds: int = 120,
        conf_threshold: float = 0.45,
    ) -> None:
        self._db_factory = db_factory
        self._inference = inference_client
        self._redis = redis_store
        self._storage_dir = Path(storage_dir)
        self._cooldown_seconds = cooldown_seconds
        self._conf_threshold = conf_threshold

    @staticmethod
    def _get_or_create_upload_camera(db: Session, *, organization_id: int | None = None) -> Camera:
        """Return the virtual camera used for on-demand `.mp4` clip uploads, scoped per org."""
        stmt = select(Camera).where(Camera.rtsp_url == UPLOAD_CAMERA_RTSP_URL)
        if organization_id is not None:
            stmt = stmt.where(Camera.organization_id == organization_id)
        else:
            stmt = stmt.where(Camera.organization_id.is_(None))
        existing = db.scalar(stmt)
        if existing is not None:
            return existing
        cam = Camera(
            organization_id=organization_id,
            name="On-Demand Clip Uploads",
            branch_name="Uploaded Clips",
            rtsp_url=UPLOAD_CAMERA_RTSP_URL,
            rules_enabled=["no_gloves"],
            is_active=False,
            shadow_mode=True,
        )
        db.add(cam)
        db.commit()
        db.refresh(cam)
        return cam

    def process_frame(
        self,
        *,
        camera_id: int,
        frame_bytes: bytes,
        frame_number: int,
        job_id: int | None = None,
        allow_inactive: bool = False,
        use_cooldown: bool = True,
        save_detections: bool = False,
        create_violation: bool = True,
    ) -> Violation | None:
        """Run gRPC gloves detection, apply cooldown, save snapshot, and record violation."""
        db = self._db_factory()
        try:
            camera = db.get(Camera, camera_id)
            if camera is None or (not allow_inactive and not camera.is_active):
                return None

            _, detections = self._inference.detect_frame_bytes(
                job_id=str(job_id or f"cam-{camera_id}"),
                frame_number=frame_number,
                image_bytes=frame_bytes,
            )

            if save_detections and job_id is not None and detections:
                for det in detections:
                    db.add(
                        Detection(
                            job_id=job_id,
                            frame_number=frame_number,
                            label=det.label,
                            confidence=round(float(det.confidence), 4),
                            bbox_x=det.bbox_x,
                            bbox_y=det.bbox_y,
                            bbox_w=det.bbox_w,
                            bbox_h=det.bbox_h,
                        )
                    )
                db.commit()

            if not create_violation:
                return None

            violation_det = evaluate_gloves_rule(
                detections,
                list(camera.rules_enabled or []),
                conf_threshold=self._conf_threshold,
            )
            if violation_det is None:
                return None

            if use_cooldown:
                acquired = self._redis.acquire_cooldown(
                    camera.id,
                    "no_gloves",
                    ttl_seconds=self._cooldown_seconds,
                )
                if not acquired:
                    logger.info("Cooldown active for camera_id=%s rule=no_gloves; skipping", camera.id)
                    return None

            ts_ms = int(time.time() * 1000)
            snapshot_path = (
                self._storage_dir
                / "snapshots"
                / f"cam_{camera.id}_f{frame_number}_{ts_ms}.jpg"
            )
            annotate_and_save_snapshot(frame_bytes, detections, snapshot_path)

            violation = Violation(
                camera_id=camera.id,
                job_id=job_id,
                rule_type="no_gloves",
                label="Bare Hand",
                confidence=round(float(violation_det.confidence), 4),
                severity="high",
                snapshot_path=str(snapshot_path),
                status="pending_review",
            )
            db.add(violation)
            db.commit()
            db.refresh(violation)
            self._redis.delete_prefix("violations:")
            logger.info(
                "Recorded violation id=%s camera_id=%s conf=%.2f snapshot=%s",
                violation.id,
                camera.id,
                violation.confidence,
                snapshot_path,
            )
            return violation
        finally:
            db.close()

    def process_clip_job(self, job_id: int) -> int:
        """Extract 0.5 FPS frames from a recorded `.mp4` clip and evaluate gloves compliance."""
        db = self._db_factory()
        try:
            job = db.get(Job, job_id)
            if job is None:
                logger.warning("Clip job_id=%s not found", job_id)
                return 0
            if job.camera_id is None:
                org_id = job.owner.organization_id if job.owner is not None else None
                upload_cam = self._get_or_create_upload_camera(db, organization_id=org_id)
                job.camera_id = upload_cam.id
            job.status = "processing"
            db.commit()
            video_source = job.video_source
            camera_id = job.camera_id
        finally:
            db.close()

        violations_created = 0
        cooldown_frames = max(self._cooldown_seconds // 2, 1)
        last_violation_frame = -cooldown_frames
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                pattern = str(Path(tmpdir) / "frame_%05d.jpg")
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        video_source,
                        "-vf",
                        "fps=0.5,scale=1280:-2",
                        "-q:v",
                        "3",
                        pattern,
                    ],
                    check=True,
                    capture_output=True,
                    timeout=180,
                )
                for idx, frame_path in enumerate(sorted(Path(tmpdir).glob("frame_*.jpg")), start=1):
                    in_cooldown = (idx - last_violation_frame) < cooldown_frames
                    created = self.process_frame(
                        camera_id=camera_id,
                        frame_bytes=frame_path.read_bytes(),
                        frame_number=idx,
                        job_id=job_id,
                        allow_inactive=True,
                        use_cooldown=False,
                        save_detections=True,
                        create_violation=not in_cooldown,
                    )
                    if created is not None:
                        violations_created += 1
                        last_violation_frame = idx

            db = self._db_factory()
            try:
                job = db.get(Job, job_id)
                if job is not None:
                    job.status = "completed"
                    db.commit()
            finally:
                db.close()
        except Exception as exc:
            logger.exception("Clip job_id=%s failed: %s", job_id, exc)
            db = self._db_factory()
            try:
                job = db.get(Job, job_id)
                if job is not None:
                    job.status = "failed"
                    db.commit()
            finally:
                db.close()
            raise
        return violations_created

    @staticmethod
    def sample_rtsp_frame(rtsp_url: str, timeout_seconds: float = 8.0) -> bytes | None:
        """Capture a single JPEG frame from an RTSP stream using ffmpeg."""
        try:
            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-rtsp_transport",
                    "tcp",
                    "-i",
                    rtsp_url,
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=1280:-2",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "mjpeg",
                    "-",
                ],
                check=True,
                capture_output=True,
                timeout=timeout_seconds,
            )
            return proc.stdout if proc.stdout else None
        except Exception as exc:
            logger.warning("RTSP frame sample failed for url=%s: %s", rtsp_url, exc)
            return None

    def run_rtsp_monitor_once(self, frame_counter: int = 1) -> int:
        """Sample one frame from every active camera and evaluate gloves compliance."""
        db = self._db_factory()
        try:
            cameras = list(
                db.scalars(select(Camera).where(Camera.is_active.is_(True)).order_by(Camera.id.asc())).all()
            )
        finally:
            db.close()

        detected_count = 0
        for cam in cameras:
            frame_bytes = self.sample_rtsp_frame(cam.rtsp_url)
            if not frame_bytes:
                continue
            created = self.process_frame(
                camera_id=cam.id,
                frame_bytes=frame_bytes,
                frame_number=frame_counter,
            )
            if created is not None:
                detected_count += 1
        return detected_count


def main() -> None:
    """Run RabbitMQ clip consumer (`prefetch_count=1`) + RTSP 0.5 FPS monitor loop."""
    setup_logging()
    redis_store = RedisStore(settings.redis_url)
    inference_client = InferenceClient(target=settings.inference_grpc_target)
    worker = VisionWorker(
        db_factory=SessionLocal,
        inference_client=inference_client,
        redis_store=redis_store,
        storage_dir=settings.storage_dir,
        cooldown_seconds=settings.cooldown_seconds,
        conf_threshold=settings.gloves_confidence_threshold,
    )

    def _rtsp_loop() -> None:
        sample_interval = max(1, int(os.getenv("LIVE_SAMPLE_INTERVAL_SECONDS", "5")))
        frame_no = 1
        backoff = 2
        while True:
            try:
                worker.run_rtsp_monitor_once(frame_counter=frame_no)
                frame_no += 1
                backoff = 2
                time.sleep(sample_interval)
            except Exception as exc:
                logger.warning("RTSP monitor loop error (%s); retrying in %ss", exc, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)

    rtsp_thread = threading.Thread(target=_rtsp_loop, daemon=True)
    rtsp_thread.start()

    broker = RabbitMQBroker(settings.rabbitmq_url)
    backoff = 2
    while True:
        try:
            broker.consume(
                VIDEO_JOBS_QUEUE,
                lambda payload: worker.process_clip_job(int(payload["job_id"])),
                prefetch_count=1,
            )
        except Exception as exc:
            logger.warning("RabbitMQ consumer disconnected (%s); retrying in %ss", exc, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    main()
