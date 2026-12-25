import json
from pathlib import Path

import pytest

from vidgen.script import _extract_json, _template, validate

EXAMPLE = Path(__file__).parent.parent / "examples" / "ocean-salty.json"


def scene(narration, **extra):
    return {"narration": narration, **extra}


def test_validate_drops_scenes_without_usable_narration():
    script = {"title": "T", "scenes": [
        scene("keep me"), {"search": "no narration"}, scene(""), scene("   \n\t "), scene("also kept")]}
    result = validate(script)
    assert [s["narration"] for s in result["scenes"]] == ["keep me", "also kept"]


def test_validate_raises_when_no_scenes_are_left():
    with pytest.raises(ValueError):
        validate({"title": "T", "scenes": [scene(""), scene("  ")]})


def test_validate_raises_when_scenes_key_is_missing():
    with pytest.raises(ValueError):
        validate({"title": "T"})


def test_validate_collapses_whitespace_and_newlines():
    result = validate({"scenes": [scene("  one   two\n\nthree\tfour  ")]})
    assert result["scenes"][0]["narration"] == "one two three four"


def test_validate_coerces_non_string_narration():
    result = validate({"scenes": [scene(42)]})
    assert result["scenes"][0]["narration"] == "42"


def test_validate_defaults_search_to_title_and_headline_to_empty():
    result = validate({"title": "Deep Sea", "scenes": [scene("x")]})
    assert result["scenes"][0]["search"] == "Deep Sea"
    assert result["scenes"][0]["headline"] == ""


def test_validate_keeps_existing_search_and_headline():
    result = validate({"title": "T", "scenes": [scene("x", search="waves", headline="Big")]})
    assert result["scenes"][0]["search"] == "waves"
    assert result["scenes"][0]["headline"] == "Big"


def test_validate_title_defaults_to_untitled():
    assert validate({"scenes": [scene("x")]})["title"] == "Untitled"


def test_example_script_passes_validate_and_keeps_every_field():
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    result = validate(json.loads(EXAMPLE.read_text(encoding="utf-8")))
    assert result["title"] == raw["title"]
    assert len(result["scenes"]) == len(raw["scenes"])
    for got, want in zip(result["scenes"], raw["scenes"]):
        assert got["search"] == want["search"]
        assert got["headline"] == want["headline"]


def test_extract_json_plain():
    assert _extract_json('{"a": 1}') == {"a": 1}


def test_extract_json_inside_code_fence():
    assert _extract_json('```json\n{"a": 1}\n```') == {"a": 1}


def test_extract_json_with_prose_around():
    assert _extract_json('Here you go:\n{"a": {"b": 2}}\nHope that helps!') == {"a": {"b": 2}}


def test_extract_json_without_json_raises():
    with pytest.raises(ValueError):
        _extract_json("sorry, I cannot do that")


def test_template_scene_count_follows_n_with_minimum_of_three():
    assert len(_template("topic", 1)["scenes"]) == 3
    assert len(_template("topic", 10)["scenes"]) == 6


def test_template_title_and_search():
    result = _template("how do tides work?!", 3)
    assert result["title"] == "How Do Tides Work"
    assert all(s["search"] == "tides work" for s in result["scenes"])


def test_template_search_falls_back_to_topic_when_no_long_words():
    assert _template("a to b", 3)["scenes"][0]["search"] == "a to b"


def test_template_passes_validate():
    result = validate(_template("black holes", 5))
    assert len(result["scenes"]) == 5


def test_validate_drops_scenes_with_nothing_to_speak():
    out = validate({"scenes": [{"narration": "..."}, {"narration": "Море"}, {"narration": "?! -"}, {"narration": "42"}]})
    assert [s["narration"] for s in out["scenes"]] == ["Море", "42"]


def test_validate_rejects_script_with_only_punctuation():
    with pytest.raises(ValueError, match="no scenes"):
        validate({"scenes": [{"narration": "..."}]})
