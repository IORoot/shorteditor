import os
import tempfile

import pytest

from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.worker import LocalWorker
from collector_server.tagging.video_input import VideoUnreadable, frame_urls, single_frame_time, spread_frame_times

from .support import brightness_of, make_ramp_video, requires_ffmpeg

FFMPEG = FfmpegRunner(LocalWorker(), lambda line: None)


@pytest.mark.parametrize("count", [2, 6, 16])
def test_spread_frames_are_taken_at_the_middles_of_equal_segments(count):
    times = spread_frame_times(60.0, count)
    assert len(times) == count
    assert times == pytest.approx([(i + 0.5) / count * 60.0 for i in range(count)])
    assert 0 < times[0] and times[-1] < 60.0  # never the very first or last instant


def test_two_frames_of_a_ten_second_video_are_at_two_and_a_half_and_seven_and_a_half_seconds():
    assert spread_frame_times(10.0, 2) == pytest.approx([2.5, 7.5])


def test_a_very_short_video_still_gets_every_frame_inside_it():
    times = spread_frame_times(0.04, 16)
    assert len(times) == 16 and all(0 < t < 0.04 for t in times) and times == sorted(times)


@pytest.mark.parametrize("position, expected", [(0, 0.0), (50, 5.0), (25, 2.5)])
def test_a_single_frame_is_taken_that_far_through_the_video(position, expected):
    assert single_frame_time(10.0, position) == pytest.approx(expected)


def test_a_single_frame_at_the_very_end_is_taken_just_inside_the_video():
    assert 9.8 < single_frame_time(10.0, 100) < 10.0
    assert 0 <= single_frame_time(0.02, 100) < 0.02


@requires_ffmpeg
def test_spread_frames_come_from_across_the_video_in_time_order(tmp_path):
    video = make_ramp_video(tmp_path / "ramp.mp4")
    urls = frame_urls(FFMPEG, str(video), spread_frame_times(10.0, 6), 1024)
    levels = [brightness_of(url, tmp_path) for url in urls]
    assert len(levels) == 6
    assert levels == sorted(levels) and len(set(levels)) == 6
    assert levels[0] < 60 and levels[-1] > 190


@requires_ffmpeg
@pytest.mark.parametrize("position, low, high", [(0, 0, 50), (50, 100, 165), (100, 200, 255)])
def test_a_single_frame_is_taken_at_the_position(tmp_path, position, low, high):
    video = make_ramp_video(tmp_path / "ramp.mp4")
    (url,) = frame_urls(FFMPEG, str(video), [single_frame_time(10.0, position)], 1024)
    assert low <= brightness_of(url, tmp_path) <= high


@requires_ffmpeg
def test_frames_are_resized_with_the_max_edge_and_never_upscaled(tmp_path):
    video = make_ramp_video(tmp_path / "ramp.mp4", seconds=2, size="320x240")
    (big,) = frame_urls(FFMPEG, str(video), [1.0], 1024)
    (small,) = frame_urls(FFMPEG, str(video), [1.0], 256)
    assert len(small) < len(big)  # 256 pixels wide instead of 320: smaller picture, not an upscaled one
    import base64

    out = tmp_path / "f.jpg"
    out.write_bytes(base64.b64decode(small.split(",", 1)[1]))
    info = FFMPEG.video_info(str(out))
    assert (info["width"], info["height"]) == (256, 192)
    out.write_bytes(base64.b64decode(big.split(",", 1)[1]))
    assert FFMPEG.video_info(str(out))["width"] == 320


@requires_ffmpeg
def test_a_frame_that_cannot_be_taken_makes_the_whole_video_unreadable(tmp_path):
    video = make_ramp_video(tmp_path / "ramp.mp4", seconds=2)
    with pytest.raises(VideoUnreadable):
        frame_urls(FFMPEG, str(video), [0.5, 500.0, 1.0], 1024)


@requires_ffmpeg
def test_the_last_frame_is_tried_a_little_earlier_when_the_end_gives_nothing(tmp_path):
    video = make_ramp_video(tmp_path / "ramp.mp4", seconds=2)
    # Just past the last picture: nothing there, but a moment earlier there is.
    (url,) = frame_urls(FFMPEG, str(video), [2.05], 1024)
    assert url.startswith("data:image/jpeg;base64,")


@requires_ffmpeg
def test_a_file_that_is_not_a_video_or_is_missing_is_unreadable(tmp_path):
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video")
    with pytest.raises(VideoUnreadable):
        frame_urls(FFMPEG, str(broken), [0.5], 1024)
    with pytest.raises(VideoUnreadable):
        frame_urls(FFMPEG, str(tmp_path / "gone.mp4"), [0.5], 1024)


@requires_ffmpeg
def test_no_frame_files_are_left_behind(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    video = make_ramp_video(tmp_path / "ramp.mp4", seconds=2)
    frame_urls(FFMPEG, str(video), spread_frame_times(2.0, 3), 512)
    with pytest.raises(VideoUnreadable):
        frame_urls(FFMPEG, str(video), [0.5, 500.0], 512)
    assert os.listdir(scratch) == []
