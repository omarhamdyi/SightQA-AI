"""Video pre-processing using FFmpeg/ffprobe and parallel Multiprocessing frame prep."""

from __future__ import annotations

import json
import logging
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

logger = logging.getLogger("worker")


@dataclass
class VideoInfo:
    """Metadata extracted from a video stream via ffprobe."""

    codec: str
    width: int
    height: int
    fps: float
    duration: float


def parse_ffprobe_output(raw_json: str) -> VideoInfo:
    """Parse ffprobe JSON output into a structured VideoInfo object."""
    data = json.loads(raw_json)
    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        raise ValueError("No video stream found in ffprobe output.")

    fps_raw = video_stream.get("r_frame_rate", "0/1")
    num, _, den = fps_raw.partition("/")
    fps = float(num) / float(den) if den and float(den) != 0 else float(num or 0)

    duration = float(data.get("format", {}).get("duration") or video_stream.get("duration") or 0.0)
    return VideoInfo(
        codec=str(video_stream.get("codec_name", "unknown")),
        width=int(video_stream.get("width", 0)),
        height=int(video_stream.get("height", 0)),
        fps=round(fps, 2),
        duration=round(duration, 2),
    )


def probe_video(video_path: Path) -> VideoInfo:
    """Inspect a video file using ffprobe and return its stream metadata."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return parse_ffprobe_output(result.stdout)


def extract_frames(video_path: Path, output_dir: Path, fps: float = 1.0) -> list[Path]:
    """Extract numbered JPEG frames from a video at the target FPS using FFmpeg."""
    output_dir.mkdir(parents=True, exist_ok=True)
    output_pattern = output_dir / "frame_%03d.jpg"
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vf",
        f"fps={fps}",
        str(output_pattern),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    frames = sorted(output_dir.glob("frame_*.jpg"))
    logger.info("Extracted %d frames at %.1f FPS from %s", len(frames), fps, video_path.name)
    return frames


def capture_rtsp_clip(rtsp_url: str, output_path: Path, duration_seconds: int = 10) -> Path:
    """Capture a fixed-duration MP4 clip from an RTSP stream using FFmpeg."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-rtsp_transport",
        "tcp",
        "-i",
        rtsp_url,
        "-t",
        str(duration_seconds),
        "-c",
        "copy",
        str(output_path),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    logger.info("Captured %ds RTSP clip -> %s", duration_seconds, output_path)
    return output_path


def _resize_single_frame(args: tuple[Path, Path, tuple[int, int], bool]) -> Path:
    """Resize (and optionally grayscale) one frame image. Top-level for multiprocessing."""
    src_path, dst_dir, target_size, grayscale = args
    dst_path = dst_dir / src_path.name
    with Image.open(src_path) as img:
        processed = img.resize(target_size)
        if grayscale:
            processed = processed.convert("L")
        processed.save(dst_path, format="JPEG", quality=90)
    return dst_path


def preprocess_frames_sequential(
    frame_paths: list[Path],
    output_dir: Path,
    size: tuple[int, int] = (640, 480),
    grayscale: bool = False,
) -> tuple[list[Path], float]:
    """Resize frames sequentially in a single process (baseline for benchmarking)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    results = [_resize_single_frame((p, output_dir, size, grayscale)) for p in frame_paths]
    elapsed = time.perf_counter() - start
    return results, elapsed


def preprocess_frames_parallel(
    frame_paths: list[Path],
    output_dir: Path,
    size: tuple[int, int] = (640, 480),
    grayscale: bool = False,
    max_workers: int | None = None,
) -> tuple[list[Path], float]:
    """Resize frames in parallel across CPU cores using ProcessPoolExecutor."""
    output_dir.mkdir(parents=True, exist_ok=True)
    tasks = [(p, output_dir, size, grayscale) for p in frame_paths]
    start = time.perf_counter()
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        results = list(executor.map(_resize_single_frame, tasks))
    elapsed = time.perf_counter() - start
    logger.info("Pre-processed %d frames in parallel in %.3fs", len(results), elapsed)
    return results, elapsed
