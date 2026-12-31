"""Orchestrates the whole run: topic -> script -> voice -> visuals -> captions -> music -> mp4."""
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Optional

from PIL import Image, ImageDraw, ImageFont

from . import assemble, captions, music, script, tts
from .hooks import pick_hooks
from .media import GENERATED_CREDIT, MediaFinder
from .posting import pick_post, write_upload_text
from .thumbnails import write_thumbnails
from .util import log, run, write_json

FORMATS = {"vertical": (1080, 1920), "landscape": (1920, 1080), "square": (1080, 1080)}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "video"


def thumbnail(src_img: Path, title: str, w: int, h: int, out: Path) -> None:
    img = Image.open(src_img).convert("RGB")
    scale = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1))
    left, top = (img.width - w) // 2, (img.height - h) // 2
    img = img.crop((left, top, left + w, top + h))
    shade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle([0, int(h * 0.55), w, h], fill=(0, 0, 0, 150))
    img = Image.alpha_composite(img.convert("RGBA"), shade)
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(assemble.FONTS_DIR / "InterDisplay-Black.otf"), int(w * 0.09))
    words, lines, cur = title.upper().split(), [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if d.textlength(trial, font=font) > w * 0.86 and cur:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    lines.append(cur)
    y = int(h * 0.62)
    for line in lines[:4]:
        tw = d.textlength(line, font=font)
        d.text(((w - tw) / 2, y), line, font=font, fill=(255, 229, 0), stroke_width=6, stroke_fill=(0, 0, 0))
        y += int(font.size * 1.1)
    img.convert("RGB").save(out, quality=90)


def write_credits(path: Path, credits: List[str], music_src: str) -> None:
    lines = [f"Scene {i}: {credit}" for i, credit in enumerate(credits, 1)] + [f"Music: {music_src}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _record_provider(run_dir: Path, step: str, provider: str) -> None:
    path = run_dir / "report.json"
    if path.is_file():
        report = json.loads(path.read_bytes())
        report.setdefault("providers", {})[step] = provider
        write_json(path, report)


def redo_upload_text(run_dir: Path, llm: Optional[str] = None) -> Path:
    """Write a new upload.txt for a finished run. Its hooks and thumbnails stay as they are."""
    s = script.validate(json.loads((run_dir / "script.json").read_bytes()))
    credits_file = run_dir / "credits.txt"
    lines = credits_file.read_text(encoding="utf-8").splitlines() if credits_file.is_file() else []
    credits = [re.sub(r"^Scene \d+: ", "", ln) for ln in lines if ln.startswith("Scene ")]
    credits = [c for c in credits if c != GENERATED_CREDIT]  # nobody to credit, as in generate()
    hooks, _ = pick_hooks(s, use_llm=False)
    s.pop("post", None)
    s["post"], provider = pick_post(s, only=llm)
    write_upload_text(run_dir / "upload.txt", s["post"], hooks, credits)
    write_json(run_dir / "script.json", s)
    _record_provider(run_dir, "post", provider)
    return run_dir / "upload.txt"


def redo_thumbnails(run_dir: Path, llm: Optional[str] = None) -> Path:
    """Write new hooks and thumbnails for a finished run, from its script and downloaded footage."""
    s = script.validate(json.loads((run_dir / "script.json").read_bytes()))
    media = run_dir / "work" / "media"
    sources = []
    for i in range(len(s["scenes"])):
        found = sorted(media.glob(f"s{i:02d}_*"))
        if not found:
            raise FileNotFoundError(f"no footage for scene {i + 1} in {media}")
        sources.append(found[0])
    s.pop("hooks", None)
    s["hooks"], provider = pick_hooks(s, only=llm)
    write_thumbnails(s["hooks"], sources, run_dir / "thumbnails", run_dir / "work")
    write_json(run_dir / "script.json", s)
    _record_provider(run_dir, "hooks", provider)
    return run_dir / "thumbnails"


def generate(topic: str, out_dir: Path, seconds: int = 60, fmt: str = "vertical",
             script_file: Optional[str] = None, llm: Optional[str] = None, tts_engine: Optional[str] = None,
             music_arg: Optional[str] = None, offline: bool = False,
             intro: Optional[str] = None, outro: Optional[str] = None, card_seconds: float = 2.5) -> Path:
    t0 = time.time()
    w, h = FORMATS[fmt]
    run_dir = out_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug(topic)}"
    work = run_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    report = {"topic": topic, "format": f"{w}x{h}", "providers": {}}

    # 1. script
    if script_file:
        s = script.validate(json.loads(Path(script_file).read_bytes()))
        report["providers"]["script"] = f"file: {Path(script_file).name}"
    else:
        s, provider = script.write_script(topic, seconds, only=llm)
        report["providers"]["script"] = provider
    write_json(run_dir / "script.json", s)

    # 2. voice (sequential: edge-tts rate limits parallel sockets)
    session = tts.EdgeSession()
    speeches = [tts.synthesize(sc["narration"], work / f"voice_{i:02d}.wav", tts_engine, session=session)
                for i, sc in enumerate(s["scenes"])]
    report["providers"]["voice"] = sorted({sp.engine for sp in speeches})
    timeline = assemble.plan_timeline([sp.duration for sp in speeches],
                                      intro=card_seconds if intro else 0.0, outro=card_seconds if outro else 0.0)
    slots = [tl for tl in timeline if "voice_at" in tl]
    total = timeline[-1]["start"] + timeline[-1]["length"]

    # 3. visuals: search sequentially (dedupe), render scene clips in parallel
    finder = MediaFinder(work, w, h, offline=offline)
    assets = [finder.find(sc["search"], i, tl["length"]) for i, (sc, tl) in enumerate(zip(s["scenes"], slots))]
    report["providers"]["visuals"] = [a.source for a in assets]
    with ThreadPoolExecutor(max_workers=4) as pool:
        clips = list(pool.map(
            lambda a: assemble.render_scene(a[1], slots[a[0]]["length"], w, h, a[0], work / f"scene_{a[0]:02d}.mp4"),
            enumerate(assets)))
    if intro:
        clips.insert(0, assemble.render_card(Path(intro), timeline[0]["length"], w, h, work / "intro.mp4"))
    if outro:
        clips.append(assemble.render_card(Path(outro), timeline[-1]["length"], w, h, work / "outro.mp4"))
    cards = {name: Path(img).name for name, img in (("intro", intro), ("outro", outro)) if img}
    if cards:
        report["cards"] = cards

    # 4. captions
    cap_scenes = [{"start": tl["voice_at"], "headline_at": tl["start"], "duration": tl["length"] - assemble.LEAD,
                   "words": sp.words, "headline": sc.get("headline", "")}
                  for sc, sp, tl in zip(s["scenes"], speeches, slots)]
    captions.build(cap_scenes, w, h, work / "captions.ass", run_dir / "captions.srt")

    # 5. music
    track, music_src = music.pick_music(music_arg, total, work / "music.wav", seed=int(hashlib.md5(topic.encode()).hexdigest()[:4], 16))
    report["providers"]["music"] = music_src

    # 6. assemble
    final = run_dir / f"{slug(s['title'])}.mp4"
    assemble.assemble(clips, timeline, [sp.wav for sp in speeches], track, work / "captions.ass", final, work)

    # extras for posting
    thumb_src = next((a.path for a in assets if a.kind == "image"), None)
    if thumb_src is None:
        thumb_src = work / "thumb_frame.jpg"
        run(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", clips[0], "-frames:v", "1", thumb_src])
    thumbnail(thumb_src, s["title"], w, h, run_dir / "thumbnail.jpg")
    # a script file means "don't call an LLM", so its own hooks and upload text are used, or its headlines
    s["hooks"], report["providers"]["hooks"] = pick_hooks(s, use_llm=not script_file, only=llm)
    s["post"], report["providers"]["post"] = pick_post(s, use_llm=not script_file, only=llm)
    write_json(run_dir / "script.json", s)
    write_upload_text(run_dir / "upload.txt", s["post"], s["hooks"], [a.credit for a in assets if a.source != "generated"])
    write_thumbnails(s["hooks"], [a.path for a in assets], run_dir / "thumbnails", work)
    write_credits(run_dir / "credits.txt", [a.credit for a in assets], music_src)
    report.update(duration_s=round(total, 1), render_time_s=round(time.time() - t0, 1),
                  output=final.name)
    write_json(run_dir / "report.json", report)
    log.info("done: %s (%.1fs video, built in %.0fs)", final, total, time.time() - t0)
    return final
