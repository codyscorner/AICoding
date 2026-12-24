"""Offline tests: a small local server plays IMDB. Nothing here contacts IMDB.

Run:  python -m pytest IMDB_Scraper/test_imdb_downloader.py
"""

import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

import imdb_downloader as app

IMG = "https://m.media-amazon.com/images/M/photo{n}._V1_QL75_UX200_.jpg"

# Shows the check, then (as if the user finished it) sets a cookie and reloads.
CHECK_PAGE = """<title>Let's confirm you are human</title><h1>Let's confirm you are human</h1>
<script>if (%s) setTimeout(() => {document.cookie='ok=1;max-age=999'; location.reload()}, 1500)</script>"""

# 3 photos at first, 3 more after each scroll, 9 in total.
GALLERY_PAGE = """<meta property="og:title" content="Test Show (TV Series 2015) - Photos - IMDb">
<body style="height:3000px"><script>
let n = 0;
function add() { for (let i = 0; i < 3 && n < 9; i++, n++) {
  const im = document.createElement('img');
  im.setAttribute('data-testid', 'mosaic-img-' + n);
  im.setAttribute('data-src', '%s'.replace('{n}', n));
  im.alt = 'Photo ' + n; document.body.append(im); } }
add(); let last = 0;
addEventListener('scroll', () => add());
setInterval(() => scrollTo(0, 0), 60);
</script></body>""" % IMG


class FakeImdb(BaseHTTPRequestHandler):
    mode = "gallery"
    hits = []

    def do_GET(self):
        if "mediaindex" not in self.path:
            self.send_response(404)
            self.end_headers()
            return
        FakeImdb.hits.append(self.path)
        passed = "ok=1" in (self.headers.get("Cookie") or "")
        status, body = 200, GALLERY_PAGE
        if self.mode == "empty":
            body = "<h1>No photos</h1>"
        elif self.mode in ("solved", "unsolved") and not passed:
            status = 405
            body = CHECK_PAGE % ("true" if self.mode == "solved" else "false")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def run(qapp, tmp_path, monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeImdb)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(app, "IMDB_BASE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(app, "BROWSER_PROFILE_DIR", tmp_path / "profile")
    monkeypatch.setattr(app, "HEADLESS", True)
    monkeypatch.setattr(app, "GALLERY_TIMEOUT", 2.0)
    monkeypatch.setattr(app, "HUMAN_CHECK_TIMEOUT", 6.0)
    monkeypatch.setattr(app, "PAGE_GAP", (0.1, 0.1))
    monkeypatch.setattr(app, "SCROLL_GAP", (0.4, 0.4))
    monkeypatch.setattr(app, "PHOTO_GAP", (0.0, 0.0, 0.0))
    saved = []
    monkeypatch.setattr(app, "download_with_retry",
                        lambda url, dest: (saved.append(url), dest.write_bytes(b"x")) and True)
    FakeImdb.hits = []

    def go(mode, urls=("tt1",), cancel_after=None):
        FakeImdb.mode = mode
        out = {"log": [], "error": [], "checks": 0, "saved": saved, "dir": tmp_path / "out"}
        w = app.DownloadWorker(list(urls), out["dir"])
        direct = Qt.ConnectionType.DirectConnection
        w.log.connect(out["log"].append, direct)
        w.error.connect(out["error"].append, direct)
        w.human_check.connect(lambda: out.update(checks=out["checks"] + 1), direct)
        w.finished.connect(lambda *a: out.update(finished=a), direct)
        if cancel_after:
            threading.Timer(cancel_after, w.cancel).start()
        w.run()
        return out

    yield go
    server.shutdown()


def test_gallery_downloads_every_original(run):
    out = run("gallery")
    assert out["finished"][:3] == (9, 0, 0)
    assert out["saved"][0] == "https://m.media-amazon.com/images/M/photo0._V1_.jpg"
    assert len(FakeImdb.hits) == 1, "one page load only - no per-photo pages"
    assert (out["dir"] / "Test Show (TV Series 2015)" / "manifest.csv").exists()


def test_continues_after_user_passes_check(run):
    out = run("solved")
    assert out["checks"] == 1
    assert out["finished"][:3] == (9, 0, 0)


def test_unfinished_check_stops_the_whole_queue(run):
    out = run("unsolved", ["tt1", "tt2", "tt3"])
    assert "human check was not completed" in out["error"][0]
    assert len(FakeImdb.hits) == 1, "must not ask IMDB again"
    assert out["finished"][:3] == (0, 0, 0)


def test_empty_gallery_is_not_called_a_check(run):
    out = run("empty")
    assert out["checks"] == 0
    assert out["error"] == ["No images found on tt1."]


def test_cancel_during_check_is_quick(run, monkeypatch):
    monkeypatch.setattr(app, "HUMAN_CHECK_TIMEOUT", 60.0)
    t = time.monotonic()
    out = run("unsolved", cancel_after=3)
    assert time.monotonic() - t < 15
    assert "Cancelled." in out["log"]
    assert "finished" in out


def test_real_waits_are_never_under_5_seconds():
    assert min(app.PAGE_GAP) >= 5
    assert min(app.SCROLL_GAP) >= 5
    assert app.PHOTO_GAP[0] >= 5
    assert app.RETRY_BACKOFF_BASE >= 5
    assert app.HEADLESS is False


def test_window_messages(qapp, monkeypatch):
    monkeypatch.setattr(app, "save_settings", lambda s: None)
    w = app.MainWindow()
    w._go_btn.setEnabled(False)
    w._on_error("x")
    assert not w._go_btn.isEnabled(), "queue still running"
    w._on_finished(0, 0, 0, "")
    assert w._go_btn.isEnabled()
    assert "Nothing downloaded" in w._log.item(w._log.count() - 1).text()
    w._on_human_check()
    assert "browser window" in w._status.text()
