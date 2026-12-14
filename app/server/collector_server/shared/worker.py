from __future__ import annotations

import os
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


CONNECT_TIMEOUT_SECONDS = 5  # ssh gives up on an address after this long
SSH_CONNECTION_ERROR = 255  # the exit code ssh uses for its own failures, not the remote command's


class WorkerUnreachable(Exception):
    """The worker could not be reached over SSH: no address answered, or the connection dropped. Not an FFmpeg failure."""


class SshWorker:
    """Runs commands on another computer with the system ssh client, trying its addresses in order.

    The argument list is quoted for the remote shell, so nothing in it is interpreted there. The ffmpeg and
    ffprobe programs are replaced by this worker's own paths. The first address that answers is reported to on_connected.
    """

    def __init__(self, id: str, *, addresses: list[str], user: str, port: int, ffmpeg_path: str, ffprobe_path: str, key_text: Callable[[], str | None] = lambda: None,
                 known_hosts: str | None = None, on_connected: Callable[[str], None] = lambda address: None) -> None:
        self.id = id
        self._addresses, self._user, self._port = list(addresses), user, port
        self._programs = {"ffmpeg": ffmpeg_path, "ffprobe": ffprobe_path}
        self._key_text, self._known_hosts, self._on_connected = key_text, known_hosts, on_connected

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
                    on_line(line.rstrip("\r\n"))  # a terminal ends lines with CR LF
            except BaseException:
                process.kill()  # ends ssh; with a terminal, the remote command gets a hang-up too
                process.wait()
                raise
            code = process.wait()
        if code == SSH_CONNECTION_ERROR:
            raise WorkerUnreachable(f"the connection to {address} was lost")
        return code

    def _key(self) -> ContextManager[str | None]:
        """The key for one use: a private file while ssh needs it, or nothing when there is no key source."""
        text = self._key_text()
        return key_file(text) if text else nullcontext()

    def _connect(self, key_path: str | None) -> str:
        problems = []
        for address in self._addresses:
            try:
                result = subprocess.run(self._ssh_argv(address, "true", key_path), stdin=DEVNULL, capture_output=True, text=True, errors="replace", timeout=CONNECT_TIMEOUT_SECONDS * 3)
            except subprocess.TimeoutExpired:
                problems.append(f"{address} did not answer")
                continue
            if result.returncode == 0:
                self._on_connected(address)
                return address
            problems.append(f"{address}: {(result.stderr.strip().splitlines() or ['no answer'])[-1]}")
        raise WorkerUnreachable("no address answered (" + "; ".join(problems) + ")" if problems else "the worker has no addresses")

    def _remote_argv(self, argv: list[str]) -> list[str]:
        return [self._programs.get(os.path.basename(argv[0]), argv[0]), *argv[1:]]

    def _ssh_argv(self, address: str, command: str, key_path: str | None = None, *, tty: bool = False) -> list[str]:
        args = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={CONNECT_TIMEOUT_SECONDS}", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
                "-o", "StrictHostKeyChecking=accept-new", "-p", str(self._port)]
        if self._known_hosts:
            args += ["-o", f"UserKnownHostsFile={self._known_hosts}"]
        if key_path:
            args += ["-i", key_path, "-o", "IdentitiesOnly=yes"]
        if tty:
            args.append("-tt")  # a terminal, so that ending ssh hangs up the remote command
        return [*args, f"{self._user}@{address}", command]
