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

from playwright.async_api import CDPSession, async_playwright

from collector_server.shared.ffmpeg import FfmpegError, _binary


def make_overlay_clip(url: str, out: Path, *, width: int, height: int, fps: int | Fraction, seconds: float, pages: int = 4) -> int:
    """Write the page at `url` to `out`, a QuickTime Animation MOV with transparency. Returns how many pictures were captured.

    The page defines `showTime(t)`. It draws the moment `t` seconds and returns a string that is the same
    for two moments only if they look the same, so a stretch where nothing changes is captured once.
    """
    return asyncio.run(_make_overlay_clip(url, out, width, height, fps, seconds, pages))


def lay_over_args(video: Path, clip: Path, out: Path) -> list[str]:
    """FFmpeg options that lay the clip over the video from its start, near lossless, with the sound copied."""
    # shortcut: the overlay's colours are converted for HD (BT.709) 8-bit video; read the video's own colour space when HDR or SD video needs it.
    graph = "[1:v]scale=out_color_matrix=bt709:out_range=tv,format=yuva420p[layer];[0:v][layer]overlay=eof_action=pass[picture]"
    return ["-i", str(video), "-i", str(clip), "-filter_complex", graph, "-map", "[picture]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-c:a", "copy", str(out)]


async def _make_overlay_clip(url: str, out: Path, width: int, height: int, fps: int | Fraction, seconds: float, pages: int) -> int:
    async with async_playwright() as playwright:
        # Docker has Debian's Chromium. Elsewhere None picks the one Playwright downloaded.
        browser = await playwright.chromium.launch(executable_path=shutil.which("chromium-headless-shell"))
        try:
            context = await browser.new_context(viewport={"width": width, "height": height})
            sessions = [await _open(context, url) for _ in range(pages)]
            times = [float(n / fps) for n in range(round(seconds * fps))]
            looks = await _evaluate(sessions[0], f"{json.dumps(times)}.map(t => showTime(t))")
            stretches = [list(stretch) for _, stretch in groupby(range(len(times)), key=looks.__getitem__)]
            await _encode(sessions, [(times[s[0]], len(s)) for s in stretches], out, fps)
            return len(stretches)
        finally:
            await browser.close()


async def _open(context, url: str) -> CDPSession:
    page = await context.new_page()
    await page.goto(url)
    session = await context.new_cdp_session(page)
    await session.send("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
    await _evaluate(session, "document.fonts.ready.then(() => null)")
    return session


async def _evaluate(session: CDPSession, script: str):
    reply = await session.send("Runtime.evaluate", {"expression": script, "awaitPromise": True, "returnByValue": True})
    if "exceptionDetails" in reply:
        raise RuntimeError(f"The page failed: {reply['exceptionDetails']['exception'].get('description')}")
    return reply["result"].get("value")


async def _capture(session: CDPSession, time: float) -> bytes:
    await _evaluate(session, f"showTime({time})")
    reply = await session.send("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True})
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
