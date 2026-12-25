"""Step 2: narration text -> voice audio + per-word timings (for captions).

Engines, best first:
  edge-tts   free neural voices, no key, gives exact word timings (needs internet; retried with backoff,
             because the service drops requests intermittently)
  say        macOS built-in
  pico2wave  offline (apt install libttspico-utils)
  espeak-ng  offline, robotic, always installable
Word timings from engines that don't report them are estimated from syllable weight.
"""
import asyncio
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterable, Awaitable, Callable, List, Optional, Set, Tuple

from .retry import call_with_retry
from .util import env, ffprobe_duration, has, log, run

# The Multilingual variant of this voice drops requests (NoAudioReceived) far more often: measured
# 2026-12-24, 5/12 calls succeeded against 24/24 for en-US-AndrewNeural and en-US-AriaNeural.
EDGE_VOICE = "en-US-AndrewNeural"
# ...but EDGE_VOICE returns no audio at all for non-Latin scripts (Russian, Japanese, Arabic).
EDGE_VOICE_NON_LATIN = "en-US-AndrewMultilingualNeural"
EDGE_ATTEMPTS = 5
EDGE_RETRY_DELAY = 1.0


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Speech:
    wav: Path
    duration: float
    words: list[Word]
    engine: str


@dataclass
class EdgeSession:
    """What earlier scenes of one run learned about edge-tts, so later scenes don't repeat a hopeless wait."""
    unreachable: bool = False
    working_voices: Set[str] = field(default_factory=set)
    silent_voices: Set[str] = field(default_factory=set)


def _weight(word: str) -> float:
    syll = max(1, len(re.findall(r"[aeiouy]+", word.lower())))
    pause = 1.2 if word[-1:] in ",;:" else 2.0 if word[-1:] in ".!?" else 0
    return syll + pause


def estimate_words(text: str, duration: float, lead: float = 0.05) -> list[Word]:
    words = text.split()
    weights = [_weight(w) for w in words]
    total = sum(weights) or 1
    t, out = lead, []
    span = max(0.1, duration - lead - 0.1)
    for w, wt in zip(words, weights):
        d = span * wt / total
        out.append(Word(w, t, t + d))
        t += d
    return out


def _to_wav(src: Path, dst: Path) -> None:
    run(["ffmpeg", "-y", "-v", "error", "-i", src, "-ar", "44100", "-ac", "1", dst])


async def _write_edge_stream(chunks: AsyncIterable[dict], mp3: Path) -> List[Word]:
    """Write audio chunks to `mp3` and collect word timings (edge reports them in 100 ns units).

    A stream that fails part-way deletes the partial mp3, so a retry never inherits half a file.
    """
    words = []
    try:
        with open(mp3, "wb") as f:
            async for chunk in chunks:
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    s = chunk["offset"] / 1e7
                    words.append(Word(chunk["text"], s, s + chunk["duration"] / 1e7))
    except BaseException:
        # outside the `with`, so the handle is closed first: Windows can't delete an open file
        mp3.unlink(missing_ok=True)
        raise
    return words


async def _edge(text: str, voice: str, mp3: Path) -> List[Word]:
    import edge_tts
    # a Communicate can stream only once, so every attempt builds its own
    comm = edge_tts.Communicate(text, voice, rate=env("VIDGEN_TTS_RATE") or "+8%", boundary="WordBoundary")
    return await _write_edge_stream(comm.stream(), mp3)


def is_transient_edge_error(e: BaseException) -> bool:
    """True for failures a later attempt can fix: dropped audio, network blips, 5xx and 429."""
    import aiohttp
    from edge_tts.exceptions import NoAudioReceived, WebSocketError
    if isinstance(e, (NoAudioReceived, WebSocketError)):
        return True
    # these are all ClientErrors, so they must be checked before the general case
    if isinstance(e, (aiohttp.ClientConnectorCertificateError, aiohttp.InvalidURL)):
        return False
    if isinstance(e, aiohttp.ClientResponseError):
        return e.status >= 500 or e.status == 429
    return isinstance(e, (aiohttp.ClientError, asyncio.TimeoutError, TimeoutError, ConnectionError))


def is_connection_error(e: BaseException) -> bool:
    """True when the service could not be reached or the connection broke, rather than it answering badly."""
    import aiohttp
    return isinstance(e, (aiohttp.ClientConnectionError, asyncio.TimeoutError, TimeoutError, ConnectionError))


def default_edge_voice(text: str) -> str:
    """The default voice that can speak `text`: any letter outside the Latin script needs the multilingual one."""
    latin = all("LATIN" in unicodedata.name(c, "") for c in text if c.isalpha())
    return EDGE_VOICE if latin else EDGE_VOICE_NON_LATIN


def edge_retry_settings(get: Callable[[str], Optional[str]]) -> Tuple[int, float]:
    """(attempts, base delay) from VIDGEN_TTS_ATTEMPTS / VIDGEN_TTS_RETRY_DELAY; a bad value warns and uses the default."""
    attempts, base_delay = EDGE_ATTEMPTS, EDGE_RETRY_DELAY
    raw = get("VIDGEN_TTS_ATTEMPTS")
    if raw:
        try:
            attempts = int(raw)
            if attempts < 1:
                raise ValueError
        except ValueError:
            log.warning("tts: VIDGEN_TTS_ATTEMPTS=%r is not a whole number >= 1, using %d", raw, EDGE_ATTEMPTS)
            attempts = EDGE_ATTEMPTS
    raw = get("VIDGEN_TTS_RETRY_DELAY")
    if raw:
        try:
            base_delay = float(raw)
            if not 0 <= base_delay < float("inf"):  # also rejects nan
                raise ValueError
        except ValueError:
            log.warning("tts: VIDGEN_TTS_RETRY_DELAY=%r is not a finite number >= 0, using %.1f", raw, EDGE_RETRY_DELAY)
            base_delay = EDGE_RETRY_DELAY
    return attempts, base_delay


def edge_words(text: str, voice: str, mp3: Path, *, attempts: int, base_delay: float,
               sleep: Callable[[float], None],
               edge: Callable[[str, str, Path], Awaitable[List[Word]]]) -> List[Word]:
    """Run `edge` (one fresh event loop per attempt), retrying transient failures with backoff."""
    def on_retry(n: int, e: Exception, delay: float) -> None:
        log.warning("tts: edge-tts attempt %d/%d failed (%s), retrying in %.1fs", n, attempts, str(e)[:120], delay)

    return call_with_retry(lambda: asyncio.run(edge(text, voice, mp3)), attempts=attempts, base_delay=base_delay,
                           is_transient=is_transient_edge_error, sleep=sleep, on_retry=on_retry)


def edge_words_in_session(text: str, voice: str, mp3: Path, session: EdgeSession) -> List[Word]:
    """edge_words with the configured retries, recording in `session` what the outcome says about later scenes."""
    from edge_tts.exceptions import NoAudioReceived
    attempts, base_delay = edge_retry_settings(env)
    if voice in session.silent_voices:
        attempts = 1
    try:
        words = edge_words(text, voice, mp3, attempts=attempts, base_delay=base_delay, sleep=time.sleep, edge=_edge)
    except NoAudioReceived:
        # a mistyped voice looks exactly like dropped audio, unless the voice has already worked in this run
        if voice not in session.working_voices and voice not in session.silent_voices:
            session.silent_voices.add(voice)
            log.warning("tts: no audio from voice %r; if it keeps failing, check VIDGEN_VOICE. "
                        "Later scenes try it once each until it works", voice)
        raise
    except Exception as e:
        if is_connection_error(e):
            session.unreachable = True
            log.warning("tts: edge-tts is unreachable, skipping it for the rest of this run")
        raise
    session.working_voices.add(voice)
    session.silent_voices.discard(voice)
    return words


def synthesize(text: str, out_wav: Path, engine: Optional[str] = None, *, session: EdgeSession) -> Speech:
    """Speak `text` with the first engine that works. Share one `session` between the scenes of a run."""
    order = [engine] if engine else ["edge", "say", "pico", "espeak"]
    for eng in order:
        try:
            if eng == "edge":
                if session.unreachable:
                    continue
                mp3 = out_wav.with_suffix(".mp3")
                voice = env("VIDGEN_VOICE") or default_edge_voice(text)
                words = edge_words_in_session(text, voice, mp3, session)
                _to_wav(mp3, out_wav)
                dur = ffprobe_duration(out_wav)
                # edge drops punctuation from word text; re-attach it from the source for captions
                src = text.split()
                if len(src) == len(words):
                    for w, s in zip(words, src):
                        w.text = s
                return Speech(out_wav, dur, words or estimate_words(text, dur), "edge-tts")
            if eng == "say" and sys.platform == "darwin" and has("say"):
                aiff = out_wav.with_suffix(".aiff")
                run(["say", "-o", aiff, text])
                _to_wav(aiff, out_wav)
            elif eng == "pico" and has("pico2wave"):
                raw = out_wav.with_suffix(".pico.wav")
                run(["pico2wave", "-l", "en-US", "-w", raw, text])
                # pico is a little slow and thin: speed up slightly, warm it with a low shelf
                run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-af",
                     "atempo=1.08,bass=g=3:f=180,highpass=f=70,loudnorm=I=-16",
                     "-ar", "44100", "-ac", "1", out_wav])
            elif eng == "espeak" and has("espeak-ng"):
                run(["espeak-ng", "-v", "en-us", "-s", "160", "-w", out_wav, text])
            else:
                continue
            dur = ffprobe_duration(out_wav)
            return Speech(out_wav, dur, estimate_words(text, dur), eng)
        except Exception as e:
            log.warning("tts: %s failed: %s", eng, str(e)[:200])
    raise RuntimeError("no TTS engine worked; install edge-tts (pip) or espeak-ng")
