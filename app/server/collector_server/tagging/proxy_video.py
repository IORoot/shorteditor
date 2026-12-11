from __future__ import annotations

from dataclasses import dataclass

from collector_server.shared.ffmpeg import FfmpegError, FfmpegRunner

from .video_input import VideoUnreadable, video_duration


@dataclass(frozen=True)
class ProxyQuality:
    """How small a proxy video is made. All are H.264 in MP4 without sound; the CRF is high because a proxy only needs to show what is in the picture."""

    name: str
    max_height: int  # pixels; a video shorter than this is not made taller
    fps: int
    crf: int


# The proxy qualities the user chooses between. Low is the default: the smallest file, the cheapest request.
PROXY_QUALITIES: dict[str, ProxyQuality] = {
    quality.name: quality
    for quality in (ProxyQuality("low", 240, 4, 32), ProxyQuality("medium", 360, 6, 30), ProxyQuality("high", 480, 8, 28))
}
DEFAULT_PROXY_QUALITY = "low"


def proxy_settings(quality: ProxyQuality) -> dict[str, object]:
    """The proxy's input settings for a tagging stamp. It holds the numbers too, so changing a preset later counts as different settings."""
    return {"kind": "video", "mode": "proxy", "quality": quality.name, "maxHeight": quality.max_height, "fps": quality.fps}


def build_proxy(ffmpeg: FfmpegRunner, source: str, target: str, quality: ProxyQuality) -> None:
    """Write a low-resolution copy of the whole video to target (an MP4, whatever the name). The source is only read.
    Raises VideoUnreadable (or its subclasses VideoHasNoPicture and VideoHasNoLength) when there is no picture to make it from."""
    video_duration(ffmpeg, source)  # fails first, with a reason the user can read, for a file with no picture or no length
    # Width follows the shape and is made even (-2); the height is never raised above the source's and is kept even for yuv420p.
    scale = f"scale=-2:'trunc(min(ih,{quality.max_height})/2)*2',fps={quality.fps}"
    try:
        ffmpeg.run([
            "-i", f"file:{source}", "-map", "0:v:0", "-an", "-vf", scale, "-c:v", "libx264", "-preset", "veryfast", "-crf", str(quality.crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", target,
        ])
    except (FfmpegError, OSError) as error:
        raise VideoUnreadable(source) from error
