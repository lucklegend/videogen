# 0002 Web UI and job queue

## Asked for
Idea 4 from TICKET.md: a small web UI and job queue (FastAPI plus a worker) so non-devs can:
1. submit a topic,
2. preview the script,
3. swap a clip,
4. re-render one scene without redoing the whole video.

## Why
vidgen is a command-line tool today, and changing one scene means running the whole video again.

## What the code does today (read 2027-01-01)
- `pipeline.generate()` runs every step in one call. Nothing can pause after the script for a preview, and it reports
  progress only through the log.
- A finished run does not save all that a re-render needs. `script.json` and `report.json` leave out the word timings,
  the timeline, each scene's chosen file with its kind and credit, and the original card and music arguments.
- `MediaFinder.find()` downloads the first usable match. It cannot list alternatives to choose from.
- Scene clips are separate files (`work/scene_NN.mp4`), so one can be rendered alone. The final mp4 still has to be
  assembled again, because the crossfades, captions and audio mix cover the whole video.
- Swapping a clip keeps the timeline. Changing a narration changes that scene's length, which moves every later scene,
  the captions and the music.
- `redo_thumbnails()` uses the first file matching `sNN_*` in `work/media`. If a swap leaves the old file there, the
  thumbnails can show the old clip.
- `credits.txt` and the credits in `upload.txt` list every asset, so a swap has to update both.

## Constraints
- The CLI keeps working as it does now, except that it tries free services first (decided below).
- No API key is required for any step.
- CI runs Python 3.9 and 3.13 on Linux and Windows. Tests use no network, API keys or ffmpeg.

## Decided by the user (2027-01-01)
- One person uses it on their own computer. No sign-in for now, not reachable from other machines.
  "For now" is the user's wording: sign-in may come later.
- The script can be edited in the preview, before rendering starts.
- Re-rendering a scene can change its clip, headline and narration. New narration changes the scene's length, so
  everything after it shifts.
- A clip is swapped by picking from search results or by uploading a file.

Added by the user the same day, while planning was under way:
- A config page in the web UI where the user enters their API keys.
- Limits on API key use, set on the config page: a maximum number of requests per day for each service (confirmed by
  the user).
- Free options are the default and paid ones are optional. The user's words: "put all free as default and paid as
  optional".
- The web UI guides the user through installing Ollama on their own computer. It does not install it for them.
- The command line also uses free services first. A paid service runs only when it is chosen, for example with `--llm`.
- The web UI requires Python 3.10 or newer. The command line keeps supporting 3.9.

## Plan (written 2027-01-02, step 1 under way)

### Questions for the user
Each has a default the plan uses unless the user says otherwise. Question 1 is answered, 2 and 3 are open.
1. **Is Gemini free or paid?** Decided by the user on 2027-01-02: paid, so it is optional like Claude and OpenAI. It has
   a free tier, but the same key bills if billing is switched on, and vidgen cannot tell which applies. This changes what happens today: the run of
   2026-12-31 used Gemini without being asked to, and after step 1 it needs `--llm gemini`.
2. **Do the daily limits also apply to the command line?** Default: yes, since both use the same keys. With no limit
   set, which is how it starts, the command line is unaffected.
3. **What can be edited in the script preview?** Default: the title, and each scene's narration, headline and search
   words. Adding, removing and reordering scenes are left out.

### Design
- **Saved state.** Each run folder gets a `project.json`: topic, format, music choice and seed, cards, and for each
  scene its text, voice file, duration, word timings, and the chosen asset with its kind, source, credit and a unique
  key. Paths are relative to the run folder. Cards and a user's music track are copied into `work/`, so a later
  re-render does not depend on the originals. Runs made before this have no `project.json`: the UI shows them but
  cannot re-render their scenes.
- **Stages.** `generate()` becomes three calls: write the script, render everything, re-render one scene. The CLI runs
  the first two back to back. The web UI stops between them for the preview. Progress is reported through a callback
  passed in by the caller.
- **What a scene change redoes.** Other scenes keep their voice and clip files in every case.

  | Change | Redone for that scene | Redone for the whole video |
  |---|---|---|
  | Headline | nothing | captions, final mp4 |
  | Clip | scene clip | final mp4, `thumbnail.jpg`, thumbnails, `credits.txt`, credits in `upload.txt` |
  | Narration | voice, scene clip (its length changes) | timeline, captions, music, final mp4 |

  Existing hooks and upload text are kept, and no LLM is called. The user can ask for new ones, as with
  `--thumbnails` and `--upload-text` today.
- **Failed re-renders leave the old video usable.** New files get new names, and `project.json` is replaced last, so it
  always points at a complete set. The final mp4 gets a new name too (`<title>-v2.mp4`), because Windows refuses to
  replace a file the browser is still playing. Old files are deleted afterwards where possible.
- **Queue.** One worker thread inside the web process runs one job at a time. Jobs are kept in SQLite (standard library)
  in `.vidgen/`, next to `.env` and ignored by git. A job that was running when the app stopped is marked as
  interrupted and can be started again.
- **Keys and limits.** The config page edits `.env`, which the CLI already reads, and keeps its comments and other
  lines. Limits are stored there too, for example `VIDGEN_LIMIT_PEXELS=200`. Empty means no limit, 0 means never use.
  Limits cover the five services that take a key: Anthropic, OpenAI, Gemini, Pexels and Pixabay. Every API request
  counts, retries included; file downloads do not. Counts live in the same SQLite file and reset at local midnight.
- **Pages.** FastAPI with Jinja templates and a bundled copy of htmx. No JavaScript of our own and no Node build step.

### Steps
Each step is its own pull request and leaves the CLI working.

**1. Free services first** (`script.py`, `cli.py`, `README.md`, `.env.example`)
- Mark each LLM provider as free or optional. With no `--llm`, try Ollama, then Pollinations, then the template.
- An optional provider runs only when named. This covers the script, hooks and upload text.
- Stock media needs no change: every source in it is free.
- Done when: with all LLM keys set and no `--llm`, a test shows that no keyed LLM provider is called.

**2. Daily limits** (new `usage.py`; `script.py`, `media.py`, `cli.py`)
- A usage counter is passed into `ask_llm()` and `MediaFinder`, and is asked before each request.
- A stock source at its limit is skipped for the run with a warning, and the next source is tried.
- A chosen LLM at its limit stops the script step with a clear message instead of quietly using the template. After
  the video is rendered, hooks and upload text fall back to the script's own text, so the render is not lost.
- Done when: tests cover the limit, the midnight reset, retries being counted, and two processes counting at once.

**3. Saved state and stages** (new `project.py` and `render.py`; `pipeline.py`)
- Add `project.json` and split `generate()` as described above.
- `redo_thumbnails()` and `redo_upload_text()` read `project.json` when it exists, and work as now when it does not.
- Done when: a CLI run produces the same set of files as before plus `project.json`, and state survives a save and
  load with its word timings intact.

**4. Clip choices** (`media.py`, new `sources.py`)
- Split each source into a search that returns a list of candidates and a separate download. `find()` takes the first
  unused candidate, as it does now.
- Put the item id in Openverse and Wikimedia file names. Today both use one fixed name per scene, so a swap would
  overwrite the clip in use.
- Check Pexels' and Pixabay's current API terms on caching and on showing previews before building the results page.
- Some tests in `tests/test_media.py` call the private source methods directly and will need updating.
- Done when: a search returns several candidates without downloading any, and clips already in the video are marked.

**5. Re-render one scene** (`render.py`)
- Accept a new headline, narration, and clip, where the clip is either a candidate or a local file.
- Done when: tests check each row of the table above, and a forced ffmpeg failure leaves the old `project.json` and
  video in place. Also check one real re-render of each kind by watching the result.

**6. Web app: submit, preview, render** (new `vidgen/web/`; `pyproject.toml`, CI)
- Start it with `python -m vidgen.web`. On Python 3.9, or without ffmpeg, it exits with a message saying what is needed.
- Pages: list of videos; new video (topic, length, format, LLM choice with free as the default); script preview and
  edit; progress; finished video with downloads.
- An empty narration is reported as an error. `validate()` would silently drop the scene.
- New dependencies go in a `web` extra, so the CLI install does not change. Add `vidgen.web` and its templates to the
  package list, which names only `vidgen` today.
- CI: add Python 3.10, install the web extra on 3.10 and 3.13, and skip the web tests on 3.9.
- Done when: a topic goes from form to finished video in the browser, and a restart in the middle of a job shows it as
  interrupted.

**7. Web app: change a scene** (`vidgen/web/`)
- Edit the headline and narration, pick a clip from search results, or upload one.
- Uploads: accept the image and video types that ffmpeg and Pillow already handle here, cap the size, choose the file
  name ourselves, and check the contents with ffprobe or Pillow before using it. Credit it as supplied by the user.
- Done when: all three kinds of change work in the browser on a real video.

**8. Web app: config page and Ollama guide** (`vidgen/web/`, `README.md`)
- Keys: show only whether a key is set, and never send a saved key back to the browser. A key set in the shell
  overrides `.env`, so show it as set elsewhere and not editable.
- Limits: show today's count next to each limit.
- Ollama: show the README's install steps with commands to copy, and check whether the server is running and the
  model has been downloaded. The app installs nothing.
- Done when: a saved key and limit are used by the next web job and the next CLI run.

Step 4 can be done before or after step 3. Steps 5 and later need both.

### Security
There is no sign-in, but any website open in the same browser can still send requests to a local server.
- Listen on 127.0.0.1 only, with no option to change it.
- Reject requests whose Host is not this app, and changes whose Origin is another site.
- Serve files only from known run folders, never from a path taken from the request.
- Apply these checks in one place, so sign-in can be added there later.
- Get a security review of steps 6 to 8 before they merge.

### Risks
- Ollama on a slow machine can take up to its 180 s timeout for each of the script, hooks and upload text before
  Pollinations is tried.
- Free-first may give weaker scripts than Gemini does today. The preview lets web users fix them; CLI users can pass
  `--llm`.
- Without an offline voice, which is the usual case on Windows, rendering and narration changes need edge-tts to be
  reachable.

### Out of scope
Sign-in, access from other machines, several users, cancelling a running job, rendering videos in parallel, music and
intro/outro cards in the web form (the CLI keeps them), and the other ideas in TICKET.md.
