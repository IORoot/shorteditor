"""Draws a web page as a transparent overlay clip with a hidden Chromium, and lays that clip over a video."""
from __future__ import annotations

import asyncio
import base64
import json
import shutil
from collections import deque
from fractions import Fraction
from itertools import groupby
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import CDPSession, async_playwright

from collector_server.shared.ffmpeg import FfmpegError, _binary
from collector_server.shared.templates import lay_over_args as _lay_over_args
from collector_server.shared.worker import STOP_POLL_SECONDS, Stopped, stop_requested

BROWSER_STEP_SECONDS = 30  # a hung hidden browser is ended after this long


class OwnAddressError(Exception):
    """The hidden browser was asked to load an address that is not this app's."""


def own_origin(url: str, origin: str | None = None) -> str:
    """The app origin this page must stay on. Refuses anything that is not that origin."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise OwnAddressError("The hidden browser can load only this app's own addresses")
    found = f"{parsed.scheme}://{parsed.netloc}"
    allowed = (origin or found).rstrip("/")
    if found != allowed:
        raise OwnAddressError("The hidden browser can load only this app's own addresses")
    return allowed


def make_overlay_clip(url: str, out: Path, *, width: int, height: int, fps: int | Fraction, seconds: float, pages: int = 4, origin: str | None = None, prepare: str | None = None) -> int:
    """Write the page at `url` to `out`, a QuickTime Animation MOV with transparency. Returns how many pictures were captured.

    The page defines `showTime(t)`. It draws the moment `t` seconds and returns a string that is the same
    for two moments only if they look the same, so a stretch where nothing changes is captured once.
    The hidden browser may load only this app's own addresses.
    """
    allowed = own_origin(url, origin)
    return asyncio.run(_make_overlay_clip(url, out, width, height, fps, seconds, pages, allowed, prepare))


def lay_over_args(video: Path, clip: Path, out: Path) -> list[str]:
    """FFmpeg options that lay the clip over the video from its start, near lossless, with the sound copied."""
    return _lay_over_args(str(video), str(clip), str(out))


async def _make_overlay_clip(url: str, out: Path, width: int, height: int, fps: int | Fraction, seconds: float, pages: int, origin: str, prepare: str | None) -> int:
    async with async_playwright() as playwright:
        # Docker has Debian's Chromium. Elsewhere None picks the one Playwright downloaded.
        browser = await _await(playwright.chromium.launch(executable_path=shutil.which("chromium-headless-shell")))
        watch = asyncio.create_task(_watch_stop(browser))
        try:
            _raise_if_stopped()
            context = await _await(browser.new_context(viewport={"width": width, "height": height}))
            await context.route("**/*", lambda route: _allow(route, origin))
            sessions = [await _open(context, url, prepare) for _ in range(pages)]
            times = [float(n / fps) for n in range(round(seconds * fps))]
            looks = await _evaluate(sessions[0], f"{json.dumps(times)}.map(t => showTime(t))")
            stretches = [list(stretch) for _, stretch in groupby(range(len(times)), key=looks.__getitem__)]
            await _encode(sessions, [(times[s[0]], len(s)) for s in stretches], out, fps)
            return len(stretches)
        except Exception:
            _raise_if_stopped()
            raise
        finally:
            watch.cancel()
            with_cancel = asyncio.gather(watch, return_exceptions=True)
            await with_cancel
            await _end(browser)


async def _watch_stop(browser) -> None:  # noqa: ANN001
    while True:
        if stop_requested():
            await _end(browser)
            return
        await asyncio.sleep(STOP_POLL_SECONDS)


async def _end(browser) -> None:  # noqa: ANN001
    try:
        await browser.close()
    except Exception:  # noqa: BLE001 - already closed, or the process is gone
        pass
    process = getattr(browser, "process", None)
    if process is not None and process.returncode is None:
        process.kill()


def _raise_if_stopped() -> None:
    if stop_requested():
        raise Stopped()


async def _await(pending):  # noqa: ANN001, ANN202
    _raise_if_stopped()
    try:
        return await asyncio.wait_for(pending, BROWSER_STEP_SECONDS)
    except TimeoutError:
        raise RuntimeError("The hidden browser did not answer in time") from None
    except Exception:
        _raise_if_stopped()
        raise


async def _allow(route, origin: str) -> None:  # noqa: ANN001
    url = route.request.url
    if url.startswith(origin) or url in {"about:blank"}:
        await route.continue_()
        return
    await route.abort()


async def _open(context, url: str, prepare: str | None) -> CDPSession:
    page = await _await(context.new_page())
    await _await(page.goto(url))
    session = await _await(context.new_cdp_session(page))
    await _await(session.send("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 0}}))
    if prepare:
        await _evaluate(session, prepare)
    await _evaluate(session, "document.fonts.ready.then(() => null)")
    return session


async def _evaluate(session: CDPSession, script: str):
    reply = await _await(session.send("Runtime.evaluate", {"expression": script, "awaitPromise": True, "returnByValue": True}))
    if "exceptionDetails" in reply:
        raise RuntimeError(f"The page failed: {reply['exceptionDetails']['exception'].get('description')}")
    return reply["result"].get("value")


async def _capture(session: CDPSession, time: float) -> bytes:
    await _evaluate(session, f"showTime({time})")
    reply = await _await(session.send("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True}))
    return base64.b64decode(reply["data"])


async def _encode(sessions: list[CDPSession], stretches: list[tuple[float, int]], out: Path, fps: int | Fraction) -> None:
    """Feed each picture to FFmpeg as it is made, so only one per page is ever held."""
    ffmpeg = await asyncio.create_subprocess_exec(
        _binary("ffmpeg"), "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "png", "-i", "-",
        "-c:v", "qtrle", "-pix_fmt", "argb", str(out), stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    waiting: deque[tuple[asyncio.Task[bytes], int]] = deque()

    async def write_oldest() -> None:
        task, frames = waiting.popleft()
        picture = await task
        for _ in range(frames):
            ffmpeg.stdin.write(picture)
            await ffmpeg.stdin.drain()

    try:
        for n, (time, frames) in enumerate(stretches):
            _raise_if_stopped()
            if len(waiting) == len(sessions):
                await write_oldest()  # it was made by the page this picture needs
            waiting.append((asyncio.create_task(_capture(sessions[n % len(sessions)], time)), frames))
        while waiting:
            await write_oldest()
    except (BrokenPipeError, ConnectionResetError):
        pass  # FFmpeg stopped early: its own message is raised below
    except BaseException:
        ffmpeg.kill()
        raise
    finally:
        for task, _ in waiting:
            task.cancel()
        _, errors = await ffmpeg.communicate()
    if ffmpeg.returncode:
        raise FfmpegError(ffmpeg.returncode, errors.decode(errors="replace").splitlines()[-5:])
