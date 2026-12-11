import subprocess

from collector_server.shared.ffmpeg import _binary
from collector_server.shared.frame_grab import grab_frame
from tests.tagging.support import requires_ffmpeg


def _picture_size(path) -> str:
    return subprocess.run(
        [_binary("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


@requires_ffmpeg
def test_a_frame_is_written_as_a_jpeg_scaled_to_the_width(tmp_path):
    clip = tmp_path / "clip.mp4"
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=3:size=1280x720:rate=10", str(clip)], check=True)
    target = tmp_path / "frames" / "frame.jpg"
    assert grab_frame(str(clip), "1", str(target), width=320) is True
    assert target.read_bytes()[:3] == b"\xff\xd8\xff"  # a JPEG file
    assert _picture_size(target) == "320x180"  # height kept in proportion


@requires_ffmpeg
def test_a_still_image_is_written_with_no_seek(tmp_path):
    still = tmp_path / "still.jpg"
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x480:rate=1", "-frames:v", "1", str(still)], check=True)
    target = tmp_path / "frame.jpg"
    assert grab_frame(str(still), None, str(target), width=320) is True  # None: no -ss, so ffmpeg reads the picture itself
    assert _picture_size(target) == "320x240"


@requires_ffmpeg
def test_a_source_that_cannot_be_read_gives_no_frame(tmp_path):
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video")
    target = tmp_path / "frame.jpg"
    assert grab_frame(str(broken), "0", str(target), width=320) is False
    assert not target.exists()
