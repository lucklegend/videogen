import json

import pytest

from vidgen import script as script_module
from vidgen.hooks import MAX_CHARS, from_headlines, pick_hooks, validate_hooks
from vidgen.script import validate


def make_script(scenes=4, **extra):
    return {"title": "Why X Happens", "scenes": [
        {"narration": f"n{i}", "search": "q", "headline": f"Head {i}"} for i in range(1, scenes + 1)], **extra}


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


def test_drops_unusable_hooks():
    raw = ["nope", {"text": ""}, {"text": "?!"}, {"text": "one two three four five six seven"},
           {"text": "x" * (MAX_CHARS + 1)}, {"text": "  Zero \n interviews ", "scene": 2}]
    assert validate_hooks(raw, make_script()) == [
        {"text": "Zero interviews", "accent": "", "title": "Why X Happens", "scene": 2}]


@pytest.mark.parametrize("raw", [None, {}, "text", [], [{"text": ""}]])
def test_raises_without_usable_hooks(raw):
    with pytest.raises(ValueError):
        validate_hooks(raw, make_script())


def test_scenes_are_in_range_and_not_repeated():
    raw = [{"text": "a", "scene": 2}, {"text": "b", "scene": "2"}, {"text": "c", "scene": 99}]
    assert [h["scene"] for h in validate_hooks(raw, make_script())] == [2, 1, 3]


def test_scene_repeats_only_when_scenes_run_out():
    raw = [{"text": "a"}, {"text": "b"}, {"text": "c", "scene": 0}]
    assert [h["scene"] for h in validate_hooks(raw, make_script(scenes=1))] == [1, 1, 1]


def test_llm_hooks_are_used(provider):
    calls = provider(json.dumps({"hooks": [{"text": "Zero calls", "accent": "zero", "title": "T", "scene": 3}]}))
    hooks, source = pick_hooks(make_script())
    assert (hooks[0]["text"], hooks[0]["scene"], source) == ("Zero calls", 3, "fake")
    assert "3. n3" in calls[0]


def test_hooks_in_the_script_win_and_survive_validate(provider):
    calls = provider("{}")
    s = validate(make_script(hooks=[{"text": "Mine"}]))
    hooks, source = pick_hooks(s)
    assert (hooks[0]["text"], source, calls) == ("Mine", "script", [])


def test_no_llm_call_when_not_allowed(provider):
    calls = provider("{}")
    hooks, source = pick_hooks(make_script(), use_llm=False)
    assert ([h["text"] for h in hooks], source, calls) == (["Head 1", "Head 2", "Head 3"], "headlines", [])


def test_bad_llm_answer_falls_back_to_headlines(provider):
    provider('{"hooks": []}')
    assert pick_hooks(make_script())[1] == "headlines"


def test_title_is_used_when_there_are_no_headlines():
    s = make_script()
    for scene in s["scenes"]:
        scene["headline"] = ""
    assert from_headlines(s)[0]["text"] == "Why X Happens"
