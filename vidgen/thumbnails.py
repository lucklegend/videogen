"""Thumbnails for each platform: a sharp frame from the footage with a hook on top.

Text stays inside a per-platform safe box, clear of the buttons, captions and timestamp the apps draw over a cover.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageStat

from .assemble import FONTS_DIR
from .util import ffprobe_duration, log, run

FONT = FONTS_DIR / "InterDisplay-Black.otf"
WHITE, YELLOW, BLACK = (255, 255, 255), (255, 229, 0), (0, 0, 0)
LINE_HEIGHT = 1.08
FRAME_SAMPLES = 6
VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv"}


@dataclass(frozen=True)
class Platform:
    name: str
    label: str
    size: tuple[int, int]
    box: tuple[float, float, float, float]  # safe area for text: left, top, right, bottom as fractions
    align: str  # "left" | "center"
    max_font: float  # fraction of the image height


PLATFORMS = [
    Platform("youtube", "YouTube video (16:9)", (1280, 720), (0.05, 0.08, 0.68, 0.90), "left", 0.27),
    Platform("youtube-shorts", "YouTube Shorts (9:16)", (1080, 1920), (0.07, 0.30, 0.93, 0.74), "center", 0.14),
    Platform("facebook-reels", "Facebook Reels (9:16)", (1080, 1920), (0.07, 0.20, 0.93, 0.64), "center", 0.14),
]


def sharpness(img: Image.Image) -> float:
    """Edge energy at a fixed size, so frames of one clip can be compared."""
    grey = img.convert("L").resize((480, 270))
    return ImageStat.Stat(grey.filter(ImageFilter.FIND_EDGES).crop((2, 2, 478, 268))).var[0]


def background(src: Path, work: Path) -> Image.Image:
    """The image itself, or the sharpest of a few frames spread over a video clip."""
    if src.suffix.lower() not in VIDEO_SUFFIXES:
        return Image.open(src).convert("RGB")
    length = ffprobe_duration(src)
    frames = []
    for i in range(FRAME_SAMPLES):
        out = work / f"thumb_{src.stem}_{i}.png"
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{length * (i + 0.5) / FRAME_SAMPLES:.2f}", "-i", src,
             "-frames:v", "1", out])
        with Image.open(out) as img:
            frames.append(img.convert("RGB"))
        out.unlink()
    return max(frames, key=sharpness)


def cover(img: Image.Image, w: int, h: int) -> Image.Image:
    scale = max(w / img.width, h / img.height)
    img = img.resize((max(w, round(img.width * scale)), max(h, round(img.height * scale))), Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def wrap(words: list[str], font: ImageFont.FreeTypeFont, width: float) -> list[list[str]]:
    lines: list[list[str]] = [[]]
    for word in words:
        if lines[-1] and font.getlength(" ".join(lines[-1] + [word])) > width:
            lines.append([])
        lines[-1].append(word)
    return lines


def fit(words: list[str], width: float, height: float, max_size: int) -> tuple[ImageFont.FreeTypeFont, list[list[str]]]:
    """The biggest font whose wrapped lines fill the box without overflowing it."""
    for size in range(max_size, 20, -2):
        font = ImageFont.truetype(str(FONT), size)
        lines = wrap(words, font, width)
        if len(lines) * size * LINE_HEIGHT <= height and all(font.getlength(" ".join(ln)) <= width for ln in lines):
            return font, lines
    font = ImageFont.truetype(str(FONT), 20)
    return font, wrap(words, font, width)


def _scrim(size: tuple[int, int], platform: Platform) -> Image.Image:
    """Opacity mask that darkens the picture behind the text and fades out smoothly."""
    w, h = size
    if platform.align == "left":
        ramp = Image.linear_gradient("L").rotate(90)  # dark at the left edge, clear at the right
        return ramp.transpose(Image.FLIP_LEFT_RIGHT).resize(size).point(lambda v: int(v * 0.85))
    _, top, _, bottom = platform.box
    mask = Image.new("L", size, 40)
    ImageDraw.Draw(mask).rectangle([0, int(top * h), w, int(bottom * h)], fill=165)
    small = mask.resize((w // 8, h // 8)).filter(ImageFilter.GaussianBlur(h // 8 * 0.07))
    return small.resize(size, Image.BICUBIC)


def _key(word: str) -> str:
    return re.sub(r"[^\w%$]", "", word).upper()


def draw_thumbnail(bg: Image.Image, text: str, accent: str, platform: Platform) -> Image.Image:
    w, h = platform.size
    img = cover(bg, w, h)
    img = ImageEnhance.Contrast(ImageEnhance.Color(img).enhance(1.25)).enhance(1.1)
    img = Image.composite(Image.new("RGB", (w, h), BLACK), img, _scrim((w, h), platform))

    left, top, right, bottom = (f * s for f, s in zip(platform.box, (w, h, w, h)))
    words = text.upper().split()
    font, lines = fit(words, right - left, bottom - top, int(platform.max_font * h))
    accents = {_key(a) for a in accent.split()} - {""}
    draw = ImageDraw.Draw(img)
    step = font.size * LINE_HEIGHT
    y = (top + bottom - step * len(lines)) / 2
    stroke = max(3, font.size // 16)
    for line in lines:
        x = left if platform.align == "left" else (w - font.getlength(" ".join(line))) / 2
        for word in line:
            draw.text((x, y), word, font=font, fill=YELLOW if _key(word) in accents else WHITE,
                      stroke_width=stroke, stroke_fill=BLACK)
            x += font.getlength(word + " ")
        y += step
    return img


def write_thumbnails(hooks: list[dict], sources: list[Path], out_dir: Path, work: Path) -> None:
    """One image per platform and hook, plus hooks.txt. `sources` holds the footage of each scene, in order."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in PLATFORMS:  # a redo with fewer hooks must not leave old options behind
        for old in out_dir.glob(f"{p.name}-[0-9].jpg"):
            old.unlink()
    notes = []
    for n, hook in enumerate(hooks, 1):
        bg = background(sources[hook["scene"] - 1], work)
        notes += [f"Option {n}", f"  Hook on the image: {hook['text']}", f"  Post title: {hook['title']}"]
        for p in PLATFORMS:
            name = f"{p.name}-{n}.jpg"
            draw_thumbnail(bg, hook["text"], hook["accent"], p).save(out_dir / name, quality=90)
            notes.append(f"  {p.label}: {name}")
        notes.append("")
    (out_dir / "hooks.txt").write_text("\n".join(notes), encoding="utf-8")
    log.info("thumbnails: %d options for %d platforms in %s", len(hooks), len(PLATFORMS), out_dir)
