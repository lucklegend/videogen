# 0001 Retry edge-tts and add a pytest suite

## Asked for
1. Retry the edge-tts call in `vidgen/tts.py` with backoff.
2. Add a pytest suite that needs no network and no ffmpeg rendering.
3. Open a pull request.

## Why
A smoke test on 2026-12-24 (`--script examples/ocean-salty.json --offline`, intro and outro cards) crashed
with `RuntimeError: no TTS engine worked`. Measured directly, edge-tts fails about 4 calls in 10 with
`edge_tts.exceptions.NoAudioReceived` ("No audio was received"). The failures are intermittent: the same
text and options succeed on a later attempt. vidgen calls edge-tts once per scene with no retry, then falls back to
`say` (macOS), `pico2wave` and `espeak-ng` (Linux), none of which exist on Windows. A 7-scene script
therefore finishes only about 3% of the time on Windows today.

## Scope of the test suite
Word-timing estimation, captions and SRT output, script JSON validation, timeline maths, and the new retry.
Nothing that calls the network or renders video.

## Out of scope
A Windows offline voice (System.Speech) was proposed and not chosen.

## Delivered (2026-12-24)
- edge-tts is retried with exponential backoff: 5 tries per scene, waits 1, 2, 4, 8 s. Only transient errors are
  retried (NoAudioReceived, WebSocketError, aiohttp connection/timeout errors, HTTP 5xx and 429). Anything else
  falls through to the next engine at once. Tunable with VIDGEN_TTS_ATTEMPTS and VIDGEN_TTS_RETRY_DELAY; a bad
  value logs a warning and uses the default.
- A failed edge-tts stream deletes its partial mp3, so a retry never inherits half a file.
- Default voice changed from en-US-AndrewMultilingualNeural to en-US-AndrewNeural. The works-check showed the
  retry alone was not enough: the Multilingual voice succeeded on 5/12 calls against 24/24 for AndrewNeural and
  AriaNeural, and one scene failed all 5 tries. VIDGEN_VOICE still overrides it.
- pytest suite, 125 tests, no network/ffmpeg/sleeps: retry helper, edge-tts wiring and error classification,
  synthesize() voice choice and fallback, word timing, captions/SRT, script validation, timeline maths incl.
  intro/outro cards. pytest is a dev extra (pyproject) and requirements-dev.txt.

Files: vidgen/retry.py (new), vidgen/tts.py, tests/*.py (new), pyproject.toml, requirements-dev.txt (new),
.gitignore, .env.example, README.md.

Decisions the diff does not explain:
- The retry is generic (vidgen/retry.py) and takes `sleep` as a required argument, so the clock is visible at
  the call site and tests never wait.
- Every attempt builds a new edge_tts.Communicate in its own asyncio.run: Communicate.stream() runs only once.
- requirements-dev.txt holds only pytest, not `-r requirements.txt`: the project pins aiohttp<3.9 on Python 3.9,
  which would downgrade the installed 3.11.18.
- Known, left alone: captions._ts formats 59.996 s as "0:00:60.00"; the tests avoid pinning that behaviour.
- No security review was run.

## Code review fixes (2026-12-25)
- Non-Latin narration defaults to en-US-AndrewMultilingualNeural: AndrewNeural returns no audio for it.
- One EdgeSession is shared by a run's scenes. Once retries are exhausted by connection errors, edge-tts is skipped
  for the rest of the run. A voice that has never worked gets one try per scene after its first exhausted cycle.
- Certificate and invalid-URL errors are no longer retried.
- Backoff is computed lazily and capped at each step, so a huge VIDGEN_TTS_ATTEMPTS cannot overflow.
- validate() drops scenes whose narration has no letter or digit.
- --script files are read, and the output JSON written, as UTF-8 instead of the Windows code page, which broke
  non-Latin narration.
