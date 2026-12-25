import hashlib
import os
import subprocess
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from collector_server.production.pieces import VideoData
from collector_server.production.stage_api import StageError, StageStep
from collector_server.production.stages.template import STAGE
from collector_server.production.validation import validate_pipeline
from collector_server.shared.database import Database
from collector_server.templates.schema import ensure_schema
from collector_server.templates.service import TemplateService
from collector_server.templates.store import TemplateStore
from tests.production.helpers import FFMPEG, make_ctx, probe, requires_ffmpeg

WEB = Path(__file__).resolve().parents[3] / "web"
SHAPES = {
    "9:16": (180, 320),
    "4:5": (216, 270),
    "1:1": (180, 180),
    "16:9": (320, 180),
}


def registry():
    from collector_server.production.builtin import build_registry

    return build_registry()


def pipeline(*keys):
    return [StageStep(key=key) for key in keys]


def test_template_goes_between_join_and_render():
    assert validate_pipeline(registry(), pipeline("scan_folder", "order_clips", "join_pieces", "template", "render_output")) == []


def test_template_cannot_sit_before_join_or_after_render():
    before = validate_pipeline(registry(), pipeline("scan_folder", "order_clips", "template", "join_pieces", "render_output"))
    after = validate_pipeline(registry(), pipeline("scan_folder", "order_clips", "join_pieces", "render_output", "template"))
    assert any("Join" in message and "Render" in message for message in before)
    assert any("Render" in message for message in after)


def test_template_can_only_be_used_once():
    errors = validate_pipeline(registry(), pipeline("scan_folder", "join_pieces", "template", "template", "render_output"))
    assert any("once" in message.lower() for message in errors)


def test_existing_join_pipeline_stays_valid_without_the_template_stage():
    assert validate_pipeline(registry(), pipeline("scan_folder", "order_clips", "limit_length", "join_pieces", "render_output")) == []


def green_clip(path, width, height, seconds=0.4):
    subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=0x008000:s={width}x{height}:r=10:d={seconds}",
         "-f", "lavfi", "-i", f"sine=d={seconds}", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
        check=True,
    )
    return str(path)


def frame(path, width, height):
    raw = subprocess.run(
        [FFMPEG, "-v", "error", "-i", path, "-vf", "format=rgb24", "-frames:v", "1", "-f", "rawvideo", "-"],
        check=True, capture_output=True,
    ).stdout
    return lambda x, y: tuple(raw[(y * width + x) * 3:][:3])


def has_magenta(pixel, x0, y0, x1, y1):
    return any(pixel(x, y)[0] > 150 and pixel(x, y)[2] > 150 for y in range(y0, y1) for x in range(x0, x1))


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class OwnUi:
    """Serves the built web app on this computer, so the hidden browser loads only the app's own addresses."""

    def __init__(self):
        dist = WEB / "dist"
        if not (dist / "template-render.html").is_file():
            subprocess.run(["npm", "run", "build"], cwd=WEB, check=True)
        handler = lambda *args, **kwargs: SimpleHTTPRequestHandler(*args, directory=str(dist), **kwargs)  # noqa: E731
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.origin = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(scope="module")
def ui():
    server = OwnUi()
    yield server
    server.close()


def library(tmp_path, ui):
    db = Database(str(tmp_path / "templates.db"))
    ensure_schema(db)
    return TemplateService(TemplateStore(db), ui_origin=ui.origin), db


def save_text(service, shape, text="HELLO", **box):
    made = service.create({"name": "Title", "shape": shape})
    # Design-space box: on a 1/6 video this lands at about (20, 30) with a 36 px face.
    layer = {"kind": "text", "text": text, "x": 120, "y": 180, "width": 840, "height": 300, "color": "#ff00ff", "fontSize": 216, **box}
    return service.save(made.id, {"name": "Title", "shape": shape, "layers": [layer]})


def run_stage(tmp_path, video, service, template_id):
    ctx = make_ctx(tmp_path)
    ctx.templates = service
    data = VideoData(path=video, duration=0.4, size_bytes=os.path.getsize(video))
    return STAGE.run(data, STAGE.settings_model(template_id=template_id), ctx), ctx


@requires_ffmpeg
def test_no_template_chosen_passes_the_video_through_unchanged(tmp_path):
    video = green_clip(tmp_path / "in.mp4", 180, 320)
    ctx = make_ctx(tmp_path)
    data = VideoData(path=video, duration=0.4, size_bytes=os.path.getsize(video))
    out = STAGE.run(data, STAGE.settings_model(), ctx)
    assert out.path == video
    assert file_hash(out.path) == file_hash(video)


@requires_ffmpeg
def test_the_text_lands_where_the_template_puts_it_on_a_portrait_video(tmp_path, ui):
    service, db = library(tmp_path, ui)
    saved = save_text(service, "9:16")
    video = green_clip(tmp_path / "in.mp4", 180, 320)
    result, _ = run_stage(tmp_path, video, service, saved.id)
    pixel = frame(result.path, 180, 320)
    assert has_magenta(pixel, 20, 30, 160, 80)
    outside = pixel(5, 5)
    assert outside[1] > 80 and outside[0] < 40  # green video
    db.close()


@requires_ffmpeg
@pytest.mark.full
@pytest.mark.parametrize("shape", ["9:16", "4:5", "1:1", "16:9"])
def test_the_text_lands_on_every_shape(tmp_path, ui, shape):
    width, height = SHAPES[shape]
    service, db = library(tmp_path, ui)
    saved = save_text(service, shape)
    video = green_clip(tmp_path / "in.mp4", width, height)
    result, _ = run_stage(tmp_path, video, service, saved.id)
    assert probe(result.path, "stream=width,height", "v:0") == f"{width},{height}"
    pixel = frame(result.path, width, height)
    assert has_magenta(pixel, 20, 30, min(width - 5, 160), min(height - 5, 80))
    outside = pixel(5, 5)
    assert outside[1] > 80 and outside[0] < 40
    db.close()


@requires_ffmpeg
@pytest.mark.full
def test_a_template_scales_to_a_video_of_the_same_shape_at_another_size(tmp_path, ui):
    service, db = library(tmp_path, ui)
    # Designed at 1080×1920: a box at (120, 180) scaled by 1/6 lands at (20, 30) on 180×320.
    saved = save_text(service, "9:16")
    video = green_clip(tmp_path / "in.mp4", 360, 640)
    result, _ = run_stage(tmp_path, video, service, saved.id)
    pixel = frame(result.path, 360, 640)
    # Same design box, now scaled by 1/3 onto 360×640, lands near (40, 60).
    assert has_magenta(pixel, 40, 60, 320, 160)
    assert pixel(5, 5)[1] > 80
    db.close()


@requires_ffmpeg
@pytest.mark.full
def test_a_different_shape_stops_the_card_and_names_both_shapes(tmp_path, ui):
    service, db = library(tmp_path, ui)
    saved = save_text(service, "9:16")
    video = green_clip(tmp_path / "in.mp4", 320, 180)
    with pytest.raises(StageError, match="9:16") as error:
        run_stage(tmp_path, video, service, saved.id)
    assert "16:9" in str(error.value)
    db.close()


@requires_ffmpeg
@pytest.mark.full
def test_a_missing_template_stops_the_card_and_names_it(tmp_path, ui):
    service, db = library(tmp_path, ui)
    video = green_clip(tmp_path / "in.mp4", 180, 320)
    with pytest.raises(StageError, match="12"):
        run_stage(tmp_path, video, service, 12)
    db.close()


@requires_ffmpeg
@pytest.mark.full
def test_a_failed_browser_stops_the_card_with_the_reason(tmp_path):
    db = Database(str(tmp_path / "templates.db"))
    ensure_schema(db)
    service = TemplateService(TemplateStore(db), ui_origin="http://127.0.0.1:1")
    saved = save_text(service, "9:16")
    video = green_clip(tmp_path / "in.mp4", 180, 320)
    with pytest.raises(StageError, match="(?i)browser|overlay|draw|connect|refused"):
        run_stage(tmp_path, video, service, saved.id)
    db.close()


@requires_ffmpeg
@pytest.mark.full
def test_render_size_limit_holds_with_the_overlay_included(tmp_path, ui):
    from collector_server.production.stages.render_output import STAGE as RENDER

    service, db = library(tmp_path, ui)
    saved = save_text(service, "9:16")
    video = green_clip(tmp_path / "in.mp4", 180, 320, seconds=1)
    overlaid, ctx = run_stage(tmp_path, video, service, saved.id)
    rendered = RENDER.run(overlaid, RENDER.settings_model(max_size_mb=0.2, preset="custom", fps=10, audio_kbps=64), ctx)
    assert rendered.size_bytes <= 0.2 * 1_000_000
    db.close()
