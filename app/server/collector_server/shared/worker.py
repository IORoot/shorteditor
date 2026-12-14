from __future__ import annotations

import os
import re
import shlex
import subprocess
from collections.abc import Callable
from contextlib import nullcontext
from subprocess import DEVNULL, PIPE, STDOUT
from typing import ContextManager, Protocol

from .ssh_key import key_file


class Worker(Protocol):
    id: str

    def run(self, argv: list[str], on_line: Callable[[str], None]) -> int: ...


class LocalWorker:
    """Runs commands on this computer. The argument list is never passed through a shell."""

    def __init__(self, id: str = "local") -> None:
        self.id = id

    def run(self, argv: list[str], on_line: Callable[[str], None]) -> int:
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"
        )
        assert process.stdout is not None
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


# What a check of a worker found. The reasons below are also results.
CHECK_OK = "ok"
PROGRAM_NOT_FOUND = "program_not_found"  # ffmpeg or ffprobe did not run at the path the worker has
# Why a worker could not be used.
UNREACHABLE = "unreachable"  # no address answered, or the connection dropped
KEY_REFUSED = "key_refused"  # the worker did not accept the SSH key
HOST_KEY_CHANGED = "host_key_changed"  # the worker's host key is not the one recorded, or none has been recorded yet


class WorkerUnreachable(Exception):
    """The worker could not be reached over SSH. Not an FFmpeg failure: the command never ran, or its connection dropped."""

    def __init__(self, message: str, reason: str = UNREACHABLE) -> None:
        super().__init__(message)
        self.reason = reason


def _reason_for(stderr: str) -> str:
    """What ssh's own error text says went wrong. The most specific reason wins."""
    if "REMOTE HOST IDENTIFICATION HAS CHANGED" in stderr or "Host key verification failed" in stderr:
        return HOST_KEY_CHANGED
    if "Permission denied" in stderr:
        return KEY_REFUSED
    return UNREACHABLE


class SshWorker:
    """Runs commands on another computer with the system ssh client, trying its addresses in order.

    The argument list is quoted for the remote shell, so nothing in it is interpreted there. The ffmpeg and
    ffprobe programs are replaced by this worker's own paths. The first address that answers is reported to on_connected.
    """

    def __init__(self, id: str, *, addresses: list[str], user: str, port: int, ffmpeg_path: str, ffprobe_path: str, key_text: Callable[[], str | None] = lambda: None,
                 known_hosts: str | None = None, trust_new_host_key: bool = False,
                 on_connected: Callable[[str], None] = lambda address: None, on_unreachable: Callable[[str], None] = lambda reason: None) -> None:
        """trust_new_host_key is for Test connection only: it records a host key it has not seen before. Normal runs
        refuse any host key that is not already recorded, so the first check is the one that trusts the worker."""
        self.id = id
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
