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
