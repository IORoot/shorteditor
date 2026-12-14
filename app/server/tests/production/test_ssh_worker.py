import json
import os
import sys
import time

import pytest

from collector_server.shared.ffmpeg import FfmpegError, FfmpegRunner
from collector_server.shared.worker import SshWorker, WorkerUnreachable
from tests.helpers import make_ssh_key_pem as make_pem

# A stand-in for the system ssh client. It logs its arguments, refuses the hosts named in FAKE_SSH_DOWN
# with ssh's own connection error code (255), and otherwise runs the remote command here, after splitting it
# the way a shell would. The command is exec'd, so killing this process kills the command too.
STAND_IN = f"""#!{sys.executable}
import json, os, shlex, sys
args = sys.argv[1:]
key_mode = None
if "-i" in args:
    key_mode = oct(os.stat(args[args.index("-i") + 1]).st_mode & 0o777)  # the key file must exist while ssh runs
with open(os.environ["FAKE_SSH_LOG"], "a") as log:
    log.write(json.dumps({{"args": args, "key_mode": key_mode}}) + "\\n")
host = args[-2].split("@", 1)[1]
if host in os.environ.get("FAKE_SSH_DOWN", "").split(","):
    print(f"ssh: connect to host {{host}} port 22: Connection refused", file=sys.stderr)
    sys.exit(255)
argv = shlex.split(args[-1])
os.execvp(argv[0], argv)
"""


class StandInSsh:
    def __init__(self, monkeypatch, bin_dir, log):
        self._monkeypatch, self._log = monkeypatch, log
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("FAKE_SSH_LOG", str(log))
        monkeypatch.setenv("FAKE_SSH_DOWN", "")

    def down(self, *hosts):
        self._monkeypatch.setenv("FAKE_SSH_DOWN", ",".join(hosts))

    def calls(self):
        if not self._log.exists():
            return []
        return [json.loads(line)["args"] for line in self._log.read_text().splitlines()]

    def key_modes(self):
        if not self._log.exists():
            return []
        return [json.loads(line)["key_mode"] for line in self._log.read_text().splitlines()]

    def hosts_tried(self):
        return [call[-2].split("@", 1)[1] for call in self.calls()]


@pytest.fixture
def fake_ssh(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    program = bin_dir / "ssh"
    program.write_text(STAND_IN)
    program.chmod(0o755)
    return StandInSsh(monkeypatch, bin_dir, tmp_path / "ssh.log")


def make_worker(addresses=("up.example",), **options):
    base = dict(user="andy", port=22, ffmpeg_path="/opt/homebrew/bin/ffmpeg", ffprobe_path="/opt/homebrew/bin/ffprobe")
    base.update(options)
    return SshWorker("ssh-1", addresses=list(addresses), **base)


def test_addresses_are_tried_in_order_and_the_one_that_answers_is_reported(fake_ssh):
    fake_ssh.down("lan.example")
    reported, lines = [], []
    code = make_worker(["lan.example", "tailnet.example"], on_connected=reported.append).run([sys.executable, "-c", "print('hi')"], lines.append)
    assert code == 0 and lines == ["hi"]
    assert reported == ["tailnet.example"]
    assert fake_ssh.hosts_tried() == ["lan.example", "tailnet.example", "tailnet.example"]  # probe LAN, probe Tailscale, run


def test_the_batch_mode_and_known_hosts_are_passed_to_ssh_with_the_key(fake_ssh):
    make_worker(key_text=lambda: make_pem(), known_hosts="/data/ssh_known_hosts").run([sys.executable, "-c", "pass"], lambda line: None)
    args = fake_ssh.calls()[-1]
    assert "-i" in args and "IdentitiesOnly=yes" in args
    assert "BatchMode=yes" in args
    assert "UserKnownHostsFile=/data/ssh_known_hosts" in args
    assert any(arg.startswith("ConnectTimeout=") for arg in args)
    assert any(arg.startswith("ServerAliveInterval=") for arg in args)
    assert args[-2] == "andy@up.example"


def test_the_key_reaches_ssh_as_a_private_file_that_is_removed_after_the_run(fake_ssh):
    make_worker(key_text=lambda: make_pem()).run([sys.executable, "-c", "pass"], lambda line: None)
    args = fake_ssh.calls()[-1]
    key_path = args[args.index("-i") + 1]
    assert fake_ssh.key_modes()[-1] == "0o600"  # what the stand-in saw while ssh was running
    assert not os.path.exists(key_path)


def test_the_ffmpeg_and_ffprobe_names_are_replaced_by_the_workers_paths(fake_ssh, tmp_path):
    ffmpeg, ffprobe = tmp_path / "remote-ffmpeg", tmp_path / "remote-ffprobe"
    for program in (ffmpeg, ffprobe):
        program.write_text('#!/bin/sh\necho "ran $0 $*"\n')
        program.chmod(0o755)
    worker = make_worker(ffmpeg_path=str(ffmpeg), ffprobe_path=str(ffprobe))
    lines = []
    worker.run(["/usr/local/bin/ffmpeg", "-i", "clip.mp4"], lines.append)
    worker.run(["/usr/local/bin/ffprobe", "-v", "error"], lines.append)
    assert lines == [f"ran {ffmpeg} -i clip.mp4", f"ran {ffprobe} -v error"]


def test_arguments_with_spaces_quotes_and_shell_characters_arrive_unchanged(fake_ssh):
    script = "import sys\nfor arg in sys.argv[1:]: print(arg)"
    tricky = "$(echo hi); `x` 'q' \"d\" \\n"
    lines = []
    make_worker().run([sys.executable, "-c", script, tricky, "two words"], lines.append)
    assert lines == [tricky, "two words"]


def test_output_lines_reach_the_callback_while_the_command_is_still_running(fake_ssh, tmp_path):
    go = tmp_path / "go"
    script = (
        "import os, time\n"
        "print('first', flush=True)\n"
        "for _ in range(500):\n"
        "    if os.path.exists(%r): break\n"
        "    time.sleep(0.02)\n"
        "print('second', flush=True)\n"
    ) % str(go)
    lines = []

    def on_line(line):
        lines.append(line)
        if line == "first":
            go.touch()  # the command only finishes once it has been heard

    make_worker().run([sys.executable, "-c", script], on_line)
    assert lines == ["first", "second"]


def test_stopping_ends_the_remote_process(fake_ssh):
    class Stop(Exception):
        pass

    pids = []

    def on_line(line):
        pids.append(int(line))
        raise Stop()

    script = "import os, time\nprint(os.getpid(), flush=True)\ntime.sleep(60)"
    with pytest.raises(Stop):
        make_worker().run([sys.executable, "-c", script], on_line)
    for _ in range(100):
        try:
            os.kill(pids[0], 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    raise AssertionError("the remote process is still running")


def test_every_address_refusing_is_worker_unreachable_not_an_ffmpeg_failure(fake_ssh):
    fake_ssh.down("lan.example", "tailnet.example")
    reported = []
    worker = make_worker(["lan.example", "tailnet.example"], on_connected=reported.append)
    with pytest.raises(WorkerUnreachable) as error:
        worker.run([sys.executable, "-c", "pass"], lambda line: None)
    assert not isinstance(error.value, FfmpegError)
    assert reported == []
    with pytest.raises(WorkerUnreachable):
        FfmpegRunner(worker, lambda line: None).run(["-i", "x"])


def test_losing_the_connection_during_a_run_is_worker_unreachable(fake_ssh):
    with pytest.raises(WorkerUnreachable):
        make_worker().run([sys.executable, "-c", "import sys; sys.exit(255)"], lambda line: None)


def test_ffmpeg_failing_on_the_worker_is_an_ffmpeg_failure_with_its_code(fake_ssh, tmp_path):
    ffmpeg = tmp_path / "remote-ffmpeg"
    ffmpeg.write_text("#!/bin/sh\necho 'bad input'\nexit 3\n")
    ffmpeg.chmod(0o755)
    with pytest.raises(FfmpegError) as error:
        FfmpegRunner(make_worker(ffmpeg_path=str(ffmpeg)), lambda line: None).run(["-i", "x"])
    assert error.value.code == 3 and error.value.tail == ["bad input"]


def test_a_run_records_the_address_that_answered_on_the_worker(fake_ssh, db):
    from collector_server.production.schema import ensure_schema
    from collector_server.production.wiring import build_worker_for
    from collector_server.production.worker_store import StoredWorkers, WorkerSettings, WorkerStore

    ensure_schema(db)
    store = WorkerStore(db)
    fake_ssh.down("lan.example")
    mac = store.add(WorkerSettings(name="Studio", addresses=["lan.example", "tailnet.example"], ssh_user="andy"))
    workers = StoredWorkers(store, build=build_worker_for(store, known_hosts=None))
    lines = []
    assert workers.worker(mac.id).run([sys.executable, "-c", "print('ok')"], lines.append) == 0
    assert lines == ["ok"]
    assert store.get(mac.id).last_address == "tailnet.example"
