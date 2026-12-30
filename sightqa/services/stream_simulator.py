"""Testing utility: publishes local/sample MP4 videos to MediaMTX as live RTSP streams."""

from __future__ import annotations

import os
import re
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STREAM_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{2,40}$")
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv"}


@dataclass
class SimulatedStream:
    """Represents an active ffmpeg-backed RTSP test stream."""

    stream_name: str
    rtsp_url: str
    hls_url: str
    source_label: str
    source_path: Path
    created_at: str
    process: Any
    organization_id: int | None = None

    def to_dict(self) -> dict[str, str]:
        """Serialize stream metadata for API responses."""
        return {
            "stream_name": self.stream_name,
            "rtsp_url": self.rtsp_url,
            "hls_url": self.hls_url,
            "source_label": self.source_label,
            "status": "live",
            "created_at": self.created_at,
        }


class StreamSimulatorManager:
    """Manages ffmpeg subprocesses streaming looping video files into MediaMTX."""

    def __init__(
        self,
        *,
        rtsp_base: str | None = None,
        samples_dir: Path | None = None,
        uploads_dir: Path | None = None,
        popen_factory: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self._rtsp_base = (rtsp_base or os.getenv("MEDIAMTX_RTSP_BASE", "rtsp://mediamtx:8554")).rstrip("/")
        self._samples_dir = samples_dir or Path("samples")
        self._uploads_dir = uploads_dir or Path("uploads")
        self._popen = popen_factory
        self._streams: dict[str, SimulatedStream] = {}

    @property
    def samples_dir(self) -> Path:
        return self._samples_dir

    @property
    def uploads_dir(self) -> Path:
        return self._uploads_dir

    def list_samples(self) -> list[str]:
        """Return sorted video filenames available in the samples directory."""
        if not self._samples_dir.is_dir():
            return []
        return sorted(
            p.name
            for p in self._samples_dir.iterdir()
            if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
        )

    def _prune_dead(self) -> None:
        dead = [name for name, item in self._streams.items() if item.process.poll() is not None]
        for name in dead:
            self._streams.pop(name, None)

    def start_stream(
        self,
        *,
        stream_name: str | None,
        video_path: Path,
        source_label: str,
        organization_id: int | None = None,
    ) -> dict[str, str]:
        """Start (or replace) a looping RTSP stream on MediaMTX."""
        self._prune_dead()
        if stream_name and stream_name.strip():
            clean_name = stream_name.strip()
            if not STREAM_NAME_RE.match(clean_name):
                raise ValueError("Stream name must be 2-40 characters (letters, digits, '_' or '-')")
        else:
            clean_name = f"sim_{uuid.uuid4().hex[:6]}"

        if clean_name in self._streams:
            self.stop_stream(clean_name)

        rtsp_url = f"{self._rtsp_base}/{clean_name}"
        hls_url = f"/live/{clean_name}/index.m3u8"
        cmd = [
            "ffmpeg",
            "-re",
            "-fflags",
            "+genpts",
            "-stream_loop",
            "-1",
            "-i",
            str(video_path),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-profile:v",
            "baseline",
            "-pix_fmt",
            "yuv420p",
            "-g",
            "25",
            "-keyint_min",
            "25",
            "-sc_threshold",
            "0",
            "-b:v",
            "1500k",
            "-an",
            "-f",
            "rtsp",
            "-rtsp_transport",
            "tcp",
            rtsp_url,
        ]
        proc = self._popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        entry = SimulatedStream(
            stream_name=clean_name,
            rtsp_url=rtsp_url,
            hls_url=hls_url,
            source_label=source_label,
            source_path=video_path,
            created_at=datetime.now(timezone.utc).isoformat(),
            process=proc,
            organization_id=organization_id,
        )
        self._streams[clean_name] = entry
        return entry.to_dict()

    def list_streams(self, *, organization_id: int | None = None) -> list[dict[str, str]]:
        """List currently active simulated streams scoped to organization_id when provided."""
        self._prune_dead()
        return [
            item.to_dict()
            for item in self._streams.values()
            if organization_id is None or item.organization_id == organization_id
        ]

    def stop_stream(self, stream_name: str, *, organization_id: int | None = None) -> bool:
        """Stop an active simulated stream by name (scoped by organization_id when provided)."""
        item = self._streams.get(stream_name)
        if item is None:
            return False
        if organization_id is not None and item.organization_id != organization_id:
            return False
        self._streams.pop(stream_name, None)
        proc = item.process
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
        return True

    def stop_all(self) -> None:
        """Terminate all running simulator processes cleanly."""
        for name in list(self._streams.keys()):
            self.stop_stream(name)


stream_simulator = StreamSimulatorManager()
