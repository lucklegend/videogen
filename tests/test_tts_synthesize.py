"""synthesize() engine selection and fallthrough. Stubbed at the module seam: no network, no ffmpeg, no sleeps."""
import aiohttp
import pytest
from edge_tts.exceptions import NoAudioReceived

from vidgen import tts
from vidgen.tts import EDGE_VOICE, EDGE_VOICE_NON_LATIN, EdgeSession, Word, synthesize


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
    synthesize("hello world", tmp_path / "a.wav", engine="edge", session=EdgeSession())
    assert seams["edge"][0][0] == EDGE_VOICE == "en-US-AndrewNeural"


def test_env_voice_overrides_default(seams, tmp_path, monkeypatch):
    monkeypatch.setenv("VIDGEN_VOICE", "en-GB-RyanNeural")
    synthesize("hello world", tmp_path / "a.wav", engine="edge", session=EdgeSession())
    assert seams["edge"][0][0] == "en-GB-RyanNeural"


def test_blank_env_voice_uses_default(seams, tmp_path, monkeypatch):
    monkeypatch.setenv("VIDGEN_VOICE", "   ")
    synthesize("hello world", tmp_path / "a.wav", engine="edge", session=EdgeSession())
    assert seams["edge"][0][0] == EDGE_VOICE


def test_edge_success_reports_engine_and_reattaches_punctuation(seams, tmp_path):
    sp = synthesize("Hello, world.", tmp_path / "a.wav", engine="edge", session=EdgeSession())
    assert sp.engine == "edge-tts"
    assert sp.duration == 2.0
    assert [w.text for w in sp.words] == ["Hello,", "world."]
    assert seams["edge"][0][1] == (tmp_path / "a.mp3")


def test_edge_failure_after_retries_falls_through_to_next_engine(seams, tmp_path, monkeypatch):
    def exhausted(*a, **kw):
        raise NoAudioReceived("no audio")

    monkeypatch.setattr(tts, "edge_words", exhausted)
    sp = synthesize("hello world", tmp_path / "a.wav", session=EdgeSession())
    assert sp.engine == "espeak"
    assert seams["run"][0][0] == "espeak-ng"
    assert len(sp.words) == 2


def test_all_engines_failing_raises(seams, tmp_path, monkeypatch):
    def exhausted(*a, **kw):
        raise NoAudioReceived("no audio")

    monkeypatch.setattr(tts, "edge_words", exhausted)
    monkeypatch.setattr(tts, "has", lambda name: False)
    with pytest.raises(RuntimeError, match="no TTS engine worked"):
        synthesize("hello world", tmp_path / "a.wav", session=EdgeSession())


def test_explicit_edge_engine_does_not_fall_through(seams, tmp_path, monkeypatch):
    def exhausted(*a, **kw):
        raise NoAudioReceived("no audio")

    monkeypatch.setattr(tts, "edge_words", exhausted)
    with pytest.raises(RuntimeError):
        synthesize("hello world", tmp_path / "a.wav", engine="edge", session=EdgeSession())
    assert seams["run"] == []


@pytest.mark.parametrize("text, voice", [
    ("Why is the sea salty? 100%!", EDGE_VOICE),
    ("Más allá del café, naïve Zoë", EDGE_VOICE),
    ("Почему море солёное?", EDGE_VOICE_NON_LATIN),
    ("海はなぜ塩辛いのか", EDGE_VOICE_NON_LATIN),
    ("لماذا البحر مالح؟", EDGE_VOICE_NON_LATIN),
    ("NASA изучает океан", EDGE_VOICE_NON_LATIN),
])
def test_default_voice_can_speak_the_script(seams, tmp_path, text, voice):
    synthesize(text, tmp_path / "a.wav", session=EdgeSession())
    assert seams["edge"][0][0] == voice


def test_env_voice_wins_for_non_latin_text(seams, tmp_path, monkeypatch):
    monkeypatch.setenv("VIDGEN_VOICE", "ru-RU-DmitryNeural")
    synthesize("Почему море солёное?", tmp_path / "a.wav", session=EdgeSession())
    assert seams["edge"][0][0] == "ru-RU-DmitryNeural"


@pytest.fixture
def edge_outcomes(seams, monkeypatch):
    """Script edge_words' outcomes, one per scene; returns (outcomes, attempts asked for per call)."""
    outcomes, attempts = [], []

    def fake(*a, **kw):
        attempts.append(kw["attempts"])
        out = outcomes[len(attempts) - 1]
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.delenv("VIDGEN_TTS_ATTEMPTS", raising=False)
    monkeypatch.setattr(tts, "edge_words", fake)
    return outcomes, attempts


def speak_scenes(tmp_path, n):
    session = EdgeSession()
    return [synthesize("hello world", tmp_path / f"{i}.wav", session=session).engine for i in range(n)]


@pytest.mark.parametrize("error", [aiohttp.ClientConnectionError("down"), TimeoutError()], ids=type)
def test_unreachable_edge_is_skipped_for_later_scenes(edge_outcomes, tmp_path, error):
    outcomes, attempts = edge_outcomes
    outcomes.append(error)
    assert speak_scenes(tmp_path, 3) == ["espeak"] * 3
    assert attempts == [5]


def test_voice_that_never_worked_gets_one_try_until_it_works(edge_outcomes, tmp_path, caplog):
    outcomes, attempts = edge_outcomes
    outcomes.extend([NoAudioReceived("a"), NoAudioReceived("b"), [], []])
    assert speak_scenes(tmp_path, 4) == ["espeak", "espeak", "edge-tts", "edge-tts"]
    assert attempts == [5, 1, 1, 5]
    assert caplog.text.count("check VIDGEN_VOICE") == 1


def test_voice_that_worked_keeps_its_retries_after_dropped_audio(edge_outcomes, tmp_path):
    outcomes, attempts = edge_outcomes
    outcomes.extend([[], NoAudioReceived("a"), []])
    assert speak_scenes(tmp_path, 3) == ["edge-tts", "espeak", "edge-tts"]
    assert attempts == [5, 5, 5]
