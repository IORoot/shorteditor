import json
import subprocess
from pathlib import Path

import pytest

from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.worker import LocalWorker
from collector_server.tagging.proxy_video import DEFAULT_PROXY_QUALITY, PROXY_QUALITIES, build_proxy

from .support import requires_ffmpeg

pytestmark = requires_ffmpeg


def runner() -> FfmpegRunner:
    return FfmpegRunner(LocalWorker(), lambda line: None)


def make_source(path: Path, size: str = "640x360", seconds: int = 4) -> Path:
    """A real video with a moving picture and a sound track."""
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=25:d={seconds}", "-f", "lavfi", "-i", f"sine=d={seconds}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
        check=True,
    )
    return path


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def test_the_presets_are_low_medium_and_high_with_low_the_default():
    assert [(q.name, q.max_height, q.fps) for q in PROXY_QUALITIES.values()] == [("low", 240, 4), ("medium", 360, 6), ("high", 480, 8)]
    assert DEFAULT_PROXY_QUALITY == "low"


@pytest.mark.parametrize("name", ["low", "medium", "high"])
def test_a_proxy_is_a_small_silent_h264_mp4_of_the_chosen_height_with_an_even_width(tmp_path, name):
    source = make_source(tmp_path / "big.mov", size="1280x720")
    target = tmp_path / "proxy.mp4.tmp"
    quality = PROXY_QUALITIES[name]
    build_proxy(runner(), str(source), str(target), quality)
    info = probe(target)
    streams = info["streams"]
    assert [s["codec_type"] for s in streams] == ["video"]  # no audio stream
    video = streams[0]
    assert video["codec_name"] == "h264" and video["pix_fmt"] == "yuv420p"
    assert video["height"] == quality.max_height and video["width"] % 2 == 0 and video["width"] == round(quality.max_height * 16 / 9 / 2) * 2
    assert "mp4" in info["format"]["format_name"]
    assert target.stat().st_size < source.stat().st_size


@pytest.mark.parametrize("name", ["low", "medium", "high"])
def test_a_small_source_is_never_made_larger(tmp_path, name):
    source = make_source(tmp_path / "tiny.mp4", size="64x48")
    target = tmp_path / "proxy.mp4.tmp"
    build_proxy(runner(), str(source), str(target), PROXY_QUALITIES[name])
    video = probe(target)["streams"][0]
    assert (video["width"], video["height"]) == (64, 48)


def test_the_frame_rate_is_the_presets(tmp_path):
    source = make_source(tmp_path / "v.mp4")
    target = tmp_path / "proxy.mp4.tmp"
    build_proxy(runner(), str(source), str(target), PROXY_QUALITIES["medium"])
    assert probe(target)["streams"][0]["r_frame_rate"] == "6/1"
