import pytest

from collector_server.production.pieces import Piece, PiecesData, VideoData
from collector_server.production.stage_api import BlockedError, StageError
from collector_server.production.stages.join_pieces import STAGE as JOIN
from collector_server.production.stages.limit_length import STAGE as LIMIT
import os

from tests.production.helpers import make_clip, make_ctx, probe, requires_ffmpeg, rotate_metadata


def pieces(*lengths):
    return PiecesData(items=[Piece(clip=f"/x/{n}.mp4", clip_duration=length) for n, length in enumerate(lengths)])


def limit(data, tmp_path, **settings):
    return LIMIT.run(data, LIMIT.settings_model(**settings), make_ctx(tmp_path))


@pytest.mark.full
@pytest.mark.full
def test_within_limit_is_unchanged(tmp_path):
    data = pieces(20, 30)
    assert limit(data, tmp_path, max_seconds=60) == data


def test_over_limit_blocks_with_choices(tmp_path):
    with pytest.raises(BlockedError) as blocked:
        limit(pieces(40, 40), tmp_path, max_seconds=60)
    assert blocked.value.choices == ["drop_shortest", "keep_first"]
    assert "80 s" in blocked.value.reason and "20 s over" in blocked.value.reason


@pytest.mark.full
@pytest.mark.full
def test_drop_shortest_keeps_order_and_fits(tmp_path):
    data = limit(pieces(30, 5, 20, 8), tmp_path, max_seconds=60, choice="drop_shortest")
    assert [p.clip for p in data.items] == ["/x/0.mp4", "/x/2.mp4", "/x/3.mp4"]
    assert data.total <= 60


@pytest.mark.full
@pytest.mark.full
def test_drop_shortest_trims_a_single_piece_that_is_still_too_long(tmp_path):
    data = limit(pieces(90), tmp_path, max_seconds=60, choice="drop_shortest")
    assert len(data.items) == 1 and abs(data.total - 60) < 0.001


@pytest.mark.full
@pytest.mark.full
def test_keep_first_trims_last_piece_to_fit(tmp_path):
    data = limit(pieces(40, 40), tmp_path, max_seconds=60, choice="keep_first")
    assert [round(p.length) for p in data.items] == [40, 20]


@pytest.mark.full
def test_keep_first_can_trim_the_start_of_the_last_piece(tmp_path):
    data = limit(pieces(20), tmp_path, max_seconds=15, choice="keep_first", trim_from="start")
    assert data.items[0].start == 5 and data.items[0].end is None
    assert abs(data.total - 15) < 0.001


class RecordingFfmpeg:
    def __init__(self):
        self.calls = []

    def run(self, args):
        self.calls.append(args)
        with open(args[-1], "wb") as out:
            out.write(b"x")

    def has_audio(self, path):
        return True

    def duration(self, path):
        return 5.0


def test_join_levels_loudness_only_when_asked(tmp_path):
    from collector_server.production.stage_api import StageContext

    fake = RecordingFfmpeg()
    ctx = StageContext(str(tmp_path), str(tmp_path), str(tmp_path), fake, lambda line: None)
    piece = [Piece(clip="/x/a.mp4", clip_duration=5)]
    JOIN.run(PiecesData(items=piece), JOIN.settings_model(loudness=True), ctx)
    assert "loudnorm=I=-16:TP=-1.5:LRA=11" in fake.calls[-1]
    JOIN.run(PiecesData(items=piece), JOIN.settings_model(loudness=False), ctx)
    assert not any("loudnorm" in arg for arg in fake.calls[-1])


@pytest.mark.full
@pytest.mark.full
def test_keep_first_drops_a_sliver_instead_of_a_tiny_piece(tmp_path):
    data = limit(pieces(60, 10), tmp_path, max_seconds=60.02, choice="keep_first")
    assert len(data.items) == 1


@pytest.mark.full
@pytest.mark.full
def test_limit_must_be_positive():
    with pytest.raises(ValueError):
        LIMIT.settings_model(max_seconds=0)


def join(tmp_path, data, **settings):
    log = []
    ctx = make_ctx(tmp_path, log=log)
    return JOIN.run(data, JOIN.settings_model(**settings), ctx), ctx, log


def clips_to_pieces(*clips, **trim):
    return PiecesData(items=[Piece(clip=c, clip_duration=d, **trim) for c, d in clips])


@requires_ffmpeg
def test_join_makes_one_video_of_summed_length(tmp_path):
    a = make_clip(tmp_path / "a.mp4", seconds=2)
    b = make_clip(tmp_path / "b.mp4", seconds=2)
    video, ctx, _ = join(tmp_path, clips_to_pieces((a, 2), (b, 2)))
    assert isinstance(video, VideoData) and video.size_bytes > 0
    assert abs(video.duration - 4.0) < 0.3
    assert probe(video.path, "stream=width,height", "v:0") == "1080,1920"


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_clip_without_audio_has_audio_track(tmp_path):
    a = make_clip(tmp_path / "a.mp4", seconds=2, audio=False)
    b = make_clip(tmp_path / "b.mp4", seconds=2, audio=True)
    video, _, _ = join(tmp_path, clips_to_pieces((a, 2), (b, 2)))
    assert probe(video.path, "stream=codec_type", "a") == "audio"
    assert abs(video.duration - 4.0) < 0.3


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_mixed_shapes(tmp_path):
    wide = make_clip(tmp_path / "wide.mp4", seconds=2, width=320, height=180)
    tall = make_clip(tmp_path / "tall.mp4", seconds=2, width=180, height=320)
    video, _, _ = join(tmp_path, clips_to_pieces((wide, 2), (tall, 2)))
    assert probe(video.path, "stream=width,height", "v:0") == "1080,1920"


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_trimmed_piece_uses_start_and_end(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=4)
    data = PiecesData(items=[Piece(clip=clip, clip_duration=4, start=1, end=3)])
    video, _, _ = join(tmp_path, data)
    assert abs(video.duration - 2.0) < 0.3


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_blur_fit_runs(tmp_path):
    tall = make_clip(tmp_path / "tall.mp4", seconds=2, width=180, height=320)
    wide = make_clip(tmp_path / "wide.mp4", seconds=2, width=320, height=180)
    video, _, _ = join(tmp_path, clips_to_pieces((tall, 2), (wide, 2)), fit="blur", width=360, height=640)
    assert probe(video.path, "stream=width,height", "v:0") == "360,640"


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_same_clip_twice_and_odd_names(tmp_path):
    clip = make_clip(tmp_path / "it's a \"clip\" é.mp4", seconds=2)
    video, _, _ = join(tmp_path, clips_to_pieces((clip, 2), (clip, 2)))
    assert abs(video.duration - 4.0) < 0.3


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_handles_forty_pieces_one_at_a_time(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=1)
    video, _, log = join(tmp_path, clips_to_pieces(*[(clip, 1)] * 40), width=160, height=284)
    assert abs(video.duration - 40.0) < 1.5
    assert any("40/40" in line for line in log)


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_cleans_up_segment_files(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=1)
    video, ctx, _ = join(tmp_path, clips_to_pieces((clip, 1), (clip, 1)))
    assert sorted(os.listdir(ctx.work_dir)) == ["joined.mp4"]


@pytest.mark.full
@pytest.mark.full
def test_join_with_no_pieces_fails_plainly(tmp_path):
    with pytest.raises(StageError):
        join(tmp_path, PiecesData(items=[]))


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_works_when_the_work_folder_has_a_quote_in_its_name(tmp_path):
    home = tmp_path / "Coach's Saturdays"
    home.mkdir()
    clip = make_clip(home / "a.mp4", seconds=1)
    video, _, _ = join(home, clips_to_pieces((clip, 1), (clip, 1)))
    assert abs(video.duration - 2.0) < 0.3


def stream_seconds(path, kind):
    """How much the stream really holds. Container durations hide extra audio packets, so add up every packet's length."""
    if kind == "v":
        return float(probe(path, "format=duration"))
    return sum(float(line.strip(",")) for line in probe(path, "packet=duration_time", "a").splitlines() if line.strip(","))


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_keeps_audio_and_video_the_same_length_over_many_pieces(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=1)
    video, _, _ = join(tmp_path, clips_to_pieces(*[(clip, 1)] * 20), width=160, height=284)
    assert abs(stream_seconds(video.path, "a") - stream_seconds(video.path, "v")) < 0.05


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_clip_whose_audio_is_shorter_than_its_video(tmp_path):
    short = make_clip(tmp_path / "short.mp4", seconds=4, audio_seconds=1.5)
    normal = make_clip(tmp_path / "normal.mp4", seconds=2)
    data = PiecesData(
        items=[
            Piece(clip=short, clip_duration=4, start=2, end=4),  # lies entirely in the silent tail
            Piece(clip=normal, clip_duration=2),
            Piece(clip=short, clip_duration=4, start=1, end=3),  # runs past the end of its audio
        ]
    )
    video, _, _ = join(tmp_path, data)
    assert probe(video.path, "stream=codec_type", "a") == "audio"
    assert abs(stream_seconds(video.path, "a") - stream_seconds(video.path, "v")) < 0.05
    assert abs(video.duration - 6.0) < 0.3


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_clip_tagged_as_rotated(tmp_path):
    plain = make_clip(tmp_path / "plain.mp4", seconds=2, width=320, height=180)
    rotated = rotate_metadata(plain, tmp_path / "rotated.mp4")
    video, _, _ = join(tmp_path, clips_to_pieces((rotated, 2)))
    assert probe(video.path, "stream=width,height", "v:0") == "1080,1920"


@pytest.mark.full
@pytest.mark.full
@requires_ffmpeg
def test_join_does_not_leave_the_final_file_depending_on_segments(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", seconds=1)
    video, _, _ = join(tmp_path, clips_to_pieces((clip, 1)))
    assert probe(video.path, "stream=codec_name", "a") == "aac"


@pytest.mark.full
@pytest.mark.full
def test_limit_has_a_sensible_minimum():
    with pytest.raises(ValueError):
        LIMIT.settings_model(max_seconds=0.5)


@pytest.mark.full
@pytest.mark.full
@pytest.mark.parametrize("fields", [{"width": 100000}, {"height": 8194}, {"width": 2**31}])
def test_join_rejects_unreasonable_canvas_sizes(fields):
    with pytest.raises(ValueError):
        JOIN.settings_model(**fields)


@pytest.mark.full
@pytest.mark.full
def test_join_accepts_a_4k_canvas():
    assert JOIN.settings_model(width=2160, height=3840).height == 3840


def split_lengths(data):
    return [round(sum(piece.length for piece in part), 3) for part in data.parts]


def test_split_cuts_over_limit_into_parts_that_fit_in_order(tmp_path):
    data = limit(pieces(40, 40, 25), tmp_path, max_seconds=60, choice="split", min_remainder_seconds=0)
    assert split_lengths(data) == [60, 45]
    assert data.items == data.parts[0]
    assert [(p.clip, p.start, p.end) for p in data.parts[0]] == [("/x/0.mp4", 0, None), ("/x/1.mp4", 0, 20)]
    assert [(p.clip, p.start, p.end) for p in data.parts[1]] == [("/x/1.mp4", 20, None), ("/x/2.mp4", 0, None)]


def test_split_keeps_a_remainder_at_or_above_the_minimum_as_its_own_part(tmp_path):
    data = limit(pieces(60, 20), tmp_path, max_seconds=60, choice="split", min_remainder_seconds=20)
    assert split_lengths(data) == [60, 20]


def test_split_drops_a_remainder_under_the_minimum_and_logs_it(tmp_path):
    log = []
    data = LIMIT.run(pieces(60, 20), LIMIT.settings_model(max_seconds=60, choice="split", min_remainder_seconds=30), make_ctx(tmp_path, log=log))
    assert split_lengths(data) == [60] and data.total == 60
    assert any("Dropped 20.0 s" in line for line in log)


def test_split_three_or_more_parts_with_a_dropped_remainder(tmp_path):
    data = limit(pieces(100, 100), tmp_path, max_seconds=60, choice="split", min_remainder_seconds=30)
    assert split_lengths(data) == [60, 60, 60]
    assert [(p.clip, p.start, p.end) for p in data.parts[1]] == [("/x/0.mp4", 60, None), ("/x/1.mp4", 0, 20)]
    assert [(p.clip, p.start, p.end) for p in data.parts[2]] == [("/x/1.mp4", 20, 80)]


def test_split_four_parts_keeps_a_long_enough_last_part(tmp_path):
    data = limit(pieces(70, 70, 70), tmp_path, max_seconds=60, choice="split", min_remainder_seconds=30)
    assert split_lengths(data) == [60, 60, 60, 30]


def test_split_under_the_limit_is_unchanged(tmp_path):
    data = pieces(20, 30)
    assert limit(data, tmp_path, max_seconds=60, choice="split") == data


def test_split_is_the_default_for_new_stages_with_600_seconds_and_a_30_second_minimum():
    from collector_server.pipeline.templates import defaults_from_schema

    schema = LIMIT.settings_model.model_json_schema(by_alias=True)
    assert defaults_from_schema(schema) == {"maxSeconds": 600.0, "choice": "split", "trimFrom": "end", "minRemainderSeconds": 30.0}


def test_stored_settings_without_a_choice_still_ask_and_keep_900_seconds():
    settings = LIMIT.settings_model()
    assert (settings.max_seconds, settings.choice) == (900.0, None)


def test_split_remainder_must_not_be_negative():
    with pytest.raises(ValueError):
        LIMIT.settings_model(min_remainder_seconds=-1)


def test_split_parts_never_pass_the_limit_even_by_the_epsilon(tmp_path):
    data = limit(pieces(60.0005, 10), tmp_path, max_seconds=60, choice="split", min_remainder_seconds=0)
    assert all(sum(p.length for p in part) <= 60 for part in data.parts)
    assert len(data.parts) == 2
