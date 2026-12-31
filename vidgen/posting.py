"""The text to paste when uploading by hand: title, description, tags, hooks and a Facebook caption.

{"title": "...", "opening": "...", "description": "...", "tags": ["..."], "hashtags": ["..."], "facebook": "..."}

Text already in the script is used as it is. Otherwise an LLM writes it, and the script itself is the offline fallback.
"""
import re
from pathlib import Path
from typing import Optional

from .script import ask_llm

# YouTube's limits: https://developers.google.com/youtube/v3/docs/videos
TITLE_CHARS = 100
DESCRIPTION_BYTES = 5000
TAGS_CHARS = 500
TAG_CHARS = 100
MAX_HASHTAGS = 5

PROMPT = """You write the upload text for a short video on YouTube and Facebook.

Working title: {title}
Narration:
{scenes}

Rules:
- Only promise what the narration really says. No invented numbers, links, names or offers.
- "title": under 70 characters, the main search phrase near the start, a reason to click. No all caps, no emojis.
- "opening": one sentence under 120 characters that hooks the reader. It is the first line of the description,
  the only part people see before "more".
- "description": 2 short paragraphs for YouTube that add to the opening without repeating it, using the words
  people would search for. End with a question that invites comments. No hashtags.
- "tags": 12-15 YouTube search phrases, most specific first, without "#".
- "hashtags": 3-5 single words or joined words, without "#". Not "shorts" or "reels".
- "facebook": a Facebook caption of 2-4 short lines. The first line is a hook, the last a question. No hashtags.

Return ONLY JSON, no markdown fences:
{{"title": "...", "opening": "...", "description": "...", "tags": ["..."], "hashtags": ["..."], "facebook": "..."}}"""


def _text(value) -> str:
    """Tidy text that keeps its line breaks. YouTube rejects < and >."""
    text = re.sub(r"[<>]", "", value) if isinstance(value, str) else ""
    lines = [" ".join(line.split()) for line in text.strip().splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def _line(value) -> str:
    return " ".join(_text(value).split())


def _shorten(text: str, fits) -> str:
    """Drop words from the end until it fits, or characters if a single word is too long."""
    while text and not fits(text):
        head = text.rstrip().rsplit(None, 1)[0]
        text = head if head != text.rstrip() else text[:-1]
    return text.rstrip()


def pick_tags(raw) -> list[str]:
    """Unique tags within YouTube's total. It counts the commas, and quotes around tags that contain spaces."""
    out: list[str] = []
    seen: set[str] = set()
    total = 0
    for item in raw if isinstance(raw, list) else []:
        tag = " ".join(re.sub(r'[#,"]', " ", _line(item)).split())
        cost = len(tag) + (2 if " " in tag else 0) + (1 if out else 0)
        if not 1 < len(tag) <= TAG_CHARS or tag.casefold() in seen or total + cost > TAGS_CHARS:
            continue
        seen.add(tag.casefold())
        out.append(tag)
        total += cost
    return out


def _hashtags(raw) -> list[str]:
    tags = [re.sub(r"\W", "", _line(item)) for item in (raw if isinstance(raw, list) else [])]
    return list({t.casefold(): t for t in tags if t}.values())[:MAX_HASHTAGS]


def validate_post(raw, script: dict) -> dict:
    """A complete post. Raises ValueError if a part that must be written is missing."""
    if not isinstance(raw, dict):
        raise ValueError("post is not an object")
    post = {"title": _shorten(_line(raw.get("title")), lambda t: len(t) <= TITLE_CHARS),
            "opening": _line(raw.get("opening")), "description": _text(raw.get("description")),
            "tags": pick_tags(raw.get("tags")), "hashtags": _hashtags(raw.get("hashtags")),
            "facebook": _text(raw.get("facebook"))}
    missing = [k for k in ("title", "description", "tags", "facebook") if not post[k]]
    if missing:
        raise ValueError(f"post has no {', '.join(missing)}")
    post["opening"] = post["opening"] or _line(script["scenes"][0]["narration"])
    return post


def from_script(script: dict) -> dict:
    """Offline fallback, made only of what the script already says."""
    scenes = script["scenes"]
    title = _line(str(script["title"])) or "Untitled"
    opening = _line(scenes[0]["narration"])
    points = [s["headline"] for s in scenes[1:] if s["headline"]]
    body = "In this video:\n" + "\n".join(f"- {p}" for p in points) if points else title
    return validate_post({"title": title, "opening": opening, "description": body,
                          "tags": [title] + [s["search"] for s in scenes] + ["explainer"],
                          "facebook": f"{title}\n\n{opening}"}, script)


def pick_post(script: dict, use_llm: bool = True, only: Optional[str] = None) -> tuple[dict, str]:
    """Returns the upload text and where it came from."""
    if script.get("post"):
        try:
            return validate_post(script["post"], script), "script"
        except ValueError:
            pass
    if use_llm:
        scenes = "\n".join(f"{i}. {s['narration']}" for i, s in enumerate(script["scenes"], 1))
        answer = ask_llm(PROMPT.format(title=script["title"], scenes=scenes),
                         lambda data: validate_post(data, script), only=only, what="post")
        if answer:
            return answer
    return from_script(script), "headlines"


def youtube_description(post: dict, credits: list[str]) -> str:
    """Opening, body, hashtags, then credits. If it is too long the body gives way, because licences need the credits."""
    tail = [" ".join(f"#{t}" for t in post["hashtags"])]
    if credits:
        tail.append("Footage credits:\n" + _text("\n".join(credits)))

    def build(body: str) -> str:
        return "\n\n".join(part for part in [post["opening"], body, *tail] if part)

    body = post["description"]
    while body and len(build(body).encode("utf-8")) > DESCRIPTION_BYTES:
        body = body[:-1].rstrip()
    return build(body)


def write_upload_text(path: Path, post: dict, hooks: list[dict], credits: list[str]) -> None:
    """One text file with a block to copy for each field."""
    credits = list(dict.fromkeys(credits))
    hashtags = " ".join(f"#{t}" for t in post["hashtags"])
    facebook = "\n\n".join(part for part in [
        post["facebook"], hashtags, "Footage credits:\n" + "\n".join(credits) if credits else ""] if part)
    other_titles = [t for t in dict.fromkeys(h["title"] for h in hooks) if t != post["title"]]
    blocks = [
        ("YOUTUBE - TITLE", post["title"]),
        ("YOUTUBE - DESCRIPTION", youtube_description(post, credits)),
        ("YOUTUBE - TAGS (Show more > Tags)", ", ".join(post["tags"])),
        ("FACEBOOK - CAPTION", facebook),
        ("HOOKS (text on the images in thumbnails/)",
         "\n".join(f"Option {n}: {h['text']}" for n, h in enumerate(hooks, 1))),
        ("OTHER TITLES TO TRY", "\n".join(other_titles)),
    ]
    path.write_text("\n\n\n".join(f"===== {name} =====\n\n{text}" for name, text in blocks if text) + "\n",
                    encoding="utf-8")
