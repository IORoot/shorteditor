import base64

import pytest

from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.worker import LocalWorker
from collector_server.tagging.image_input import ImageUnreadable, resized_jpeg_data_url

from .support import convert, write_png

FFMPEG = FfmpegRunner(LocalWorker(), lambda line: None)


def size_of(data_url: str, tmp_path) -> tuple[int, int]:
    assert data_url.startswith("data:image/jpeg;base64,")
    out = tmp_path / "check.jpg"
    out.write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
    info = FFMPEG.video_info(str(out))
    return info["width"], info["height"]


def test_a_large_image_is_resized_so_its_long_edge_is_the_maximum(tmp_path):
    source = write_png(tmp_path / "big.png", 2000, 1000)
    assert size_of(resized_jpeg_data_url(FFMPEG, str(source), 500), tmp_path) == (500, 250)


def test_a_tall_image_is_resized_by_its_height(tmp_path):
    source = write_png(tmp_path / "tall.png", 600, 1200)
    assert size_of(resized_jpeg_data_url(FFMPEG, str(source), 400), tmp_path) == (200, 400)


def test_a_small_image_is_never_upscaled(tmp_path):
    source = write_png(tmp_path / "small.png", 100, 60)
    assert size_of(resized_jpeg_data_url(FFMPEG, str(source), 1024), tmp_path) == (100, 60)


@pytest.mark.parametrize("extension", ["jpg", "gif", "bmp", "tiff"])
def test_the_common_image_types_are_read(tmp_path, extension):
    source = convert(write_png(tmp_path / "a.png", 800, 400), tmp_path / f"a.{extension}")
    assert size_of(resized_jpeg_data_url(FFMPEG, str(source), 200), tmp_path) == (200, 100)


def test_a_webp_image_is_read(tmp_path):
    # The local ffmpeg cannot write WebP, so this is a tiny lossless WebP picture kept as bytes.
    source = tmp_path / "a.webp"
    source.write_bytes(base64.b64decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA=="))
    assert size_of(resized_jpeg_data_url(FFMPEG, str(source), 200), tmp_path) == (1, 1)


def test_a_file_that_is_not_an_image_is_unreadable(tmp_path):
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"not an image")
    with pytest.raises(ImageUnreadable):
        resized_jpeg_data_url(FFMPEG, str(broken), 500)


def test_a_missing_file_is_unreadable(tmp_path):
    with pytest.raises(ImageUnreadable):
        resized_jpeg_data_url(FFMPEG, str(tmp_path / "gone.jpg"), 500)


def test_no_resized_copy_is_left_behind(tmp_path, monkeypatch):
    import tempfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    resized_jpeg_data_url(FFMPEG, str(write_png(tmp_path / "a.png", 300, 300)), 100)
    assert list(scratch.iterdir()) == []
