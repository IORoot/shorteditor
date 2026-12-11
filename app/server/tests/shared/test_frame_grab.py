import subprocess

import pytest

from collector_server.shared.ffmpeg import _binary
from collector_server.shared.frame_grab import grab_frame, run_grab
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


@requires_ffmpeg
def test_a_frame_is_scaled_so_its_longest_side_is_the_limit_for_a_landscape_and_a_portrait(tmp_path):
    landscape, portrait = tmp_path / "landscape.jpg", tmp_path / "portrait.jpg"
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=3000x2000", "-frames:v", "1", str(landscape)], check=True)
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=2000x3000", "-frames:v", "1", str(portrait)], check=True)
    wide, tall = tmp_path / "wide.jpg", tmp_path / "tall.jpg"
    assert run_grab(str(landscape), None, str(wide), longest_edge=1600) is True
    assert run_grab(str(portrait), None, str(tall), longest_edge=1600) is True
    assert _picture_size(wide) == "1600x1066"
    assert _picture_size(tall) == "1066x1600"


@requires_ffmpeg
def test_a_picture_smaller_than_the_limit_is_not_enlarged(tmp_path):
    small = tmp_path / "small.jpg"
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x480", "-frames:v", "1", str(small)], check=True)
    target = tmp_path / "out.jpg"
    assert run_grab(str(small), None, str(target), longest_edge=1600) is True
    assert _picture_size(target) == "640x480"


def test_a_scale_needs_exactly_one_of_width_and_longest_edge(tmp_path):
    with pytest.raises(ValueError):
        run_grab("unused.mp4", None, str(tmp_path / "x.jpg"))
    with pytest.raises(ValueError):
        run_grab("unused.mp4", None, str(tmp_path / "x.jpg"), width=320, longest_edge=1600)
