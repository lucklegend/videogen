import json

import pytest

from vidgen import script as script_module
from vidgen.media import GENERATED_CREDIT
from vidgen.pipeline import redo_upload_text
from vidgen.posting import (DESCRIPTION_BYTES, TAGS_CHARS, TITLE_CHARS, from_script, pick_post, pick_tags,
                            validate_post, write_upload_text, youtube_description)
from vidgen.script import validate

SCRIPT = {"title": "Why X Happens", "scenes": [
    {"narration": "X is odd.", "search": "blue x", "headline": "Odd"},
    {"narration": "It grows.", "search": "x growing", "headline": "Growth"}]}


def make_post(**changes):
    return {"title": "T", "opening": "O", "description": "D", "tags": ["one"], "hashtags": ["h"],
            "facebook": "F", **changes}


@pytest.fixture
def provider(monkeypatch):
    calls = []

    def install(answer):
        def fake(prompt):
            calls.append(prompt)
            return answer
        monkeypatch.setattr(script_module, "PROVIDERS", [script_module.Provider("fake", fake)])
        return calls
    return install


def test_tags_are_cleaned_and_unique():
    assert pick_tags(["#Tech Jobs", "tech jobs", "a, b", "", None, 'say "hi"', "x"]) == ["Tech Jobs", "a b", "say hi"]


def test_tags_stay_within_the_total_as_youtube_counts_it():
    tags = pick_tags([f"search phrase number {i}" for i in range(100)])
    assert len(",".join(f'"{t}"' for t in tags)) <= TAGS_CHARS
    assert len(tags) > 10


def test_long_title_is_cut_between_words():
    title = validate_post(make_post(title="word " * 40), SCRIPT)["title"]
    assert len(title) <= TITLE_CHARS and set(title.split()) == {"word"}
    assert len(validate_post(make_post(title="w" * 300), SCRIPT)["title"]) == TITLE_CHARS


@pytest.mark.parametrize("field", ["title", "description", "tags", "facebook"])
def test_missing_part_is_rejected(field):
    with pytest.raises(ValueError, match=field):
        validate_post(make_post(**{field: None}), SCRIPT)


def test_angle_brackets_go_and_paragraphs_stay():
    assert validate_post(make_post(description="a <b>\n\n\n\n c  d"), SCRIPT)["description"] == "a b\n\nc d"


def test_missing_opening_uses_the_first_line_of_narration():
    assert validate_post(make_post(opening=""), SCRIPT)["opening"] == "X is odd."


def test_long_description_keeps_hashtags_and_credits():
    text = youtube_description(make_post(description="Привет " * 2000), ["Photo by Иван"])
    assert len(text.encode("utf-8")) <= DESCRIPTION_BYTES
    assert text.startswith("O\n\nПривет") and text.endswith("#h\n\nFootage credits:\nPhoto by Иван")


def test_llm_text_is_used(provider):
    calls = provider(json.dumps(make_post(title="From LLM")))
    post, source = pick_post(SCRIPT)
    assert (post["title"], source) == ("From LLM", "fake")
    assert "2. It grows." in calls[0]


def test_saved_text_wins_and_survives_validate(provider):
    calls = provider("{}")
    post, source = pick_post(validate({**SCRIPT, "post": make_post(title="Mine")}))
    assert (post["title"], source, calls) == ("Mine", "script", [])


def test_falls_back_to_the_script(provider):
    calls = provider('{"title": "only a title"}')
    assert pick_post(SCRIPT) == (from_script(SCRIPT), "headlines")
    assert len(calls) == 1
    pick_post(SCRIPT, use_llm=False)
    assert len(calls) == 1


def test_fallback_works_without_headlines():
    s = {"title": "T", "scenes": [{"narration": "n", "search": "", "headline": ""}]}
    assert from_script(s)["description"] == "T"


def test_upload_file_has_every_block_and_each_credit_once(tmp_path):
    out = tmp_path / "upload.txt"
    hooks = [{"text": "WHY?", "title": "T"}, {"text": "HOW?", "title": "Other"}]
    write_upload_text(out, make_post(tags=["one", "two"]), hooks, ["Clip by A", "Clip by A"])
    text = out.read_text(encoding="utf-8")
    assert "one, two" in text and "Option 2: HOW?" in text
    assert text.count("Clip by A") == 2  # once for YouTube, once for Facebook
    assert text.endswith("OTHER TITLES TO TRY =====\n\nOther\n")


def test_redo_keeps_hooks_and_reads_credits(tmp_path, provider):
    provider(json.dumps(make_post(title="New")))
    hooks = [{"text": "Mine", "accent": "", "title": "H", "scene": 1}]
    (tmp_path / "script.json").write_text(json.dumps({**SCRIPT, "hooks": hooks, "post": make_post(title="Old")}))
    (tmp_path / "credits.txt").write_text("Scene 1: Видео by A\nMusic: m\n", encoding="utf-8")
    text = redo_upload_text(tmp_path).read_text(encoding="utf-8")
    saved = json.loads((tmp_path / "script.json").read_bytes())
    assert (saved["hooks"], saved["post"]["title"]) == (hooks, "New")
    assert "Footage credits:\nВидео by A" in text and "Music" not in text and "Option 1: Mine" in text


def test_redo_leaves_generated_backgrounds_out_of_the_credits(tmp_path, provider):
    provider(json.dumps(make_post()))
    (tmp_path / "script.json").write_text(json.dumps(SCRIPT))
    (tmp_path / "credits.txt").write_text(f"Scene 1: Clip by A\nScene 2: {GENERATED_CREDIT}\nMusic: m\n", encoding="utf-8")
    text = redo_upload_text(tmp_path).read_text(encoding="utf-8")
    assert "Clip by A" in text and GENERATED_CREDIT not in text
