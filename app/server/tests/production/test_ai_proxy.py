import os
import sys

import pytest

from collector_server.production.ai_proxy import ProxySettings, ai_proxy_file, encode_ai_proxy
from collector_server.production.proxy_cache import ProxyCache
from collector_server.shared.errors import InvalidInputError
from collector_server.shared.ffmpeg import FfmpegError
from collector_server.shared.worker import LocalWorker
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)

# Bytes with carriage returns and newlines in them, so the worker's terminal output must carry them unharmed.
ENCODED = b"\xff\xd8\r\n\x00fake-mp4\r\n"

# A stand-in ffmpeg: logs its arguments, writes ENCODED to its last argument, or fails when FAKE_FFMPEG_FAIL is set.
FAKE_FFMPEG = f"""#!{sys.executable}
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_FFMPEG_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
if os.environ.get("FAKE_FFMPEG_FAIL"):
    print("encoder broke")
    sys.exit(1)
with open(args[-1], "wb") as out:
    out.write({ENCODED!r})
"""


@pytest.fixture
def programs(tmp_path, monkeypatch):
    folder = tmp_path / "programs"
    folder.mkdir()
    (folder / "ffmpeg").write_text(FAKE_FFMPEG)
    (folder / "ffmpeg").chmod(0o755)
    monkeypatch.setenv("FAKE_FFMPEG_LOG", str(tmp_path / "ffmpeg.log"))
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")  # this computer's ffmpeg is the stand-in
    return folder


def ffmpeg_calls(tmp_path):
    log = tmp_path / "ffmpeg.log"
    return log.read_text().splitlines() if log.exists() else []


def test_the_defaults_are_720_high_crf_32_and_2_fps():
    settings = ProxySettings()
    assert (settings.height, settings.crf, settings.fps) == (720, 32, 2.0)


@pytest.mark.parametrize("values", [dict(height=400), dict(height=1080), dict(crf=17), dict(crf=41), dict(fps=2.5), dict(fps=0.5)])
def test_settings_outside_the_allowed_values_are_refused(values):
    with pytest.raises(InvalidInputError):
        ProxySettings(**values)


def test_the_edge_values_of_every_setting_are_accepted():
    for height in (240, 360, 480, 720):
        ProxySettings(height=height)
    ProxySettings(crf=18)
    ProxySettings(crf=40)
    ProxySettings(fps=1)


def test_a_clip_is_encoded_with_the_timeline_style_at_the_chosen_settings(programs, tmp_path):
    assert encode_ai_proxy(LocalWorker(), "/clips/a.mp4", ProxySettings(height=480, crf=36, fps=1.0)) == ENCODED
    argv = ffmpeg_calls(tmp_path)[0].split()
    assert "libx264" in argv and "veryfast" in argv
    assert argv[argv.index("-crf") + 1] == "36"
    assert "scale=-2:480,fps=1" in argv


def test_a_worker_batch_encodes_the_clip_on_the_worker(programs, fake_ssh):  # noqa: F811
    worker = make_worker(ffmpeg_path=str(programs / "ffmpeg"), ffprobe_path=str(programs / "ffprobe"))
    assert encode_ai_proxy(worker, "/Volumes/clips/a.mp4", ProxySettings()) == ENCODED
    assert fake_ssh.calls()  # the command went over ssh to the worker


def test_a_failed_encode_raises_and_keeps_nothing(programs, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_FFMPEG_FAIL", "1")
    cache = ProxyCache(str(tmp_path / "cache"))
    with pytest.raises(FfmpegError):
        ai_proxy_file(cache, worker=LocalWorker(), batch_id=1, source="/clips/a.mp4", fingerprint="1|1.0", settings=ProxySettings())
    assert cache.size() == 0


def test_a_clip_is_encoded_once_per_settings_and_each_setting_keeps_its_own_file(programs, tmp_path):
    cache = ProxyCache(str(tmp_path / "cache"))

    def proxy(settings):
        return ai_proxy_file(cache, worker=LocalWorker(), batch_id=1, source="/clips/a.mp4", fingerprint="1|1.0", settings=settings)

    fine = proxy(ProxySettings(height=720, crf=32))
    assert proxy(ProxySettings(height=720, crf=32)) == fine
    coarse = proxy(ProxySettings(height=240, crf=40))
    assert coarse != fine and os.path.isfile(fine) and os.path.isfile(coarse)
    assert len(ffmpeg_calls(tmp_path)) == 2


def test_a_changed_clip_is_encoded_again(programs, tmp_path):
    cache = ProxyCache(str(tmp_path / "cache"))
    first = ai_proxy_file(cache, worker=LocalWorker(), batch_id=1, source="/clips/a.mp4", fingerprint="1|1.0", settings=ProxySettings())
    second = ai_proxy_file(cache, worker=LocalWorker(), batch_id=1, source="/clips/a.mp4", fingerprint="9|2.0", settings=ProxySettings())
    assert first != second and len(ffmpeg_calls(tmp_path)) == 2
