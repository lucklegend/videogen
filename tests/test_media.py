import logging
from types import SimpleNamespace

import pytest
import requests

from vidgen import media


def test_openverse_asks_only_for_photos_we_may_sell_and_modify(tmp_path, monkeypatch):
    """vidgen crops, grades and captions every photo, so NoDerivatives licenses must be filtered out."""
    sent = {}

    def fake_get(url, params, **kwargs):
        sent.update(params)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"results": []})

    monkeypatch.setattr(media.requests, "get", fake_get)

    assert media.MediaFinder(tmp_path, 1080, 1920)._openverse("ocean waves", 0, 5.0) is None
    assert set(sent["license_type"].split(",")) == {"commercial", "modification"}


PHOTO = {"id": 1, "largeImageURL": "https://cdn.example/1.jpg", "user": "ann", "pageURL": "https://pixabay.com/1"}


class Reply:
    """The parts of requests.Response that vidgen uses. `chunks` may hold an exception to raise mid-download."""

    def __init__(self, data=None, chunks=(), status=200, url=""):
        self.data, self.chunks, self.status, self.url = data, chunks, status, url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status} Client Error for url: {self.url}")

    def json(self):
        return self.data

    def iter_content(self, size):
        for chunk in self.chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


@pytest.fixture
def finder(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXABAY_API_KEY", "SECRET")
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)
    sleeps = []
    f = media.MediaFinder(tmp_path, 108, 192, sleep=sleeps.append)
    f.sleeps = sleeps
    return f


def serve(monkeypatch, respond):
    """Replace the network with `respond(url)`, which returns a Reply or an exception. Returns the URLs requested."""
    urls = []

    def fake_get(url, **kwargs):
        urls.append(url)
        out = respond(url)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(media.requests, "get", fake_get)
    return urls


def finds_nothing(name):
    def source(q, idx, min_seconds):
        return None
    source.__name__ = name  # find() tracks sources by name
    return source


def replies(*outcomes):
    queue = list(outcomes)
    return lambda url: queue.pop(0)


@pytest.mark.parametrize("error", [requests.ConnectionError("x"), requests.ConnectTimeout("x"), requests.ReadTimeout("x")])
def test_a_dropped_search_is_retried(finder, monkeypatch, error):
    urls = serve(monkeypatch, replies(error, error, Reply({"hits": [PHOTO]}), Reply(chunks=[b"jpg"])))
    asset = finder._pixabay_photo("sea", 0, 5.0)
    assert asset.path.read_bytes() == b"jpg"
    assert len(urls) == 4
    assert finder.sleeps == [0.5, 1.0]


def test_a_download_cut_off_midway_restarts_from_the_beginning(finder, monkeypatch):
    broken = Reply(chunks=[b"half", requests.exceptions.ChunkedEncodingError("cut")])
    serve(monkeypatch, replies(broken, Reply(chunks=[b"whole"])))
    assert finder._download("https://cdn.example/1.jpg", "a.jpg").read_bytes() == b"whole"


def test_an_http_error_is_not_retried(finder, monkeypatch):
    urls = serve(monkeypatch, lambda url: Reply(status=429, url=url))
    with pytest.raises(requests.HTTPError):
        finder._pixabay_photo("sea", 0, 5.0)
    assert len(urls) == 1


def test_a_source_is_dropped_only_after_consecutive_failed_lookups(finder, monkeypatch):
    down = requests.ConnectionError("down")
    empty = Reply({"hits": []})
    state = {}
    urls = serve(monkeypatch, lambda url: state["reply"])
    monkeypatch.setattr(finder, "_generated", lambda query, idx: None)
    for keyless in ("_openverse", "_wikimedia"):
        monkeypatch.setattr(finder, keyless, finds_nothing(keyless))

    for state["reply"] in (down, empty, down):  # one-word queries: one lookup per source each
        finder.find("sea", 0, 5.0)
        assert finder.dead == set()

    finder.find("sea", 0, 5.0)
    assert finder.dead == {"_pixabay_video", "_pixabay_photo"}
    before = len(urls)
    finder.find("sea", 0, 5.0)
    assert len(urls) == before


@pytest.mark.parametrize("failure", [
    requests.ConnectionError("Max retries exceeded with url: /api/?key=SECRET&q=sea"),
    Reply(status=429, url="https://pixabay.com/api/?key=SECRET&q=sea"),
])
def test_the_api_key_never_reaches_the_log(finder, monkeypatch, caplog, failure):
    serve(monkeypatch, lambda url: failure)
    monkeypatch.setattr(finder, "_generated", lambda query, idx: None)
    with caplog.at_level(logging.DEBUG, logger="vidgen"):
        finder.find("sea", 0, 5.0)
    assert "key=***" in caplog.text
    assert "SECRET" not in caplog.text
