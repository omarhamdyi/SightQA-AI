"""Unit tests for FFmpeg metadata parsing and parallel frame pre-processing."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from visionflow.pipeline.preprocessor import (
    parse_ffprobe_output,
    preprocess_frames_parallel,
    preprocess_frames_sequential,
)


def test_parse_ffprobe_output() -> None:
    sample_json = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1920,
                    "height": 1080,
                    "r_frame_rate": "30000/1001",
                }
            ],
            "format": {"duration": "12.50"},
        }
    )
    info = parse_ffprobe_output(sample_json)
    assert info.codec == "h264"
    assert info.width == 1920
    assert info.height == 1080
    assert info.fps == 29.97
    assert info.duration == 12.5


def test_preprocess_frames_parallel_and_sequential(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    frame_paths: list[Path] = []

    for idx in range(1, 7):
        p = raw_dir / f"frame_{idx:03d}.jpg"
        Image.new("RGB", (1280, 720), color=(idx * 30, 100, 150)).save(p, format="JPEG")
        frame_paths.append(p)

    seq_out, _ = preprocess_frames_sequential(frame_paths, tmp_path / "seq", size=(640, 480))
    par_out, _ = preprocess_frames_parallel(
        frame_paths, tmp_path / "par", size=(640, 480), grayscale=True, max_workers=2
    )

    assert len(seq_out) == 6
    assert len(par_out) == 6
    with Image.open(par_out[0]) as img:
        assert img.size == (640, 480)
        assert img.mode == "L"
