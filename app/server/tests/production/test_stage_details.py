from types import SimpleNamespace

from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.production.pieces import Piece, PiecesData, VideoData
from collector_server.production.stage_details import describe
from collector_server.production.stages.limit_length import LimitSettings


class FakeWorker:
    def __init__(self, lines):
        self.lines = lines

    def run(self, argv, on_line):
        for line in self.lines:
            on_line(line)
        return 0


def test_clips_are_listed_in_their_final_order_with_their_times():
    data = PiecesData(items=[Piece(clip="/in/b.mov", clip_duration=60, start=5, end=20), Piece(clip="/in/a.mov", clip_duration=30)])
    details = describe("order_clips", None, data, None, None)
    assert details["kind"] == "clips"
    assert details["clips"][0] == {"name": "b.mov", "start": 5, "end": 20, "length": 15, "fps": None}
    assert details["total"] == 45


def test_clips_carry_their_frame_rate_or_none_when_unknown():
    data = PiecesData(items=[Piece(clip="/in/a.mp4", clip_duration=10, fps=25.0), Piece(clip="/in/b.mp4", clip_duration=10)])
    details = describe("scan_folder", None, data, None, None)
    assert [clip["fps"] for clip in details["clips"]] == [25.0, None]


def test_limit_length_says_what_it_was_before_and_what_it_was_cut_to():
    before = PiecesData(items=[Piece(clip="/in/a.mov", clip_duration=600), Piece(clip="/in/b.mov", clip_duration=600)])
    after = PiecesData(items=[Piece(clip="/in/a.mov", clip_duration=600), Piece(clip="/in/b.mov", clip_duration=300, end=300)])
    details = describe("limit_length", before, after, LimitSettings(max_seconds=900, choice="keep_first"), None)
    assert (details["before"], details["total"], details["limit"], details["choice"]) == (1200, 900, 900, "keep_first")


def test_a_video_is_described_with_its_picture_and_the_join_target():
    ffmpeg = SimpleNamespace(video_info=lambda path: {"width": 720, "height": 1280, "fps": 30.0})
    settings = SimpleNamespace(width=1080, height=1920, fps=30)
    details = describe("join_pieces", None, VideoData(path="/work/joined.mp4", duration=14.5, size_bytes=1000), settings, ffmpeg)
    assert details == {"kind": "video", "name": "joined.mp4", "duration": 14.5, "sizeBytes": 1000, "width": 720, "height": 1280, "fps": 30.0,
                       "target": {"width": 1080, "height": 1920, "fps": 30}}


def test_video_info_reads_the_picture_size_and_frame_rate():
    runner = FfmpegRunner(FakeWorker(["1080,1920,30000/1001"]), lambda line: None)
    assert runner.video_info("/x.mp4") == {"width": 1080, "height": 1920, "fps": 29.97}
    assert FfmpegRunner(FakeWorker([]), lambda line: None).video_info("/x.mp4") == {"width": None, "height": None, "fps": None}


def test_limit_split_says_how_many_parts_and_how_many_seconds_were_dropped():
    before = PiecesData(items=[Piece(clip="/in/a.mov", clip_duration=100), Piece(clip="/in/b.mov", clip_duration=40)])
    after = PiecesData(
        items=[Piece(clip="/in/a.mov", clip_duration=100, end=30)],
        parts=[[Piece(clip="/in/a.mov", clip_duration=100, end=30)], [Piece(clip="/in/a.mov", clip_duration=100, start=30, end=60)]],
    )
    details = describe("limit_length", before, after, LimitSettings(max_seconds=60, choice="split"), None)
    assert (details["parts"], details["dropped"], details["before"]) == (2, 80, 140)


def test_split_under_the_limit_records_no_split_details(tmp_path):
    from tests.production.helpers import make_ctx
    from collector_server.production.stages.limit_length import STAGE as LIMIT

    before = PiecesData(items=[Piece(clip="/in/a.mov", clip_duration=20), Piece(clip="/in/b.mov", clip_duration=30)])
    settings = LimitSettings(max_seconds=600, choice="split")
    after = LIMIT.run(before, settings, make_ctx(tmp_path, log=[]))  # a batch under the limit comes back as it went in
    details = describe("limit_length", before, after, settings, None)
    assert "parts" not in details and "dropped" not in details


def test_split_counts_a_sub_epsilon_overhang_as_dropped(tmp_path):
    from tests.production.helpers import make_ctx
    from collector_server.production.stages.limit_length import STAGE as LIMIT

    before = PiecesData(items=[Piece(clip="/in/a.mov", clip_duration=60.0005), Piece(clip="/in/b.mov", clip_duration=10)])
    settings = LimitSettings(max_seconds=60, choice="split", min_remainder_seconds=0)
    log = []
    after = LIMIT.run(before, settings, make_ctx(tmp_path, log=log))
    details = describe("limit_length", before, after, settings, None)
    assert details["parts"] == 2 and details["dropped"] == 0.0  # the overhang is counted at one decimal, like every dropped figure
    assert any("overhang" in line for line in log)


def test_split_that_leaves_one_part_records_the_drop_but_no_split_count(tmp_path):
    from tests.production.helpers import make_ctx
    from collector_server.production.stages.limit_length import STAGE as LIMIT

    before = PiecesData(items=[Piece(clip="/in/a.mov", clip_duration=60), Piece(clip="/in/b.mov", clip_duration=20)])
    settings = LimitSettings(max_seconds=60, choice="split", min_remainder_seconds=30)
    log = []
    after = LIMIT.run(before, settings, make_ctx(tmp_path, log=log))
    assert len(after.parts) == 1 and any("Dropped 20.0 s" in line for line in log)
    details = describe("limit_length", before, after, settings, None)
    assert "parts" not in details and details["dropped"] == 20.0


def test_dropped_seconds_in_the_log_and_the_details_are_the_same_value(tmp_path):
    import re
    from tests.production.helpers import make_ctx
    from collector_server.production.stages.limit_length import STAGE as LIMIT

    before = PiecesData(items=[Piece(clip="/in/a.mov", clip_duration=100), Piece(clip="/in/b.mov", clip_duration=30.04)])
    settings = LimitSettings(max_seconds=60, choice="split", min_remainder_seconds=30)
    log = []
    after = LIMIT.run(before, settings, make_ctx(tmp_path, log=log))
    details = describe("limit_length", before, after, settings, None)
    assert details["parts"] == 2 and details["dropped"] == 10.0
    logged = next(line for line in log if line.startswith("Dropped"))
    assert re.search(r"Dropped 10\.0 s", logged) and f"{details['dropped']:.1f}" == "10.0"
