import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from collector_server.shared.ffmpeg import FfmpegRunner, _binary
from collector_server.shared.worker import LocalWorker
from collector_server.templates.overlay import lay_over_args, make_overlay_clip

W, H, FPS = 360, 640, 30

# One text layer: untilted box x 60-300, y 220-420, shown from 0.5 s to 1.5 s, fading for 0.2 s at each end.
TRIAL_PAGE = """<!doctype html><style>
html, body { margin: 0; background: transparent; overflow: hidden }
#layer { position: absolute; left: 60px; top: 220px; width: 240px; height: 200px; box-sizing: border-box;
  background: #0000ff; border: 12px solid #ff0000; padding: 20px; color: #fff; font: bold 32px sans-serif;
  transform: perspective(500px) rotateY(40deg) }
</style><div id="layer">Trial</div><script>
window.showTime = t => {
  const opacity = Math.max(0, Math.min(1, (t - 0.5) / 0.2, (1.5 - t) / 0.2)).toFixed(3);
  document.getElementById("layer").style.opacity = opacity;
  return opacity;
}
</script>"""


def run(*args):
    return subprocess.run([_binary("ffmpeg"), "-v", "error", "-y", *map(str, args)], check=True, capture_output=True).stdout


def frame(path, index, pixel_format):
    """One frame as a function from x, y to that pixel's bytes."""
    raw = run("-i", path, "-vf", f"select=eq(n\\,{index}),format={pixel_format}", "-frames:v", "1", "-f", "rawvideo", "-")
    size = len(raw) // (W * H)
    return lambda x, y: tuple(raw[(y * W + x) * size:][:size])


def sound(path):
    return run("-i", path, "-map", "0:a", "-c", "copy", "-f", "md5", "-")


class TrialPage(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = TRIAL_PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


@pytest.mark.full
def test_a_tilted_fading_layer_is_laid_over_a_video(tmp_path):
    video, clip, out = tmp_path / "in.mov", tmp_path / "overlay.mov", tmp_path / "out.mov"
    server = ThreadingHTTPServer(("127.0.0.1", 0), TrialPage)
    Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        run("-f", "lavfi", "-i", f"color=0x008000:s={W}x{H}:r={FPS}:d=2,scale=out_color_matrix=bt709,format=yuv420p,setparams=colorspace=bt709",
            "-f", "lavfi", "-i", "sine=d=2", "-c:v", "libx264", "-crf", "5", "-c:a", "pcm_s16le", video)

        captured = make_overlay_clip(f"{origin}/trial.html", clip, width=W, height=H, fps=FPS, seconds=2, origin=origin)
        FfmpegRunner(LocalWorker(), lambda _: None).run(lay_over_args(video, clip, out))
    finally:
        server.shutdown()
        server.server_close()

    green, blue = (0, 128, 0), (0, 0, 255)
    inside, border, cut_by_tilt, outside = (180, 380), (180, 225), (65, 300), (20, 20)
    near = lambda colour: pytest.approx(colour, abs=6)
    before, fading, during, after = (frame(out, n, "rgb24") for n in (10, 18, 30, 50))
    assert before(*inside) == near(green)
    assert fading(*inside) == near((0, 64, 128))
    assert during(*inside) == near(blue)
    assert during(*border)[0] > 200
    assert during(*cut_by_tilt) == near(green)
    assert during(*outside) == near(green)
    assert after(*inside) == near(green)

    half, solid = frame(clip, 18, "rgba"), frame(clip, 30, "rgba")
    assert half(*inside) == pytest.approx((0, 0, 255, 128), abs=3)
    assert solid(*inside) == (0, 0, 255, 255)
    assert solid(*cut_by_tilt)[3] == solid(*outside)[3] == 0

    # Blank, five steps in, solid, five steps out and blank again, not all 60 frames.
    assert captured == 13
    assert sound(out) == sound(video)
