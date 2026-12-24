from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from collector_server.templates.overlay import make_overlay_clip


class Pages(BaseHTTPRequestHandler):
    hits = []
    other = ""

    def do_GET(self):  # noqa: N802
        Pages.hits.append(self.path)
        if self.path.startswith("/template-render"):
            body = f"""<!doctype html><html><body>
<script>
window.showTime = () => 'blank';
fetch('{Pages.other}/secret').catch(() => {{}});
</script></body></html>""".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *_args):
        return


class Other(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):  # noqa: N802
        Other.hits.append(self.path)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"leaked")

    def log_message(self, *_args):
        return


@pytest.mark.full
def test_the_hidden_browser_loads_only_the_apps_own_addresses(tmp_path):
    Pages.hits, Other.hits = [], []
    other = ThreadingHTTPServer(("127.0.0.1", 0), Other)
    Thread(target=other.serve_forever, daemon=True).start()
    Pages.other = f"http://127.0.0.1:{other.server_address[1]}"
    server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        make_overlay_clip(f"{origin}/template-render.html", tmp_path / "overlay.mov", width=64, height=64, fps=5, seconds=0.2, pages=1, origin=origin)
    finally:
        server.shutdown()
        server.server_close()
        other.shutdown()
        other.server_close()
    assert Pages.hits == ["/template-render.html"]
    assert Other.hits == []


@pytest.mark.full
def test_the_hidden_browser_refuses_an_address_that_is_not_the_apps(tmp_path):
    with pytest.raises(Exception, match="(?i)own address|not allowed|refused"):
        make_overlay_clip("https://example.com/", tmp_path / "overlay.mov", width=64, height=64, fps=5, seconds=0.2, pages=1, origin="http://127.0.0.1:9")
