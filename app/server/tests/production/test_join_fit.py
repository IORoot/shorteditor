import pytest

from collector_server.production.stages.join_pieces import STAGE as JOIN


def test_join_fit_has_four_modes_and_old_settings_still_load():
    assert JOIN.settings_model.model_validate({"width": 1080, "height": 1920, "fps": 30, "fit": "crop", "loudness": True}).fit == "crop"
    assert JOIN.settings_model.model_validate({"fit": "blur"}).fit == "blur"
    for fit in ("contain", "stretch"):
        assert JOIN.settings_model(fit=fit).fit == fit
    assert JOIN.settings_model().bar_color == "#000000"
    with pytest.raises(ValueError):
        JOIN.settings_model(fit="zoom")


@pytest.mark.parametrize("bad", ["red", "#fff", "#GGGGGG", "000000", "#0000000", ""])
def test_join_refuses_a_bad_bar_colour(bad):
    with pytest.raises(ValueError):
        JOIN.settings_model(bar_color=bad)


def test_join_schema_offers_size_presets_and_fit_options():
    props = JOIN.settings_model.model_json_schema(by_alias=True)["properties"]
    presets = {p["label"]: (p["width"], p["height"]) for p in props["width"]["presets"]}
    assert presets == {"Portrait": (1080, 1920), "Landscape": (1920, 1080), "Square": (1080, 1080), "Portrait 4:5": (1080, 1350)}
    assert props["height"]["presets"] == props["width"]["presets"]
    options = {o["value"]: o["label"] for o in props["fit"]["options"]}
    assert options == {"crop": "Fill", "blur": "Blur", "contain": "Fit", "stretch": "Stretch"}
    assert all(o["caption"] for o in props["fit"]["options"])
    assert props["barColor"]["widget"] == "color"
    assert props["barColor"]["showWhen"] == {"field": "fit", "equals": "contain"}


import subprocess

from collector_server.production.pieces import Piece, PiecesData
from tests.production.helpers import FFMPEG, make_ctx, probe, requires_ffmpeg

W, H = 180, 320  # a small portrait frame


def split_clip(path, width, height, pix_fmt="yuv420p"):
    """A clip whose left half is pure red and right half pure blue, so the picture's edges are known."""
    graph = f"color=c=red:size={width}x{height}:rate=30:duration=1,drawbox=x=iw/2:y=0:w=iw/2:h=ih:color=blue:t=fill"
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", graph, "-pix_fmt", pix_fmt, "-c:v", "libx264", "-crf", "10", str(path)], check=True)
    return str(path)


def join(tmp_path, clip, **settings):
    ctx = make_ctx(tmp_path)
    data = PiecesData(items=[Piece(clip=clip, clip_duration=1)])
    return JOIN.run(data, JOIN.settings_model(width=W, height=H, loudness=False, **settings), ctx).path


def pixel(path, x, y):
    """The (r, g, b) of the first frame at x, y."""
    out = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-vf", f"format=rgb24,crop=1:1:{x}:{y}", "-frames:v", "1", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    return tuple(out)


def near(actual, expected, slack=40):
    return all(abs(a - e) <= slack for a, e in zip(actual, expected))


@requires_ffmpeg
@pytest.mark.parametrize("fit", ["crop", "blur", "contain", "stretch"])
@pytest.mark.parametrize("shape", [(320, 180), (180, 320), (200, 200)])
def test_every_fit_mode_gives_exactly_the_requested_size(tmp_path, fit, shape):
    clip = split_clip(tmp_path / "in.mp4", *shape)
    assert probe(join(tmp_path, clip, fit=fit), "stream=width,height", "v:0") == f"{W},{H}"


@requires_ffmpeg
@pytest.mark.parametrize("fit", ["contain", "stretch"])
def test_an_odd_ratio_source_still_gives_exactly_the_requested_even_size(tmp_path, fit):
    clip = split_clip(tmp_path / "in.mp4", 101, 57, pix_fmt="yuv444p")  # 4:2:0 cannot hold an odd size
    assert probe(join(tmp_path, clip, fit=fit), "stream=width,height", "v:0") == f"{W},{H}"


@requires_ffmpeg
def test_fit_leaves_bars_of_the_chosen_colour_around_the_whole_clip(tmp_path):
    clip = split_clip(tmp_path / "wide.mp4", 320, 180)
    out = join(tmp_path, clip, fit="contain", bar_color="#00ff00")
    assert near(pixel(out, 0, 0), (0, 255, 0)) and near(pixel(out, W - 1, H - 1), (0, 255, 0))
    # the whole clip is in the frame: its red left edge and blue right edge are both visible mid-frame
    assert near(pixel(out, 2, H // 2), (255, 0, 0)) and near(pixel(out, W - 3, H // 2), (0, 0, 255))


@requires_ffmpeg
def test_fit_bars_are_black_by_default(tmp_path):
    clip = split_clip(tmp_path / "wide.mp4", 320, 180)
    assert near(pixel(join(tmp_path, clip, fit="contain"), 0, 0), (0, 0, 0))


@requires_ffmpeg
@pytest.mark.parametrize("fit", ["crop", "blur", "contain", "stretch"])
def test_a_clip_that_already_matches_the_frame_has_no_bars_in_any_mode(tmp_path, fit):
    clip = split_clip(tmp_path / "same.mp4", W, H)
    out = join(tmp_path, clip, fit=fit, bar_color="#00ff00")
    assert near(pixel(out, 0, 0), (255, 0, 0)) and near(pixel(out, W - 1, H - 1), (0, 0, 255))


@requires_ffmpeg
def test_stretch_squashes_the_whole_picture_without_cropping(tmp_path):
    clip = split_clip(tmp_path / "wide.mp4", 320, 180)
    out = join(tmp_path, clip, fit="stretch")
    assert near(pixel(out, 0, 0), (255, 0, 0)) and near(pixel(out, 0, H - 1), (255, 0, 0))
    assert near(pixel(out, W - 1, 0), (0, 0, 255)) and near(pixel(out, W - 1, H - 1), (0, 0, 255))


@requires_ffmpeg
def test_fill_covers_the_frame_and_cuts_the_overflow(tmp_path):
    clip = split_clip(tmp_path / "wide.mp4", 320, 180)
    out = join(tmp_path, clip, fit="crop")
    # the middle of a wide clip is kept, so the red/blue seam is at the centre and both edges are cut off
    assert near(pixel(out, W // 2 - 4, 0), (255, 0, 0)) and near(pixel(out, W // 2 + 4, 0), (0, 0, 255))
    assert near(pixel(out, 0, H // 2), (255, 0, 0)) and near(pixel(out, W - 1, H // 2), (0, 0, 255))


@requires_ffmpeg
def test_blur_keeps_the_whole_clip_over_a_blurred_copy(tmp_path):
    clip = split_clip(tmp_path / "wide.mp4", 320, 180)
    out = join(tmp_path, clip, fit="blur")
    # the corner is the blurred copy (not black bars): the red half of the enlarged copy
    assert near(pixel(out, 0, 0), (255, 0, 0), 80)
    # the whole clip sits in the middle, with both of its halves
    assert near(pixel(out, 5, H // 2), (255, 0, 0)) and near(pixel(out, W - 6, H // 2), (0, 0, 255))
