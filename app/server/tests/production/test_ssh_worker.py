import json
import os
import sys
import time

import pytest

from collector_server.shared.ffmpeg import FfmpegError, FfmpegRunner
import collector_server.shared.worker as worker_module
from collector_server.shared.worker import LocalWorker, SshWorker, Stopped, TransferError, WorkerUnreachable, stop_when
from tests.helpers import make_ssh_key_pem as make_pem

# A stand-in for the system ssh client. It logs its arguments, refuses the hosts named in FAKE_SSH_DOWN
# with ssh's own connection error code (255), and otherwise runs the remote command here, after splitting it
# the way a shell would. The command is exec'd, so killing this process kills the command too.
STAND_IN = f"""#!{sys.executable}
import json, os, shlex, subprocess, sys
args = sys.argv[1:]


def option(name):
    values = [arg.split("=", 1)[1] for arg in args if arg.startswith(name + "=")]
    return values[-1] if values else None


key_mode = None
if "-i" in args:
    key_mode = oct(os.stat(args[args.index("-i") + 1]).st_mode & 0o777)  # the key file must exist while ssh runs
key_text = open(args[args.index("-i") + 1]).read() if "-i" in args else None
with open(os.environ["FAKE_SSH_LOG"], "a") as log:
    log.write(json.dumps({{"args": args, "key_mode": key_mode, "key_text": key_text}}) + "\\n")
host = args[-2].split("@", 1)[1]
counter = os.environ.get("FAKE_SSH_REFUSE_NEXT")  # a counter file: logins are refused while it holds a number above 0
if counter and os.path.exists(counter) and int(open(counter).read() or 0) > 0:
    open(counter, "w").write(str(int(open(counter).read()) - 1))
    print(f"ssh: connect to host {{host}} port 22: Connection refused", file=sys.stderr)
    sys.exit(255)
flag = os.environ.get("FAKE_SSH_DOWN_FLAG")  # a file the remote side can create to drop the connection mid-run
if host in os.environ.get("FAKE_SSH_DOWN", "").split(",") or (flag and os.path.exists(flag)):
    print(f"ssh: connect to host {{host}} port 22: Connection refused", file=sys.stderr)
    sys.exit(255)
if os.environ.get("FAKE_SSH_KEY_REFUSED"):
    print("Permission denied (publickey).", file=sys.stderr)
    sys.exit(255)
known_file = option("UserKnownHostsFile")
if known_file:  # the host key is recorded on first use only when accept-new is asked for, and a changed key is refused
    current = os.environ.get("FAKE_SSH_HOST_KEY", "key-1")
    known = {{}}
    if os.path.exists(known_file):
        known = dict(line.split() for line in open(known_file).read().splitlines() if line.strip())
    if host in known and known[host] != current:
        print("@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED @@@", file=sys.stderr)
        sys.exit(255)
    if host not in known:
        if option("StrictHostKeyChecking") != "accept-new":
            print("Host key verification failed.", file=sys.stderr)
            sys.exit(255)
        with open(known_file, "a") as file:
            file.write(f"{{host}} {{current}}\\n")
argv = shlex.split(args[-1])
if os.environ.get("FAKE_SSH_FREE") and argv[3:4] == ["free"]:  # the worker's free-space answer, faked for a test
    print("result: " + os.environ["FAKE_SSH_FREE"])
    sys.exit(0)
if os.environ.get("FAKE_SSH_TTY_CLOSE") and "-tt" in args:  # a terminal session ends with ssh's own closing line
    code = subprocess.run(argv).returncode
    print(f"Connection to {{host}} closed.")
    sys.exit(code)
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

    def key_texts(self):
        """The key each ssh call was given, as the stand-in read it while ssh ran."""
        if not self._log.exists():
            return []
        return [json.loads(line)["key_text"] for line in self._log.read_text().splitlines()]

    def hosts_tried(self):
        return [call[-2].split("@", 1)[1] for call in self.calls()]

    def free_space(self, free):
        """The free space every worker reports, in bytes, for a free-space question."""
        self._monkeypatch.setenv("FAKE_SSH_FREE", str(free))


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


def test_the_batch_mode_and_known_hosts_are_passed_to_ssh_with_the_key(fake_ssh, tmp_path):
    known = str(tmp_path / "ssh_known_hosts")  # the key was recorded by an earlier Test connection
    (tmp_path / "ssh_known_hosts").write_text("up.example key-1\n")
    make_worker(key_text=lambda: make_pem(), known_hosts=known).run([sys.executable, "-c", "pass"], lambda line: None)
    args = fake_ssh.calls()[-1]
    assert "-i" in args and "IdentitiesOnly=yes" in args
    assert "BatchMode=yes" in args
    assert f"UserKnownHostsFile={known}" in args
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


def test_the_closing_line_of_a_terminal_session_is_not_reported_as_output(fake_ssh, monkeypatch):
    monkeypatch.setenv("FAKE_SSH_TTY_CLOSE", "1")  # the real client prints this line when a forced terminal ends
    lines = []
    make_worker().run([sys.executable, "-c", "print('12.5')"], lines.append)
    assert lines == ["12.5"]  # a length probe reads the last line, so this line must not follow it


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


def test_losing_the_connection_during_a_run_is_worker_unreachable(fake_ssh, tmp_path, monkeypatch):
    flag = tmp_path / "dropped"
    monkeypatch.setenv("FAKE_SSH_DOWN_FLAG", str(flag))  # the remote side drops the connection, then ends
    script = f"import sys, pathlib; pathlib.Path({str(flag)!r}).touch(); sys.exit(255)"
    with pytest.raises(WorkerUnreachable):
        make_worker().run([sys.executable, "-c", script], lambda line: None)


def test_a_remote_command_exiting_255_on_a_live_connection_is_an_ffmpeg_failure(fake_ssh, tmp_path):
    ffmpeg = tmp_path / "remote-ffmpeg"
    ffmpeg.write_text("#!/bin/sh\necho boom\nexit 255\n")
    ffmpeg.chmod(0o755)
    with pytest.raises(FfmpegError) as error:
        FfmpegRunner(make_worker(ffmpeg_path=str(ffmpeg)), lambda line: None).run(["-i", "x"])
    assert error.value.code == 255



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


RAW_BYTES = bytes(range(256)) * 400 + b"\r\n\x00\x1b[0m\n"  # every byte value, CR LF pairs and NULs: a text channel would mangle these


def test_a_file_is_sent_to_the_worker_as_raw_bytes(fake_ssh, tmp_path):
    source, remote = tmp_path / "source.mp4", tmp_path / "worker" / "clip.mp4"
    source.write_bytes(RAW_BYTES)
    make_worker().send_raw(str(source), str(remote), len(RAW_BYTES))
    assert remote.read_bytes() == RAW_BYTES
    assert not (tmp_path / "worker" / "clip.mp4.part").exists()


def test_a_file_is_fetched_from_the_worker_as_raw_bytes(fake_ssh, tmp_path):
    remote, local = tmp_path / "remote.mp4", tmp_path / "copies" / "remote.mp4"
    remote.write_bytes(RAW_BYTES)
    make_worker().fetch_raw(str(remote), str(local), len(RAW_BYTES))
    assert local.read_bytes() == RAW_BYTES
    assert not (tmp_path / "copies" / "remote.mp4.part").exists()


def test_a_short_send_is_rejected_and_no_partial_file_is_left_on_the_worker(fake_ssh, tmp_path):
    source, remote = tmp_path / "source.mp4", tmp_path / "worker" / "clip.mp4"
    source.write_bytes(RAW_BYTES)
    with pytest.raises(TransferError):
        make_worker().send_raw(str(source), str(remote), len(RAW_BYTES) + 1000)  # the source is shorter than the size expected
    assert not remote.exists() and not (tmp_path / "worker" / "clip.mp4.part").exists()


def test_a_long_send_is_rejected_and_no_partial_file_is_left_on_the_worker(fake_ssh, tmp_path):
    source, remote = tmp_path / "source.mp4", tmp_path / "worker" / "clip.mp4"
    source.write_bytes(RAW_BYTES)
    with pytest.raises(TransferError):
        make_worker().send_raw(str(source), str(remote), len(RAW_BYTES) - 1)
    assert not remote.exists() and not (tmp_path / "worker" / "clip.mp4.part").exists()


def test_a_worker_file_that_is_not_the_expected_size_is_not_fetched(fake_ssh, tmp_path):
    remote, local = tmp_path / "remote.mp4", tmp_path / "copies" / "remote.mp4"
    remote.write_bytes(RAW_BYTES)
    with pytest.raises(TransferError):
        make_worker().fetch_raw(str(remote), str(local), len(RAW_BYTES) * 2)
    assert not local.exists() and not (tmp_path / "copies" / "remote.mp4.part").exists()


def test_a_raw_transfer_to_an_unreachable_worker_is_worker_unreachable(fake_ssh, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(RAW_BYTES)
    fake_ssh.down("up.example")
    with pytest.raises(WorkerUnreachable):
        make_worker().send_raw(str(source), str(tmp_path / "clip.mp4"), len(RAW_BYTES))
    with pytest.raises(WorkerUnreachable):
        make_worker().fetch_raw(str(source), str(tmp_path / "copy.mp4"), len(RAW_BYTES))


def test_raw_transfers_use_the_worker_key_host_key_and_address_order(fake_ssh, tmp_path):
    known = tmp_path / "ssh_known_hosts"
    known.write_text("tailnet.example key-1\n")
    source = tmp_path / "source.mp4"
    source.write_bytes(RAW_BYTES)
    fake_ssh.down("lan.example")
    reported = []
    worker = make_worker(["lan.example", "tailnet.example"], key_text=lambda: make_pem(), known_hosts=str(known), on_connected=reported.append)
    worker.send_raw(str(source), str(tmp_path / "clip.mp4"), len(RAW_BYTES))
    assert reported == ["tailnet.example"]
    args = fake_ssh.calls()[-1]
    assert "BatchMode=yes" in args and "StrictHostKeyChecking=yes" in args
    assert f"UserKnownHostsFile={known}" in args and "IdentitiesOnly=yes" in args
    assert fake_ssh.key_modes()[-1] == "0o600"
    assert not os.path.exists(args[args.index("-i") + 1])  # the key file is removed after the transfer


def test_a_raw_transfer_to_a_worker_with_no_recorded_host_key_is_refused(fake_ssh, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(RAW_BYTES)
    with pytest.raises(WorkerUnreachable) as error:
        make_worker(known_hosts=str(tmp_path / "empty_known_hosts")).send_raw(str(source), str(tmp_path / "clip.mp4"), len(RAW_BYTES))
    assert error.value.reason == "host_key_changed"
    assert not (tmp_path / "clip.mp4").exists()


# The remote side of a stream that drops partway: it moves one chunk, then ends without any clean-up. "killed" is the
# remote process dying; "dropped" is the connection ending, which ssh reports as exit code 255.
DROP_SEND_SCRIPT = """
import os, signal, sys
os.makedirs(os.path.dirname(os.path.abspath(sys.argv[1])), exist_ok=True)
with open(sys.argv[1] + ".part", "wb") as out:
    out.write(sys.stdin.buffer.read(65536))
    out.flush()
{ending}
"""
DROP_FETCH_SCRIPT = """
import os, signal, sys
with open(sys.argv[1], "rb") as file:
    sys.stdout.buffer.write(file.read(65536))
sys.stdout.buffer.flush()
{ending}
"""
KILLED = "os.kill(os.getpid(), signal.SIGKILL)"


def dropped(flag):
    """The ending that drops the connection: the worker then refuses logins (through FAKE_SSH_DOWN_FLAG)."""
    return f"open({str(flag)!r}, 'w').close()\nos._exit(255)"


def dropped_once(counter):
    """The ending that drops the connection once: the next login is refused, then the worker answers again."""
    return f"open({str(counter)!r}, 'w').write('1')\nos._exit(255)"


def test_a_send_dropped_with_the_worker_unreachable_removes_its_partial_copy_once_the_worker_answers(fake_ssh, tmp_path, monkeypatch):
    source, worker_dir = tmp_path / "source.mp4", tmp_path / "worker"
    source.write_bytes(RAW_BYTES)
    counter = tmp_path / "refuse-next"
    monkeypatch.setattr(worker_module, "SEND_RAW_SCRIPT", DROP_SEND_SCRIPT.format(ending=dropped_once(counter)))
    monkeypatch.setenv("FAKE_SSH_REFUSE_NEXT", str(counter))  # the probe after the drop is refused; the cleanup login is not
    with pytest.raises(WorkerUnreachable):
        make_worker().send_raw(str(source), str(worker_dir / "clip.mp4"), len(RAW_BYTES))
    assert not (worker_dir / "clip.mp4").exists()
    assert not (worker_dir / "clip.mp4.part").exists()  # the partial copy is removed on this path too, not left for the next run


def test_a_send_whose_stream_drops_partway_leaves_no_partial_file_on_the_worker(fake_ssh, tmp_path, monkeypatch):
    source, worker_dir = tmp_path / "source.mp4", tmp_path / "worker"
    source.write_bytes(RAW_BYTES)
    monkeypatch.setattr(worker_module, "SEND_RAW_SCRIPT", DROP_SEND_SCRIPT.format(ending=KILLED))
    with pytest.raises(TransferError):
        make_worker().send_raw(str(source), str(worker_dir / "clip.mp4"), len(RAW_BYTES))
    assert (worker_dir / "clip.mp4.part").exists() is False  # removed over a fresh connection, not left for the next run
    assert not (worker_dir / "clip.mp4").exists()


def test_a_send_dropped_with_the_worker_gone_never_lands_under_its_name_and_the_retry_leaves_nothing(fake_ssh, tmp_path, monkeypatch):
    source, worker_dir = tmp_path / "source.mp4", tmp_path / "worker"
    source.write_bytes(RAW_BYTES)
    flag = tmp_path / "dropped"
    working_script = worker_module.SEND_RAW_SCRIPT
    monkeypatch.setattr(worker_module, "SEND_RAW_SCRIPT", DROP_SEND_SCRIPT.format(ending=dropped(flag)))
    monkeypatch.setenv("FAKE_SSH_DOWN_FLAG", str(flag))  # once the drop has happened, the worker refuses logins
    with pytest.raises(WorkerUnreachable):
        make_worker().send_raw(str(source), str(worker_dir / "clip.mp4"), len(RAW_BYTES))
    assert not (worker_dir / "clip.mp4").exists()
    flag.unlink()  # the worker is back
    monkeypatch.setattr(worker_module, "SEND_RAW_SCRIPT", working_script)
    make_worker().send_raw(str(source), str(worker_dir / "clip.mp4"), len(RAW_BYTES))
    assert (worker_dir / "clip.mp4").read_bytes() == RAW_BYTES
    assert not (worker_dir / "clip.mp4.part").exists()


def test_a_fetch_whose_stream_drops_partway_leaves_no_partial_file_here(fake_ssh, tmp_path, monkeypatch):
    remote, local = tmp_path / "remote.mp4", tmp_path / "copies" / "remote.mp4"
    remote.write_bytes(RAW_BYTES)
    monkeypatch.setattr(worker_module, "FETCH_RAW_SCRIPT", DROP_FETCH_SCRIPT.format(ending=KILLED))
    with pytest.raises(TransferError):
        make_worker().fetch_raw(str(remote), str(local), len(RAW_BYTES))
    assert not local.exists() and not (tmp_path / "copies" / "remote.mp4.part").exists()


def test_a_fetch_dropped_with_the_worker_gone_leaves_no_partial_file_here(fake_ssh, tmp_path, monkeypatch):
    remote, local = tmp_path / "remote.mp4", tmp_path / "copies" / "remote.mp4"
    remote.write_bytes(RAW_BYTES)
    flag = tmp_path / "dropped"
    monkeypatch.setattr(worker_module, "FETCH_RAW_SCRIPT", DROP_FETCH_SCRIPT.format(ending=dropped(flag)))
    monkeypatch.setenv("FAKE_SSH_DOWN_FLAG", str(flag))
    with pytest.raises(WorkerUnreachable):
        make_worker().fetch_raw(str(remote), str(local), len(RAW_BYTES))
    assert not local.exists() and not (tmp_path / "copies" / "remote.mp4.part").exists()


SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]


@pytest.mark.parametrize("make", [LocalWorker, make_worker], ids=["local", "ssh"])
def test_a_running_command_is_killed_when_its_card_stops(fake_ssh, make):
    worker, started = make(), time.monotonic()
    with pytest.raises(Stopped), stop_when(lambda: time.monotonic() - started > 0.3):
        worker.run(SLEEP, lambda line: None)
    assert time.monotonic() - started < 10


def test_a_copy_of_a_stopped_card_is_not_taken(fake_ssh, tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"x" * 100)
    with stop_when(lambda: True):
        with pytest.raises(Stopped):
            make_worker().send_raw(str(source), str(tmp_path / "there.mp4"), 100)
        with pytest.raises(Stopped):
            make_worker().fetch_raw(str(source), str(tmp_path / "back.mp4"), 100)
    assert not (tmp_path / "back.mp4").exists() and not (tmp_path / "back.mp4.part").exists()
