from __future__ import annotations

import os
import re
import shlex
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from subprocess import DEVNULL, PIPE, STDOUT
from typing import ContextManager, Protocol

from .ssh_key import key_file


class Worker(Protocol):
    id: str

    def run(self, argv: list[str], on_line: Callable[[str], None]) -> int: ...


class Stopped(BaseException):
    """The running command was killed because its card was stopped or deleted. Not an Exception, so no stage takes it for its own failure."""


STOP_POLL_SECONDS = 0.5
_should_stop: ContextVar[Callable[[], bool] | None] = ContextVar("should_stop", default=None)


@contextmanager
def stop_when(check: Callable[[], bool]) -> Iterator[None]:
    """While this is open, a command or copy a worker runs on this thread is killed once check() is true, and raises Stopped."""
    token = _should_stop.set(check)
    try:
        yield
    finally:
        _should_stop.reset(token)


def stop_requested() -> bool:
    """Whether the card on this thread has been paused, stopped or deleted."""
    check = _should_stop.get()
    return bool(check and check())


@contextmanager
def _stoppable(process: subprocess.Popen) -> Iterator[None]:
    check = _should_stop.get()
    if check is None:
        yield
        return
    done, killed = threading.Event(), threading.Event()

    def watch() -> None:
        while True:
            if check():
                killed.set()
                process.kill()  # ssh's terminal closes with it, which hangs up the command on the worker
                return
            if done.wait(STOP_POLL_SECONDS):
                return

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield
    finally:
        done.set()
        watcher.join()
        if killed.is_set():
            process.wait()
            raise Stopped()  # whatever the kill broke is not the answer


class LocalWorker:
    """Runs commands on this computer. The argument list is never passed through a shell."""

    work_folder: str | None = None  # this computer has no work folder of its own

    def __init__(self, id: str = "local") -> None:
        self.id = id

    def run(self, argv: list[str], on_line: Callable[[str], None]) -> int:
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"
        )
        assert process.stdout is not None
        with _stoppable(process):
            try:
                for line in process.stdout:
                    on_line(line.rstrip("\n"))
            except BaseException:
                process.kill()  # nobody reads the pipe any more, so it would hang
                process.wait()
                raise
            return process.wait()


TERMINAL_CLOSING = re.compile(r"^Connection to \S+ closed\.$")  # what ssh prints when a forced terminal ends
CONNECT_TIMEOUT_SECONDS = 5  # ssh gives up on an address after this long
SSH_CONNECTION_ERROR = 255  # the exit code ssh uses for its own failures, not the remote command's


FALLBACK = "fallback"  # a "Run on" or source choice: the first worker in the Settings order that passes its check, else This computer


# What a check of a worker found. The reasons below are also results.
CHECK_OK = "ok"
PROGRAM_NOT_FOUND = "program_not_found"  # ffmpeg or ffprobe did not run at the path the worker has
WORK_FOLDER_UNUSABLE = "work_folder_unusable"  # the folder for process-on-worker copies cannot be used, or has too little room
# Why a worker could not be used.
UNREACHABLE = "unreachable"  # no address answered, or the connection dropped
KEY_REFUSED = "key_refused"  # the worker did not accept the SSH key
HOST_KEY_CHANGED = "host_key_changed"  # the worker's host key is not the one recorded, or none has been recorded yet


class WorkerUnreachable(Exception):
    """The worker could not be reached over SSH. Not an FFmpeg failure: the command never ran, or its connection dropped."""

    def __init__(self, message: str, reason: str = UNREACHABLE) -> None:
        super().__init__(message)
        self.reason = reason


class TransferError(Exception):
    """A raw copy to or from a worker came out short, long or unreadable. The partial file has been removed."""


def _last_line(text: bytes | str) -> str:
    lines = (text.decode(errors="replace") if isinstance(text, bytes) else text).strip().splitlines()
    return lines[-1] if lines else "no message from the worker"


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _reason_for(stderr: str) -> str:
    """What ssh's own error text says went wrong. The most specific reason wins."""
    if "REMOTE HOST IDENTIFICATION HAS CHANGED" in stderr or "Host key verification failed" in stderr:
        return HOST_KEY_CHANGED
    if "Permission denied" in stderr:
        return KEY_REFUSED
    return UNREACHABLE


# Raw transfers run on the worker with python3. The bytes go straight through the connection: no terminal, no text.
# A copy is only accepted when its byte count is the expected size; the .part file is removed on any failure.
FETCH_RAW_SCRIPT = """
import os, sys
path, expected = sys.argv[1], int(sys.argv[2])
try:
    with open(path, "rb") as file:
        if os.fstat(file.fileno()).st_size != expected:
            print("error: the worker's file is not " + str(expected) + " bytes", file=sys.stderr)
            sys.exit(3)
        out = sys.stdout.buffer
        while True:
            chunk = file.read(65536)
            if not chunk:
                break
            out.write(chunk)
        out.flush()
except OSError:
    print("error: unreadable", file=sys.stderr)
    sys.exit(2)
"""
SEND_RAW_SCRIPT = """
import os, sys
dest, expected = sys.argv[1], int(sys.argv[2])
part = dest + ".part"
received = 0
try:
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(part, "wb") as out:
        source = sys.stdin.buffer
        while True:
            chunk = source.read(65536)
            if not chunk:
                break
            out.write(chunk)
            received += len(chunk)
    if received != expected:
        raise ValueError("copy is " + str(received) + " bytes, expected " + str(expected))
    os.replace(part, dest)
except (OSError, ValueError) as error:
    if os.path.exists(part):
        os.remove(part)
    print("error: " + str(error), file=sys.stderr)
    sys.exit(2)
print("done: " + str(received))
"""
REMOVE_PART_SCRIPT = """
import os, sys
if os.path.exists(sys.argv[1]):
    os.remove(sys.argv[1])
"""
RAW_CHUNK = 64 * 1024


class SshWorker:
    """Runs commands on another computer with the system ssh client, trying its addresses in order.

    The argument list is quoted for the remote shell, so nothing in it is interpreted there. The ffmpeg and
    ffprobe programs are replaced by this worker's own paths. The first address that answers is reported to on_connected.
    """

    def __init__(self, id: str, *, addresses: list[str], user: str, port: int, ffmpeg_path: str, ffprobe_path: str, key_text: Callable[[], str | None] = lambda: None,
                 known_hosts: str | None = None, trust_new_host_key: bool = False,
                 on_connected: Callable[[str], None] = lambda address: None, on_unreachable: Callable[[str], None] = lambda reason: None,
                 work_folder: str | None = None) -> None:
        """trust_new_host_key is for Test connection only: it records a host key it has not seen before. Normal runs
        refuse any host key that is not already recorded, so the first check is the one that trusts the worker."""
        self.id = id
        self.work_folder = work_folder  # where a process-on-worker card keeps its copies there; None leaves it to the caller's default
        self._addresses, self._user, self._port = list(addresses), user, port
        self._programs = {"ffmpeg": ffmpeg_path, "ffprobe": ffprobe_path}
        self._key_text, self._known_hosts, self._trust_new = key_text, known_hosts, trust_new_host_key
        self._on_connected, self._on_unreachable = on_connected, on_unreachable

    def connect(self) -> str:
        """The first address that answers a login. Raises WorkerUnreachable when none does."""
        with self._key() as path:
            return self._connect(path)

    def run(self, argv: list[str], on_line: Callable[[str], None]) -> int:
        with self._key() as path:
            address = self._connect(path)
            command = " ".join(shlex.quote(part) for part in self._remote_argv(argv))
            process = subprocess.Popen(self._ssh_argv(address, command, path, tty=True), stdin=DEVNULL, stdout=PIPE, stderr=STDOUT, text=True, errors="replace")
            assert process.stdout is not None
            with _stoppable(process):
                try:
                    for line in process.stdout:
                        text = line.rstrip("\r\n")  # a terminal ends lines with CR LF
                        if TERMINAL_CLOSING.match(text):
                            continue  # ssh's own goodbye, not the command's output: a length probe would read it as the answer
                        on_line(text)
                except BaseException:
                    process.kill()  # ends ssh; with a terminal, the remote command gets a hang-up too
                    process.wait()
                    raise
                code = process.wait()
            # 255 is ssh's own error code, but a remote command can exit 255 too. It is a lost connection only if
            # the worker no longer answers, so a separate login checks.
            if code == SSH_CONNECTION_ERROR and self._login_fails(address, path):
                self._on_unreachable(UNREACHABLE)
                raise WorkerUnreachable(f"the connection to {address} was lost")
        return code

    def send_raw(self, local_path: str, remote_path: str, expected_size: int) -> None:
        """Copies a local file to the worker as raw bytes over this worker's connection. The file appears at remote_path
        only when the worker has received exactly expected_size bytes. A short or long copy is removed on the worker and
        raises TransferError; a worker that cannot be reached raises WorkerUnreachable."""
        with self._key() as path:
            address = self._connect(path)
            try:
                source = open(local_path, "rb")
            except OSError as error:
                raise TransferError(f"the file to send cannot be read: {error.strerror}") from error
            with source:
                command = " ".join(shlex.quote(part) for part in ["python3", "-c", SEND_RAW_SCRIPT, remote_path, str(expected_size)])
                process = subprocess.Popen(self._ssh_argv(address, command, path), stdin=source, stdout=PIPE, stderr=PIPE)
                with _stoppable(process):
                    output, errors = process.communicate()  # stdin is the file itself: the bytes never pass through this process
            try:
                code = self._transfer_code(process.returncode, address, path)
            except WorkerUnreachable:
                self._remove_remote_part(address, path, remote_path + ".part")  # best effort: the worker may be back by the time it is asked
                raise
            if code != 0 or output.decode(errors="replace").strip() != f"done: {expected_size}":
                self._remove_remote_part(address, path, remote_path + ".part")
                raise TransferError(f"the copy to the worker did not arrive whole ({_last_line(errors)})")

    def _remove_remote_part(self, address: str, key_path: str | None, part_path: str) -> None:
        """Best effort: removes a partial copy from the worker over a fresh connection. If the worker cannot be reached,
        nothing is removed now; the partial copy is never renamed into place, and the next copy overwrites it."""
        command = " ".join(shlex.quote(item) for item in ["python3", "-c", REMOVE_PART_SCRIPT, part_path])
        try:
            subprocess.run(self._ssh_argv(address, command, key_path), stdin=DEVNULL, capture_output=True, timeout=CONNECT_TIMEOUT_SECONDS * 3)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def fetch_raw(self, remote_path: str, local_path: str, expected_size: int) -> None:
        """Copies a file from the worker to this computer as raw bytes over this worker's connection. The file appears at
        local_path only when exactly expected_size bytes arrive. A short or long copy is removed and raises TransferError;
        a worker that cannot be reached raises WorkerUnreachable."""
        os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
        part = local_path + ".part"
        with self._key() as path:
            address = self._connect(path)
            command = " ".join(shlex.quote(item) for item in ["python3", "-c", FETCH_RAW_SCRIPT, remote_path, str(expected_size)])
            process = subprocess.Popen(self._ssh_argv(address, command, path), stdin=DEVNULL, stdout=PIPE, stderr=PIPE)
            assert process.stdout is not None
            received, finished = 0, False
            try:
                with _stoppable(process):
                    with open(part, "wb") as out:
                        while True:
                            chunk = process.stdout.read(RAW_CHUNK)
                            if not chunk:
                                break
                            out.write(chunk)
                            received += len(chunk)
                    errors = process.stderr.read() if process.stderr else b""
                    code = self._transfer_code(process.wait(), address, path)
                    if code != 0 or received != expected_size:
                        raise TransferError(f"the copy from the worker is {received} bytes, expected {expected_size} ({_last_line(errors)})")
                    os.replace(part, local_path)
                    finished = True
            finally:
                if not finished:
                    process.kill()  # ends ssh if it is still sending
                    process.wait()
                    _remove_quietly(part)

    def _transfer_code(self, code: int, address: str, key_path: str | None) -> int:
        """A lost connection is WorkerUnreachable, as for a run. Any other exit code is the remote command's."""
        if code == SSH_CONNECTION_ERROR and self._login_fails(address, key_path):
            self._on_unreachable(UNREACHABLE)
            raise WorkerUnreachable(f"the connection to {address} was lost")
        return code

    def _login_fails(self, address: str, key_path: str | None) -> bool:
        probe = subprocess.run(self._ssh_argv(address, "true", key_path), stdin=DEVNULL, capture_output=True, timeout=CONNECT_TIMEOUT_SECONDS * 3)
        return probe.returncode != 0

    def _key(self) -> ContextManager[str | None]:
        """The key for one use: a private file while ssh needs it, or nothing when there is no key source."""
        text = self._key_text()
        return key_file(text) if text else nullcontext()

    def _connect(self, key_path: str | None) -> str:
        problems, reasons = [], []
        for address in self._addresses:
            try:
                result = subprocess.run(self._ssh_argv(address, "true", key_path), stdin=DEVNULL, capture_output=True, text=True, errors="replace", timeout=CONNECT_TIMEOUT_SECONDS * 3)
            except subprocess.TimeoutExpired:
                problems.append(f"{address} did not answer")
                reasons.append(UNREACHABLE)
                continue
            if result.returncode == 0:
                self._on_connected(address)
                return address
            problems.append(f"{address}: {(result.stderr.strip().splitlines() or ['no answer'])[-1]}")
            reasons.append(_reason_for(result.stderr))
        if not problems:
            raise WorkerUnreachable("the worker has no addresses")
        reason = next((r for r in (HOST_KEY_CHANGED, KEY_REFUSED) if r in reasons), UNREACHABLE)
        message = "no address answered (" + "; ".join(problems) + ")"
        if reason == HOST_KEY_CHANGED:
            message = "the worker's host key is not the one recorded (" + "; ".join(problems) + "). Run Test connection to record it"
        elif reason == KEY_REFUSED:
            message = "the worker refused the SSH key (" + "; ".join(problems) + ")"
        self._on_unreachable(reason)
        raise WorkerUnreachable(message, reason)

    def _remote_argv(self, argv: list[str]) -> list[str]:
        return [self._programs.get(os.path.basename(argv[0]), argv[0]), *argv[1:]]

    def _ssh_argv(self, address: str, command: str, key_path: str | None = None, *, tty: bool = False) -> list[str]:
        args = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={CONNECT_TIMEOUT_SECONDS}", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
                "-o", f"StrictHostKeyChecking={'accept-new' if self._trust_new else 'yes'}", "-p", str(self._port)]
        if self._known_hosts:
            args += ["-o", f"UserKnownHostsFile={self._known_hosts}"]
        if key_path:
            args += ["-i", key_path, "-o", "IdentitiesOnly=yes"]
        if tty:
            args.append("-tt")  # a terminal, so that ending ssh hangs up the remote command
        return [*args, f"{self._user}@{address}", command]
