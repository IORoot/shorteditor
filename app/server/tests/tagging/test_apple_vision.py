import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from collector_server.tagging.apple_vision import (
    HELPER_SOURCE, MISSING_TOOLS_REASON, NOT_MACOS_REASON, AppleVision, AppleVisionFailed, AppleVisionUnavailable,
)

from .support import requires_ffmpeg

SWIFTC = "/Library/Developer/CommandLineTools/usr/bin/swiftc"


class FakeRun:
    """Stands in for subprocess.run: answers xcrun, the compiler (which writes the binary it was asked for) and the helper."""

    def __init__(self, *, xcrun_ok: bool = True, compile_code: int = 0, helper_stdout: str = "[]", helper_code: int = 0, helper_error: Exception | None = None) -> None:
        self.xcrun_ok, self.compile_code, self.helper_stdout, self.helper_code, self.helper_error = xcrun_ok, compile_code, helper_stdout, helper_code, helper_error
        self.calls: list[list[str]] = []
        self.timeouts: list[float | None] = []

    def __call__(self, args, **kwargs):
        self.calls.append(list(args))
        self.timeouts.append(kwargs.get("timeout"))
        if args[0] == "xcrun":
            return SimpleNamespace(returncode=0 if self.xcrun_ok else 1, stdout=SWIFTC + "\n" if self.xcrun_ok else "", stderr="")
        if args[0] == SWIFTC:
            if self.compile_code == 0:
                Path(args[args.index("-o") + 1]).write_bytes(b"binary")
            return SimpleNamespace(returncode=self.compile_code, stdout="", stderr="error: broken source" if self.compile_code else "")
        if self.helper_error:
            raise self.helper_error
        return SimpleNamespace(returncode=self.helper_code, stdout=self.helper_stdout, stderr="boom" if self.helper_code else "")

    def compiles(self) -> int:
        return sum(1 for call in self.calls if call[0] == SWIFTC)

    def helper_calls(self) -> list[list[str]]:
        return [call for call in self.calls if call[0] not in ("xcrun", SWIFTC)]


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "classify.swift"
    path.write_text("// swift")
    os.utime(path, (1000, 1000))
    return str(path)


def apple(tmp_path, source, run=None, platform="darwin") -> tuple[AppleVision, FakeRun]:
    run = run or FakeRun()
    return AppleVision(str(tmp_path / "cache"), run=run, platform=platform, source=source), run


def test_it_is_not_available_off_macos_and_says_so_without_running_anything(tmp_path, source):
    vision, run = apple(tmp_path, source, platform="linux")
    assert vision.availability().available is False
    assert vision.availability().reason == NOT_MACOS_REASON
    assert run.calls == []


def test_it_is_not_available_without_the_command_line_tools(tmp_path, source):
    vision, _ = apple(tmp_path, source, FakeRun(xcrun_ok=False))
    result = vision.availability()
    assert (result.available, result.reason) == (False, MISSING_TOOLS_REASON)
    assert MISSING_TOOLS_REASON == "Apple Vision needs the Xcode command line tools. Install them with xcode-select --install"


def test_it_is_available_on_macos_with_the_compiler_and_does_not_compile_just_to_say_so(tmp_path, source):
    vision, run = apple(tmp_path, source)
    assert vision.availability().available is True and vision.availability().reason is None
    assert vision.available() is True
    assert run.compiles() == 0


def test_a_compiler_that_cannot_be_started_counts_as_missing(tmp_path, source):
    def run(args, **kwargs):
        raise FileNotFoundError("xcrun")

    vision = AppleVision(str(tmp_path / "cache"), run=run, platform="darwin", source=source)
    assert vision.availability().reason == MISSING_TOOLS_REASON


def test_the_first_classify_compiles_the_helper_into_the_cache_and_runs_it_on_the_image(tmp_path, source):
    vision, run = apple(tmp_path, source, FakeRun(helper_stdout=json.dumps([{"identifier": "sports_car", "confidence": 0.93}, {"identifier": "vehicle", "confidence": 0.5}])))
    labels = vision.classify("/tmp/frame.jpg")
    assert labels == [("sports_car", 0.93), ("vehicle", 0.5)]
    assert run.compiles() == 1
    compile_call = next(call for call in run.calls if call[0] == SWIFTC)
    assert source in compile_call
    binary = run.helper_calls()[0][0]
    assert binary.startswith(str(tmp_path / "cache")) and os.path.isfile(binary)
    assert run.helper_calls()[0][1:] == ["/tmp/frame.jpg"]
    assert not [name for name in os.listdir(tmp_path / "cache") if name.endswith(".tmp")]


def test_the_binary_is_reused_while_it_is_newer_than_the_source(tmp_path, source):
    vision, run = apple(tmp_path, source)
    vision.classify("/tmp/a.jpg")
    vision.classify("/tmp/b.jpg")
    assert run.compiles() == 1
    other, other_run = apple(tmp_path, source)  # a new process finds the one already built
    other.classify("/tmp/c.jpg")
    assert other_run.compiles() == 0
    assert other.availability().available is True


def test_a_changed_source_is_compiled_again(tmp_path, source):
    vision, run = apple(tmp_path, source)
    vision.classify("/tmp/a.jpg")
    binary = run.helper_calls()[0][0]
    os.utime(binary, (2000, 2000))
    os.utime(source, (3000, 3000))
    vision.classify("/tmp/b.jpg")
    assert run.compiles() == 2


def test_an_out_of_date_binary_is_not_enough_to_be_available_without_the_compiler(tmp_path, source):
    vision, run = apple(tmp_path, source)
    vision.classify("/tmp/a.jpg")
    os.utime(source, (os.path.getmtime(run.helper_calls()[0][0]) + 100,) * 2)
    broken, _ = apple(tmp_path, source, FakeRun(xcrun_ok=False))
    assert broken.availability().reason == MISSING_TOOLS_REASON


def test_a_failed_compile_is_unavailable_with_the_compiler_message_and_a_later_try_compiles_again(tmp_path, source):
    vision, _ = apple(tmp_path, source, FakeRun(compile_code=1))
    with pytest.raises(AppleVisionUnavailable, match="broken source"):
        vision.classify("/tmp/a.jpg")
    retry, run = apple(tmp_path, source, FakeRun())
    retry.classify("/tmp/a.jpg")
    assert run.compiles() == 1


def test_a_failed_compile_is_not_tried_again_for_a_while_and_availability_says_why(tmp_path, source):
    clock = [0.0]
    run = FakeRun(compile_code=1)
    vision = AppleVision(str(tmp_path / "cache"), run=run, platform="darwin", source=source, now=lambda: clock[0])
    with pytest.raises(AppleVisionUnavailable):
        vision.classify("/tmp/a.jpg")
    clock[0] = 10
    with pytest.raises(AppleVisionUnavailable, match="broken source"):
        vision.classify("/tmp/b.jpg")
    assert run.compiles() == 1
    result = vision.availability()
    assert result.available is False and "broken source" in (result.reason or "")
    clock[0] = 10_000
    run.compile_code = 0
    assert vision.availability().available is True
    vision.classify("/tmp/c.jpg")
    assert run.compiles() == 2


def test_classify_off_macos_or_without_tools_is_unavailable(tmp_path, source):
    with pytest.raises(AppleVisionUnavailable, match="macOS only"):
        apple(tmp_path, source, platform="linux")[0].classify("/tmp/a.jpg")
    with pytest.raises(AppleVisionUnavailable, match="xcode-select --install"):
        apple(tmp_path, source, FakeRun(xcrun_ok=False))[0].classify("/tmp/a.jpg")


def test_the_helper_is_run_with_a_timeout(tmp_path, source):
    vision, run = apple(tmp_path, source)
    vision.classify("/tmp/a.jpg")
    assert run.timeouts[-1] is not None and run.timeouts[-1] > 0


def test_a_helper_that_takes_too_long_fails_that_image(tmp_path, source):
    vision, _ = apple(tmp_path, source, FakeRun(helper_error=subprocess.TimeoutExpired("classify", 30)))
    with pytest.raises(AppleVisionFailed, match="too long"):
        vision.classify("/tmp/a.jpg")


def test_a_helper_that_exits_with_an_error_fails_that_image_with_its_message(tmp_path, source):
    vision, _ = apple(tmp_path, source, FakeRun(helper_code=2))
    with pytest.raises(AppleVisionFailed, match="boom"):
        vision.classify("/tmp/a.jpg")


def test_a_binary_that_has_gone_missing_is_unavailable(tmp_path, source):
    vision, _ = apple(tmp_path, source, FakeRun(helper_error=FileNotFoundError("classify")))
    with pytest.raises(AppleVisionUnavailable):
        vision.classify("/tmp/a.jpg")


@pytest.mark.parametrize("output", ["", "not json", "{}", '{"identifier": "a", "confidence": 1}', '"text"'])
def test_output_that_is_not_a_list_of_labels_fails_that_image(tmp_path, source, output):
    vision, _ = apple(tmp_path, source, FakeRun(helper_stdout=output))
    with pytest.raises(AppleVisionFailed, match="could not be read"):
        vision.classify("/tmp/a.jpg")


def test_entries_that_are_not_a_label_with_a_confidence_from_0_to_1_are_skipped(tmp_path, source):
    entries = [
        {"identifier": "good", "confidence": 0.5}, {"identifier": "", "confidence": 0.5}, {"identifier": 3, "confidence": 0.5}, {"identifier": "no-confidence"},
        {"identifier": "text", "confidence": "0.5"}, {"identifier": "bool", "confidence": True}, {"identifier": "big", "confidence": 1.5}, {"identifier": "neg", "confidence": -0.1},
        {"identifier": "whole", "confidence": 1}, "stray", 7,
    ]
    vision, _ = apple(tmp_path, source, FakeRun(helper_stdout=json.dumps(entries)))
    assert vision.classify("/tmp/a.jpg") == [("good", 0.5), ("whole", 1.0)]


def test_the_helper_source_is_kept_in_the_repo():
    assert os.path.isfile(HELPER_SOURCE) and HELPER_SOURCE.endswith("classify.swift")


@pytest.mark.skipif(sys.platform != "darwin" or shutil.which("xcrun") is None, reason="needs macOS with the Xcode command line tools")
@requires_ffmpeg
def test_the_real_helper_classifies_a_picture(tmp_path):
    picture = tmp_path / "picture.jpg"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240", "-frames:v", "1", str(picture)], check=True)
    vision = AppleVision(str(tmp_path / "cache"))
    if not vision.available():
        pytest.skip(vision.availability().reason or "unavailable")
    try:
        labels = vision.classify(str(picture))
    except AppleVisionUnavailable as error:  # a toolchain that is installed but cannot compile (for example an SDK that does not match the compiler)
        pytest.skip(str(error))
    assert isinstance(labels, list)
    assert all(isinstance(name, str) and name and 0 <= confidence <= 1 for name, confidence in labels)
    assert os.path.isfile(tmp_path / "cache" / "classify")
