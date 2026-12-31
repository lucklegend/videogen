"""Thumbnail hooks: short lines that earn the click, each with a matching post title and a scene to show behind it.

[{"text": "0 INTERVIEWS", "accent": "0", "title": "Why Nobody Is Hiring Developers", "scene": 1}, ...]

Hooks already in the script are used as they are. Otherwise an LLM writes them, and the scene headlines are the
offline fallback.
"""
import re
from typing import Optional

from .script import ask_llm

COUNT = 3  # options per platform, enough to A/B test
MAX_WORDS = 6
MAX_CHARS = 36

PROMPT = """You write thumbnail hooks for short videos on YouTube and Facebook.

Video title: {title}
Scenes:
{scenes}

Write {count} thumbnail hooks for this video, best first. Each takes a DIFFERENT angle, for example a surprising
number, a question the viewer is afraid to ask, a common belief that is wrong, or what it costs to ignore this.

Rules:
- "text" is 2-4 words (never more than {max_words}), readable in half a second on a phone. No emojis, no hashtags.
- Open a curiosity gap: raise the question, don't give the answer. Don't just repeat the video title.
- Only promise what the scenes really say. No invented numbers, no claims the video doesn't back up.
- "accent" is the 1-2 words copied from "text" that carry the punch. They get a highlight colour.
- "title" is the post title to go with it, under 70 characters. It adds to "text" instead of repeating it.
- "scene" is the number of the scene whose footage fits best behind the text. Use a different scene for each hook.

Return ONLY JSON, no markdown fences:
{{"hooks": [{{"text": "...", "accent": "...", "title": "...", "scene": 1}}]}}"""


def _clean(value) -> str:
    return " ".join(str(value or "").split())


def _scene_number(value, count: int) -> Optional[int]:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= count else None


def validate_hooks(raw, script: dict) -> list[dict]:
    """Keep the usable hooks. Raises ValueError if there are none."""
    count = len(script["scenes"])
    hooks: list[dict] = []
    used: set[int] = set()
    for h in raw if isinstance(raw, list) else []:
        if not isinstance(h, dict):
            continue
        text = _clean(h.get("text"))
        if not re.search(r"\w", text) or len(text.split()) > MAX_WORDS or len(text) > MAX_CHARS:
            continue
        scene = _scene_number(h.get("scene"), count)
        if scene is None or scene in used:  # a different picture behind each option, while there are scenes left
            scene = next((n for n in range(1, count + 1) if n not in used), scene or 1)
        used.add(scene)
        hooks.append({"text": text, "accent": _clean(h.get("accent")),
                      "title": _clean(h.get("title")) or script["title"], "scene": scene})
    if not hooks:
        raise ValueError("no usable hooks")
    return hooks[:COUNT]


def from_headlines(script: dict) -> list[dict]:
    """Offline fallback: the scene headlines are already short and punchy."""
    raw = [{"text": s["headline"], "scene": i} for i, s in enumerate(script["scenes"], 1)]
    try:
        return validate_hooks(raw, script)
    except ValueError:
        words = script["title"].split()[:MAX_WORDS]
        return [{"text": " ".join(words)[:MAX_CHARS].strip(), "accent": "", "title": script["title"], "scene": 1}]


def pick_hooks(script: dict, use_llm: bool = True, only: Optional[str] = None) -> tuple[list[dict], str]:
    """Returns the hooks and where they came from."""
    if script.get("hooks"):
        try:
            return validate_hooks(script["hooks"], script), "script"
        except ValueError:
            pass
    if use_llm:
        scenes = "\n".join(f"{i}. {s['narration']} (footage: {s['search']})" for i, s in enumerate(script["scenes"], 1))
        prompt = PROMPT.format(title=script["title"], scenes=scenes, count=COUNT, max_words=MAX_WORDS)
        answer = ask_llm(prompt, lambda data: validate_hooks(data.get("hooks"), script), only=only, what="hooks")
        if answer:
            return answer
    return from_headlines(script), "headlines"
