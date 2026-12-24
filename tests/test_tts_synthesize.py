"""synthesize() engine selection and fallthrough. Stubbed at the module seam: no network, no ffmpeg, no sleeps."""
import pytest
from edge_tts.exceptions import NoAudioReceived

from vidgen import tts
from vidgen.tts import EDGE_VOICE, Word, synthesize


@pytest.fixture
def seams(monkeypatch):
    """Stub every external call; returns a dict recording what synthesize() asked for."""
    rec = {"edge": [], "run": [], "wav": []}
    monkeypatch.delenv("VIDGEN_VOICE", raising=False)
    monkeypatch.setattr(tts, "_to_wav", lambda src, dst: rec["wav"].append((src, dst)))
    monkeypatch.setattr(tts, "ffprobe_duration", lambda p: 2.0)
    monkeypatch.setattr(tts, "run", lambda cmd: rec["run"].append(cmd))
    monkeypatch.setattr(tts, "has", lambda name: name == "espeak-ng")
    monkeypatch.setattr(tts.time, "sleep", lambda s: None)

    def fake_edge_words(text, voice, mp3, **kw):
        rec["edge"].append((voice, mp3))
        return [Word("hello", 0.0, 0.5), Word("world", 0.5, 1.0)]

    monkeypatch.setattr(tts, "edge_words", fake_edge_words)
    return rec


def test_default_voice_when_env_unset(seams, tmp_path):
    synthesize("hello world", tmp_path / "a.wav", engine="edge")
    assert seams["edge"][0][0] == EDGE_VOICE == "en-US-AndrewNeural"


def test_env_voice_overrides_default(seams, tmp_path, monkeypatch):
    monkeypatch.setenv("VIDGEN_VOICE", "en-GB-RyanNeural")
    synthesize("hello world", tmp_path / "a.wav", engine="edge")
    assert seams["edge"][0][0] == "en-GB-RyanNeural"


def test_blank_env_voice_uses_default(seams, tmp_path, monkeypatch):
    monkeypatch.setenv("VIDGEN_VOICE", "   ")
    synthesize("hello world", tmp_path / "a.wav", engine="edge")
    assert seams["edge"][0][0] == EDGE_VOICE


def test_edge_success_reports_engine_and_reattaches_punctuation(seams, tmp_path):
    sp = synthesize("Hello, world.", tmp_path / "a.wav", engine="edge")
    assert sp.engine == "edge-tts"
    assert sp.duration == 2.0
    assert [w.text for w in sp.words] == ["Hello,", "world."]
    assert seams["edge"][0][1] == (tmp_path / "a.mp3")


def test_edge_failure_after_retries_falls_through_to_next_engine(seams, tmp_path, monkeypatch):
    def exhausted(*a, **kw):
        raise NoAudioReceived("no audio")

    monkeypatch.setattr(tts, "edge_words", exhausted)
    sp = synthesize("hello world", tmp_path / "a.wav")
    assert sp.engine == "espeak"
    assert seams["run"][0][0] == "espeak-ng"
    assert len(sp.words) == 2


def test_all_engines_failing_raises(seams, tmp_path, monkeypatch):
    def exhausted(*a, **kw):
        raise NoAudioReceived("no audio")

    monkeypatch.setattr(tts, "edge_words", exhausted)
    monkeypatch.setattr(tts, "has", lambda name: False)
    with pytest.raises(RuntimeError, match="no TTS engine worked"):
        synthesize("hello world", tmp_path / "a.wav")


def test_explicit_edge_engine_does_not_fall_through(seams, tmp_path, monkeypatch):
    def exhausted(*a, **kw):
        raise NoAudioReceived("no audio")

    monkeypatch.setattr(tts, "edge_words", exhausted)
    with pytest.raises(RuntimeError):
        synthesize("hello world", tmp_path / "a.wav", engine="edge")
    assert seams["run"] == []
