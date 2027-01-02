# vidgen: topic in, mp4 out

A prototype automated video generator. You give it a topic, and it writes the script, records the voiceover, finds footage, adds animated captions and music, and renders a ready-to-post mp4 (vertical 1080x1920 by default, so it's ready for Shorts, Reels and TikTok).

```bash
python -m vidgen "why the ocean is salty"
```

## How you use it

```mermaid
flowchart TD
    setup["Set up once: install ffmpeg and the Python packages"] --> keys["Optional: add API keys to .env, or install Ollama"]
    keys --> start{"Do you have your own script?"}
    start -- "No" --> topic["Run vidgen with a topic"]
    start -- "Yes" --> file["Run vidgen with a topic and --script"]
    topic --> llm["An LLM writes the script"]
    llm --> build
    file --> build["vidgen records the voice, finds footage, adds captions and music, and renders the video"]
    build --> out["Output folder: video, thumbnails, upload.txt, captions and credits"]
    out --> check{"Happy with it?"}
    check -- "New thumbnails" --> thumbs["Run --thumbnails on the folder"]
    check -- "New upload text" --> text["Run --upload-text on the folder"]
    check -- "Change the script" --> edit["Edit a copy of script.json"]
    thumbs --> out
    text --> out
    edit -- "makes a whole new video" --> file
    check -- "Yes" --> post["Upload the video and paste in the text from upload.txt"]
```

The commands for each step are under [Setup](#setup) and [Usage](#usage).

## What it does on its own

| Step | What happens | Providers (tried in order) |
|---|---|---|
| 1. Script | LLM writes a hook, 4 to 8 scenes and a call to action. Each scene gets narration, a stock-footage search query and a short on-screen headline. The output is strict JSON. | Local Ollama, Pollinations (both free, no key), then an offline template. Claude, OpenAI or Gemini only when chosen with `--llm` |
| 2. Voiceover | Each scene's narration becomes speech, along with **per-word timestamps** for the captions | edge-tts (free neural voices, no key; retried with backoff, see `VIDGEN_TTS_ATTEMPTS` and `VIDGEN_TTS_RETRY_DELAY` in `.env.example`), macOS `say`, pico2wave, espeak-ng |
| 3. Visuals | Searches stock footage per scene. It never reuses a clip, tries shorter queries if nothing matches, retries dropped connections, and skips any source that stays down. | Pexels video, Pixabay video, Pexels photo, Pixabay photo, Openverse (CC, no key), Wikimedia Commons (CC, no key), then generated art |
| 4. Motion | Video clips are cropped to fit the frame and color-graded. Stills get a Ken Burns zoom/pan that alternates direction between scenes. Scenes are joined with crossfades and slide transitions. | ffmpeg (`zoompan`, `xfade`) |
| 5. Captions | Short-form style: 1 to 3 words on screen, with the spoken word highlighted and a little pop on each new group. A headline badge appears at the top of each scene. Also writes an `.srt` file. | ASS subtitles burned in with libass, using the bundled Inter font |
| 6. Music | Uses your track or folder if you give one. Otherwise it **composes a royalty-free lo-fi bed** (chords, bass, arpeggio, soft drums) with numpy, so there's no licensing risk. | numpy synth |
| 7. Mix and render | The voice is loudness-normalised and the music is **side-chain ducked** under it. Output is H.264/AAC at -15 LUFS with faststart. | ffmpeg |
| 8. Thumbnails | Writes 3 hooks (short click-worthy lines with a matching post title) and draws each one over the sharpest frame of a fitting scene, sized for YouTube (1280x720), YouTube Shorts and Facebook Reels (1080x1920) | Same LLMs as the script, then the scene headlines; Pillow |
| 9. Upload text | `upload.txt` with a YouTube title, description and tags, a Facebook caption and the hooks, ready to copy and paste. Kept within YouTube's length limits, with the footage credits included | Same LLMs as the script, then the script's own text |
| 10. Extras | `thumbnail.jpg` with the title, `credits.txt` (attribution for every asset), `script.json`, and `report.json` (which provider handled each step and how long the render took) | Pillow |

Every step has a free option, so **no API key is required.** Keys only make the result better. To run with no internet, you also need an offline voice on your PATH: pico2wave, espeak-ng or macOS `say` (built in). The other steps have built-in fallbacks, but if no voice engine works, the run stops with an error.

## Setup

Needs Python 3.9+ and ffmpeg.

```bash
# macOS:   brew install ffmpeg
# Ubuntu:  sudo apt install ffmpeg            (optional offline voice: libttspico-utils)
# Windows: winget install ffmpeg

python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # optional: paste in any keys you have
```

### API keys (all optional)

| Key | What it unlocks | Cost |
|---|---|---|
| `PEXELS_API_KEY` | Real stock **video** and photos (the biggest quality jump) | Free: pexels.com/api |
| `PIXABAY_API_KEY` | A second stock video and photo library | Free: pixabay.com/api/docs |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` | Scripts, hooks and upload text written by that LLM, when you choose it with `--llm` | Pay-as-you-go (Gemini also has a free tier) |

vidgen never uses a paid LLM on its own. Setting an LLM key is not enough: add `--llm anthropic`, `--llm openai` or `--llm gemini` to the command. Gemini counts as paid because its key is billed once billing is switched on.

No key is needed for the neural voice (edge-tts), the CC photos (Openverse and Wikimedia), or the music.

### Local LLM with Ollama (free, no key, works offline)

[Ollama](https://ollama.com) runs an LLM on your own machine, so you get topic-specific scripts with no API key, no usage limits and no internet. vidgen tries it first whenever an Ollama server is running at `localhost:11434`.

1. Install Ollama from [ollama.com/download](https://ollama.com/download). On Windows and macOS it runs in the background after installing (look for the llama icon in the tray or menu bar). On Linux, or if it isn't running, start it with `ollama serve` in a separate terminal.
2. Download the model vidgen uses by default (about 4.9 GB, needs about 8 GB of RAM):

   ```bash
   ollama pull llama3.1
   ```

   On a machine with less memory, use a smaller model and point vidgen at it in `.env`:

   ```bash
   ollama pull llama3.2                 # about 2 GB
   # in .env: VIDGEN_OLLAMA_MODEL=llama3.2
   ```

3. Check the server is up. `curl http://localhost:11434` should print `Ollama is running`, and `ollama list` should show the model.
4. Run vidgen as usual. To use only Ollama, with no fallback to Pollinations (which is online), name it:

   ```bash
   python -m vidgen "why the ocean is salty" --llm ollama
   ```

Notes:

- If Ollama isn't running or fails, vidgen tries Pollinations, then the offline template. It does not switch to Claude, OpenAI or Gemini, even if their keys are set.
- The first request after Ollama starts is slow (the model has to load into memory). Later runs take a few seconds per script on a GPU, longer on CPU only.
- Use `OLLAMA_HOST` in `.env` if the server runs on another machine or port, for example `OLLAMA_HOST=http://192.168.1.20:11434`.
- If a run logs `script: ollama failed`, the server isn't running or the model hasn't been pulled. Check with steps 1 and 3.

## Usage

```bash
python -m vidgen "how bees make honey"                    # 60s vertical
python -m vidgen "the history of coffee" -d 90 -f landscape
python -m vidgen "black holes" --music ~/Music/royalty-free/   # pick a track from a folder
python -m vidgen "x" --script examples/ocean-salty.json      # skip the LLM, use your own script
python -m vidgen "black holes" --llm ollama                  # script from your local Ollama model
python -m vidgen "black holes" --llm gemini                  # a paid LLM, used only when you name it
python -m vidgen "black holes" --offline --llm ollama --tts pico   # fully offline (pico2wave or espeak for the voice)
python -m vidgen "black holes" --intro brand/logo.png --outro brand/subscribe.png --card-seconds 3   # your own opening and closing cards
python -m vidgen --thumbnails output/<run folder>            # new hooks and thumbnails for a finished video
python -m vidgen --upload-text output/<run folder>           # new title, description and tags for a finished video
```

With `--script`, no LLM is called for the thumbnails or the upload text either. They use the script's `hooks` and `post` if it has them (same shape as in any generated `script.json`), otherwise its titles, headlines and narration.

`--intro` and `--outro` add a still image before the first scene and after the last one, joined with the same crossfades as the scenes. The image is shown as-is: it is fitted inside the frame without cropping or colour grading, with black bars if its shape doesn't match the format. Use an image that is already sized for the format (for example 1080x1920 for vertical) to avoid the bars. The cards add to the video's length; the music plays under them, and they have no narration or captions.

Each run creates its own output folder:

```
output/20261028-234541-why-the-ocean-is-salty/
  why-is-the-ocean-salty.mp4   final video
  thumbnail.jpg                 cover image with the title
  thumbnails/                   youtube-N, youtube-shorts-N and facebook-reels-N .jpg (N = 1 to 3), plus hooks.txt
  upload.txt                    title, description, tags, Facebook caption and hooks to paste when uploading
  captions.srt                  separate caption track for uploading
  script.json                   the script that was used
  credits.txt                   attribution for every asset
  report.json                   which provider did each step, plus timings
  work/                         intermediate files (scene clips, voice wavs, .ass, filtergraph)
```

## Running the tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Run it from the repo root. The tests need no network, API keys or ffmpeg. GitHub Actions runs them on Linux and Windows for every pull request.

## About the sample video

`sample/why-is-the-ocean-salty.mp4` was rendered with a free Pixabay key:

```bash
python -m vidgen "why the ocean is salty" --script examples/ocean-salty.json
```

- the script came from `examples/ocean-salty.json` (the `--script` option), so no LLM was called
- the voice is the edge-tts neural voice
- the visuals are Pixabay videos and photos, plus one Wikimedia Commons photo; `sample/credits.txt` lists each source
- the music is composed by vidgen

Stock search results change, so a new run may pick different clips. With no keys and no internet, the same command still produces a video with generated art, as long as an offline voice is installed.

## Code map

```
vidgen/
  cli.py        argument parsing and .env loading
  pipeline.py   orchestration, thumbnail, report
  script.py     LLM providers, prompt, JSON validation, offline template
  hooks.py      thumbnail hooks: prompt, validation, headline fallback
  posting.py    upload text: prompt, YouTube limits, upload.txt
  thumbnails.py platform sizes and safe areas, frame picking, drawing
  tts.py        TTS engines and word-timing estimation
  media.py      stock search/download, dedupe, dead-source skipping, generated art
  captions.py   ASS word-highlight captions, headlines, SRT
  retry.py      retry with exponential backoff (used for edge-tts and stock media)
  music.py      procedural lo-fi composer, or a user track
  assemble.py   timeline maths, per-scene render, xfade chain, audio mix
  fonts/        Inter (SIL OFL)
tests/          pytest suite
```

## Known limits

- Without edge-tts, word timings are estimated from syllables, so captions can drift slightly. Forced alignment (whisperX) would fix that.
- Stock search is keyword-based. Picking the best clip from the results is the next big improvement (see TICKET.md).
- The `zoompan` render is CPU-bound. A 60 second video takes about 1.5 minutes on 4 cores.
