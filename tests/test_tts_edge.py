"""edge-tts retry wiring. No network: a real edge_tts.Communicate is never built."""
import asyncio
import logging

import aiohttp
import pytest
from edge_tts.exceptions import NoAudioReceived, UnexpectedResponse, UnknownResponse, WebSocketError

from vidgen.tts import (EDGE_ATTEMPTS, EDGE_RETRY_DELAY, Word, _write_edge_stream, edge_retry_settings,
                        edge_words, is_transient_edge_error)


def http_error(status):
    # request_info=None is fine as long as str() is never called on it
    return aiohttp.ClientResponseError(None, (), status=status)


@pytest.mark.parametrize("error", [
    NoAudioReceived("x"),
    WebSocketError("x"),
    aiohttp.ClientConnectionError(),
    aiohttp.ServerDisconnectedError(),
    asyncio.TimeoutError(),
    TimeoutError(),
    ConnectionResetError(),
    http_error(503),
    http_error(429),
], ids=type)
def test_transient_errors(error):
    assert is_transient_edge_error(error) is True


@pytest.mark.parametrize("error", [
    aiohttp.ClientConnectorCertificateError(None, Exception("untrusted")),
    aiohttp.InvalidURL("x"),
    http_error(403),
    http_error(404),
    UnexpectedResponse("x"),
    UnknownResponse("x"),
    ValueError(),
    PermissionError(),
    RuntimeError(),
], ids=type)
def test_permanent_errors(error):
    assert is_transient_edge_error(error) is False


def test_retry_settings_defaults():
    assert edge_retry_settings({}.get) == (EDGE_ATTEMPTS, EDGE_RETRY_DELAY) == (5, 1.0)


def test_retry_settings_from_env():
    env = {"VIDGEN_TTS_ATTEMPTS": "3", "VIDGEN_TTS_RETRY_DELAY": "0.5"}
    assert edge_retry_settings(env.get) == (3, 0.5)


@pytest.mark.parametrize("name, value", [
    ("VIDGEN_TTS_ATTEMPTS", "0"),
    ("VIDGEN_TTS_ATTEMPTS", "-2"),
    ("VIDGEN_TTS_ATTEMPTS", "abc"),
    ("VIDGEN_TTS_RETRY_DELAY", "-1"),
    ("VIDGEN_TTS_RETRY_DELAY", "x"),
    ("VIDGEN_TTS_RETRY_DELAY", "inf"),
    ("VIDGEN_TTS_RETRY_DELAY", "nan"),
])
def test_retry_settings_bad_value_warns_and_uses_default(name, value, caplog):
    with caplog.at_level(logging.WARNING, logger="vidgen"):
        assert edge_retry_settings({name: value}.get) == (5, 1.0)
    assert name in caplog.text


def fake_edge(outcomes):
    calls = []

    async def edge(text, voice, mp3):
        calls.append((text, voice, mp3))
        out = outcomes[len(calls) - 1]
        if isinstance(out, BaseException):
            raise out
        return out

    return edge, calls


def test_edge_words_retries_until_audio(tmp_path):
    words = [Word("hi", 0.1, 0.4)]
    edge, calls = fake_edge([NoAudioReceived("a"), NoAudioReceived("b"), words])
    sleeps = []
    result = edge_words("hi", "voice", tmp_path / "v.mp3", attempts=5, base_delay=1.0,
                        sleep=sleeps.append, edge=edge)
    assert result == words
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0]


def test_edge_words_logs_each_retry(tmp_path, caplog):
    edge, _ = fake_edge([NoAudioReceived("dropped"), []])
    with caplog.at_level(logging.WARNING, logger="vidgen"):
        edge_words("hi", "voice", tmp_path / "v.mp3", attempts=5, base_delay=1.0, sleep=lambda s: None, edge=edge)
    assert "attempt 1/5 failed (dropped), retrying in 1.0s" in caplog.text


def test_edge_words_gives_up_after_attempts(tmp_path):
    edge, calls = fake_edge([NoAudioReceived(str(i)) for i in range(3)])
    sleeps = []
    with pytest.raises(NoAudioReceived):
        edge_words("hi", "voice", tmp_path / "v.mp3", attempts=3, base_delay=1.0, sleep=sleeps.append, edge=edge)
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0]


def test_edge_words_permanent_error_falls_through(tmp_path):
    edge, calls = fake_edge([ValueError("bad voice"), []])
    sleeps = []
    with pytest.raises(ValueError):
        edge_words("hi", "voice", tmp_path / "v.mp3", attempts=5, base_delay=1.0, sleep=sleeps.append, edge=edge)
    assert len(calls) == 1
    assert sleeps == []


async def chunk_stream(items, fail=None):
    for item in items:
        yield item
    if fail:
        raise fail


def test_write_edge_stream_writes_audio_and_words(tmp_path):
    mp3 = tmp_path / "v.mp3"
    chunks = [
        {"type": "audio", "data": b"ab"},
        {"type": "WordBoundary", "offset": 1_000_000, "duration": 2_500_000, "text": "Hi"},
        {"type": "audio", "data": b"cd"},
    ]
    words = asyncio.run(_write_edge_stream(chunk_stream(chunks), mp3))
    assert mp3.read_bytes() == b"abcd"
    assert len(words) == 1
    assert words[0].text == "Hi"
    assert words[0].start == pytest.approx(0.1)
    assert words[0].end == pytest.approx(0.35)


def test_write_edge_stream_removes_partial_mp3(tmp_path):
    mp3 = tmp_path / "v.mp3"
    stream = chunk_stream([{"type": "audio", "data": b"half"}], fail=NoAudioReceived("dropped"))
    with pytest.raises(NoAudioReceived):
        asyncio.run(_write_edge_stream(stream, mp3))
    assert not mp3.exists()


def test_write_edge_stream_failure_before_any_chunk_leaves_no_file(tmp_path):
    mp3 = tmp_path / "v.mp3"
    with pytest.raises(NoAudioReceived):
        asyncio.run(_write_edge_stream(chunk_stream([], fail=NoAudioReceived("none")), mp3))
    assert not mp3.exists()
