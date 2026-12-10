from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from collector_server.shared.camel_model import CamelModel

HELPER_SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apple_helper", "classify.swift")
NOT_MACOS_REASON = "Apple Vision runs on macOS only"
MISSING_TOOLS_REASON = "Apple Vision needs the Xcode command line tools. Install them with xcode-select --install"
TOOL_CHECK_SECONDS = 20  # asking xcrun where the compiler is
COMPILE_SECONDS = 300  # the most the first compile may take
CLASSIFY_SECONDS = 30  # the most one picture may take
COMPILE_RETRY_SECONDS = 300  # after a compile that failed, the next try waits this long, so a broken toolchain is not rebuilt for every file
MAX_MESSAGE_CHARS = 300  # of a compiler or helper message that is shown to the user


class AppleAvailability(CamelModel):
    """Whether Apple Vision can be used on this machine, and when it cannot, why (a message for the user)."""

    available: bool
    reason: str | None = None


class AppleVisionUnavailable(Exception):
    """Apple Vision cannot be used on this machine, and will not work for the next picture either. The message is for the user."""


class AppleVisionFailed(Exception):
    """Apple Vision could not classify this one picture. The message is for the user."""


# Runs a command like subprocess.run does: run(args, capture_output=True, text=True, timeout=seconds) -> an object with returncode, stdout and stderr.
Run = Callable[..., Any]


@dataclass(frozen=True)
class _CompileFailure:
    message: str
    at: float


class AppleVision:
    """Apple's built-in image classifier (macOS only), reached through a small Swift program kept in the repo (apple_helper/classify.swift).

    The program is compiled with swiftc the first time it is needed, into the cache folder, and reused while it is newer than its source.
    Each picture is classified by running it once. Everything happens on this Mac: nothing is sent anywhere."""

    def __init__(
        self, cache_folder: str, *, run: Run = subprocess.run, platform: str = sys.platform, source: str = HELPER_SOURCE, now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._folder, self._run, self._platform, self._source, self._now = cache_folder, run, platform, source, now
        self._binary = os.path.join(cache_folder, "classify")
        self._compiler_path: str | None = None  # kept once found
        self._failure: _CompileFailure | None = None
        self._lock = threading.Lock()  # one compile at a time, however many files are being tagged

    def availability(self) -> AppleAvailability:
        """Whether classify can work: on macOS, with a built helper that is up to date or a compiler to build one. Builds nothing."""
        if self._platform != "darwin":
            return AppleAvailability(available=False, reason=NOT_MACOS_REASON)
        if self._recent_failure() is not None:
            return AppleAvailability(available=False, reason=self._recent_failure().message)  # type: ignore[union-attr]
        if self._is_built() or self._compiler() is not None:
            return AppleAvailability(available=True)
        return AppleAvailability(available=False, reason=MISSING_TOOLS_REASON)

    def available(self) -> bool:
        return self.availability().available

    def classify(self, image_path: str) -> list[tuple[str, float]]:
        """Every label Apple gives the picture, with its confidence (0 to 1), in the order Apple returns them.
        Raises AppleVisionUnavailable when it cannot be used at all, and AppleVisionFailed when this picture could not be classified."""
        binary = self._built()
        try:
            result = self._run([binary, image_path], capture_output=True, text=True, timeout=CLASSIFY_SECONDS)
        except subprocess.TimeoutExpired as error:
            raise AppleVisionFailed("Apple Vision took too long to classify that picture") from error
        except OSError as error:  # the helper is gone, or cannot be started
            raise AppleVisionUnavailable("Apple Vision could not be started. Its helper program is missing or cannot run") from error
        if result.returncode != 0:
            raise AppleVisionFailed(f"Apple Vision could not classify that picture: {_short(result.stderr)}")
        return _labels(result.stdout)

    # ---- the helper program ---------------------------------------------------------------------------------------------

    def _is_built(self) -> bool:
        try:
            return os.path.getmtime(self._binary) >= os.path.getmtime(self._source)
        except OSError:
            return False

    def _compiler(self) -> str | None:
        """The path of swiftc as xcrun reports it (xcrun fails when the command line tools are not installed, where /usr/bin/swiftc only looks present), or None."""
        if self._compiler_path is not None:
            return self._compiler_path
        try:
            result = self._run(["xcrun", "--find", "swiftc"], capture_output=True, text=True, timeout=TOOL_CHECK_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            return None
        path = str(result.stdout).strip()
        if result.returncode != 0 or not path:
            return None
        self._compiler_path = path
        return path

    def _recent_failure(self) -> _CompileFailure | None:
        failure = self._failure
        return failure if failure is not None and self._now() - failure.at < COMPILE_RETRY_SECONDS else None

    def _built(self) -> str:
        """The path of an up-to-date helper, compiling it first when needed. Raises AppleVisionUnavailable."""
        if self._platform != "darwin":
            raise AppleVisionUnavailable(NOT_MACOS_REASON)
        with self._lock:
            if self._is_built():
                return self._binary
            failure = self._recent_failure()
            if failure is not None:
                raise AppleVisionUnavailable(failure.message)
            compiler = self._compiler()
            if compiler is None:
                raise AppleVisionUnavailable(MISSING_TOOLS_REASON)
            os.makedirs(self._folder, exist_ok=True)
            partial = f"{self._binary}.{os.getpid()}.tmp"  # moved into place only when complete, so a stopped compile leaves no half-built helper
            try:
                result = self._run([compiler, "-O", self._source, "-o", partial], capture_output=True, text=True, timeout=COMPILE_SECONDS)
                message = None if result.returncode == 0 else f"Apple Vision's helper program could not be built: {_short(result.stderr)}"
                if message is None:
                    os.replace(partial, self._binary)
            except subprocess.TimeoutExpired:
                message = "Apple Vision's helper program took too long to build"
            except OSError as error:
                message = f"Apple Vision's helper program could not be built: {_short(str(error))}"
            if message is not None:
                _remove(partial)
                self._failure = _CompileFailure(message, self._now())
                raise AppleVisionUnavailable(message)
            self._failure = None
            return self._binary


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _short(text: object) -> str:
    """The last of a message, on one line and not too long: a compiler writes its cause at the end."""
    line = " ".join(str(text or "").split())
    return line[-MAX_MESSAGE_CHARS:] if line else "no details were given"


def _labels(output: str) -> list[tuple[str, float]]:
    """The labels in the helper's JSON output. Raises AppleVisionFailed when it is not a list. An entry that is not a name with a confidence from 0 to 1 is skipped."""
    try:
        entries = json.loads(output)
    except ValueError as error:
        raise AppleVisionFailed("The answer from Apple Vision could not be read") from error
    if not isinstance(entries, list):
        raise AppleVisionFailed("The answer from Apple Vision could not be read")
    labels: list[tuple[str, float]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name, confidence = entry.get("identifier"), entry.get("confidence")
        if isinstance(name, str) and name and isinstance(confidence, (int, float)) and not isinstance(confidence, bool) and 0 <= confidence <= 1:
            labels.append((name, float(confidence)))
    return labels
