import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.output_paths import output_paths
from collector_server.production.runner import PassRunner
from collector_server.production.stage_api import StageStep
from collector_server.shared.database import Database
from collector_server.templates.schema import ensure_schema
from collector_server.templates.service import TemplateService
from collector_server.templates.store import TemplateStore
from tests.production.helpers import requires_ffmpeg
from tests.production.test_process_on_worker import NOW, env  # noqa: F401
from tests.production.test_ssh_worker import fake_ssh  # noqa: F401
from tests.production.test_template_stage import OwnUi, frame, green_clip, has_magenta, save_text

JOIN = ["scan_folder", "order_clips", "limit_length", "join_pieces", "template", "render_output"]
SMALL = {
    "join_pieces": {"width": 180, "height": 320, "fps": 30},
    "render_output": {"maxSizeMb": 5},
}


@pytest.fixture(scope="module")
def ui():
    server = OwnUi()
    yield server
    server.close()


def with_templates(env, tmp_path, ui, final_root=None):
    db = Database(str(tmp_path / "templates.db"))
    ensure_schema(db)
    service = TemplateService(TemplateStore(db), ui_origin=ui.origin)
    env.runner = PassRunner(
        env.batches, env.passes, env.logs, build_registry(), env.runner._pipelines, lambda: NOW,
        worker_scratch=str(env.scratch), templates=service, final_root=final_root,
    )
    return service, db


def queue_template(env, template_id, mode="process_on_worker", run_on=None):
    settings = {**SMALL, "template": {"templateId": template_id}}
    steps = [StageStep(key=key, settings=settings.get(key, {})) for key in JOIN]
    batch = env.batches.create(
        "Titles", str(env.inbox), None, steps, run_on or env.worker.id, str(env.out), NOW, mode=mode,
    )
    return env.passes.create(batch.id, NOW)


def sent_paths(worker):
    sent = []
    original = worker.send_raw

    def send_raw(local_path, remote_path, expected_size):
        sent.append(remote_path)
        return original(local_path, remote_path, expected_size)

    worker.send_raw = send_raw
    return sent


@requires_ffmpeg
@pytest.mark.full
def test_a_process_on_worker_card_draws_the_overlay_here_and_sends_it_to_the_worker(env, tmp_path, ui):
    green_clip(env.inbox / "a.mp4", 180, 320, seconds=1.2)
    green_clip(env.inbox / "b.mp4", 180, 320, seconds=1.2)
    service, db = with_templates(env, tmp_path, ui)
    saved = save_text(service, "9:16")
    sent = sent_paths(env.worker)
    queued = queue_template(env, saved.id)
    done = env.run(queued)
    db.close()

    assert done.status == "review" and done.error is None, done.error
    pixel = frame(done.output.path, 180, 320)
    assert has_magenta(pixel, 20, 30, 160, 80)
    outside = pixel(5, 5)
    assert outside[1] > 80 and outside[0] < 40
    assert any(path.endswith("overlay.mov") for path in sent)
    assert not os.path.exists(env.card_scratch(done))


def place_green_clips(env):
    green_clip(env.inbox / "a.mp4", 180, 320, seconds=1.2)
    green_clip(env.inbox / "b.mp4", 180, 320, seconds=1.2)


def assert_overlaid(path):
    pixel = frame(path, 180, 320)
    assert has_magenta(pixel, 20, 30, 160, 80)
    outside = pixel(5, 5)
    assert outside[1] > 80 and outside[0] < 40


@requires_ffmpeg
@pytest.mark.full
def test_a_normal_worker_batch_draws_the_overlay_here_and_sends_it_to_the_card_folder(env, tmp_path, ui):
    place_green_clips(env)
    nas = tmp_path / "nas"
    service, db = with_templates(env, tmp_path, ui, final_root=str(nas))
    saved = save_text(service, "9:16")
    sent = sent_paths(env.worker)
    queued = queue_template(env, saved.id, mode="normal")
    done = env.run(queued)
    db.close()

    assert done.status == "review" and done.error is None, done.error
    video = done.output.nas_path or done.output.path
    assert_overlaid(video)
    assert any(path.endswith("overlay.mov") for path in sent)
    batch = env.batches.get(queued.batch_id)
    _, work_dir = output_paths(batch, done.id, done.number)
    assert not os.path.exists(os.path.join(work_dir, "overlay.mov"))
    assert not os.path.exists(work_dir)


def chrome_pids():
    found = subprocess.run(["pgrep", "-f", "Google Chrome for Testing"], capture_output=True, text=True)
    return {int(pid) for pid in found.stdout.split() if pid}


def wait_until_drawing(env, queued, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        card = env.passes.get(queued.id)
        if card is not None and card.stage_key == "template":
            return
        time.sleep(0.05)
    raise AssertionError("the Template stage never started")


class HangPage(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b"""<!doctype html><script>
window.setTemplate = () => {};
window.showTime = () => new Promise(() => {});
</script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


def hanging_templates(env, tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), HangPage)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_address[1]}"
    db = Database(str(tmp_path / "templates.db"))
    ensure_schema(db)
    service = TemplateService(TemplateStore(db), ui_origin=origin)
    env.runner = PassRunner(
        env.batches, env.passes, env.logs, build_registry(), env.runner._pipelines, lambda: NOW,
        worker_scratch=str(env.scratch), templates=service,
    )
    return server, service, db


@requires_ffmpeg
@pytest.mark.full
@pytest.mark.parametrize("ending", ["stopped", "paused"])
def test_stop_or_pause_during_drawing_ends_the_hidden_browser(env, tmp_path, ending):
    place_green_clips(env)
    server, service, db = hanging_templates(env, tmp_path)
    saved = save_text(service, "9:16")
    queued = queue_template(env, saved.id)
    before = chrome_pids()
    stopped_at = {}

    def halt():
        wait_until_drawing(env, queued)
        time.sleep(0.4)  # the hidden browser is open and waiting on the page
        stopped_at["t"] = time.monotonic()
        env.passes.update(queued.id, status=ending)

    threading.Thread(target=halt, daemon=True).start()
    try:
        done = env.run(queued)
    finally:
        server.shutdown()
        server.server_close()
        db.close()

    assert "t" in stopped_at
    assert time.monotonic() - stopped_at["t"] < 3
    if ending == "stopped":
        assert done.status == "stopped"
    else:
        assert done.status == "paused"
    leftover = chrome_pids() - before
    assert leftover == set()
    assert not os.path.exists(env.card_scratch(queued))


@requires_ffmpeg
@pytest.mark.full
def test_a_hung_browser_is_ended_and_the_card_stops_with_the_reason(env, tmp_path):
    place_green_clips(env)
    server, service, db = hanging_templates(env, tmp_path)
    saved = save_text(service, "9:16")
    before = chrome_pids()
    started = time.monotonic()
    try:
        failed = env.run(queue_template(env, saved.id))
    finally:
        server.shutdown()
        server.server_close()
        db.close()
    assert time.monotonic() - started < 45
    assert failed.status == "failed"
    assert failed.error and ("time" in failed.error.lower() or "hung" in failed.error.lower() or "answer" in failed.error.lower())
    assert chrome_pids() - before == set()


@requires_ffmpeg
@pytest.mark.full
def test_a_fallback_order_card_on_an_ssh_worker_gets_the_overlay_too(env, tmp_path, ui):
    place_green_clips(env)
    service, db = with_templates(env, tmp_path, ui)
    saved = save_text(service, "9:16")
    sent = sent_paths(env.worker)
    queued = queue_template(env, saved.id, run_on="fallback")
    done = env.run(queued)
    db.close()

    assert done.status == "review" and done.error is None, done.error
    assert_overlaid(done.output.path)
    assert any(path.endswith("overlay.mov") for path in sent)
    assert not os.path.exists(env.card_scratch(done))


@requires_ffmpeg
@pytest.mark.full
def test_a_worker_that_goes_away_while_the_overlay_is_sent_makes_the_card_wait(env, tmp_path, ui, fake_ssh):
    place_green_clips(env)
    service, db = with_templates(env, tmp_path, ui)
    saved = save_text(service, "9:16")
    original = env.worker.send_raw

    def send_raw(local_path, remote_path, expected_size):
        if remote_path.endswith("overlay.mov"):
            fake_ssh.down("up.example")
        return original(local_path, remote_path, expected_size)

    env.worker.send_raw = send_raw
    queued = queue_template(env, saved.id)
    waiting = env.run(queued)
    db.close()

    assert waiting.status == "queued" and waiting.error is None
    assert waiting.waiting_worker == env.worker.id
    assert any("Waiting for the worker" in line for line in env.logs.for_pass(waiting.id, "pipeline"))


@requires_ffmpeg
@pytest.mark.full
def test_a_worker_that_goes_away_while_the_overlay_is_laid_over_makes_the_card_wait(env, tmp_path, ui, fake_ssh):
    place_green_clips(env)
    service, db = with_templates(env, tmp_path, ui)
    saved = save_text(service, "9:16")
    original = env.worker.run

    def run(argv, on_line):
        if any("overlay.mov" in str(part) for part in argv):
            fake_ssh.down("up.example")
        return original(argv, on_line)

    env.worker.run = run
    queued = queue_template(env, saved.id)
    waiting = env.run(queued)
    db.close()

    assert waiting.status == "queued" and waiting.error is None
    assert waiting.waiting_worker == env.worker.id
    assert any("Waiting for the worker" in line for line in env.logs.for_pass(waiting.id, "pipeline"))
