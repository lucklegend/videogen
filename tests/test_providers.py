"""Which LLM providers run. A paid one may run only when it is named."""
import json
from types import SimpleNamespace

import pytest

from vidgen import script
from vidgen.hooks import pick_hooks
from vidgen.posting import pick_post

SCRIPT = {"title": "T", "scenes": [{"narration": "n", "search": "s", "headline": "h"}]}
HOSTS = {"anthropic": "api.anthropic.com", "openai": "api.openai.com",
         "gemini": "generativelanguage.googleapis.com", "ollama": "localhost", "pollinations": "text.pollinations.ai"}


@pytest.fixture
def asked(monkeypatch):
    """Sets every LLM key and makes every request fail. Returns the providers that were asked, in order."""
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(key, "SECRET")
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    names = []

    def fake_post(url, **kwargs):
        names.append(next(name for name, host in HOSTS.items() if host in url))
        raise script.requests.ConnectionError("down")

    monkeypatch.setattr(script.requests, "post", fake_post)
    return names


@pytest.mark.parametrize("step", [
    lambda: script.write_script("black holes", 60),
    lambda: pick_hooks(dict(SCRIPT)),
    lambda: pick_post(dict(SCRIPT)),
], ids=["script", "hooks", "upload text"])
def test_only_free_providers_run_by_default_even_with_paid_keys_set(asked, step):
    step()
    assert asked == ["ollama", "pollinations"]


@pytest.mark.parametrize("name", HOSTS)
def test_a_named_provider_is_the_only_one_asked(asked, name):
    result, source = script.write_script("black holes", 60, only=name)
    assert asked == [name]
    assert source == "template"


def test_pollinations_writes_the_script_when_ollama_is_down(monkeypatch):
    def fake_post(url, **kwargs):
        if HOSTS["pollinations"] not in url:
            raise script.requests.ConnectionError("down")
        return SimpleNamespace(raise_for_status=lambda: None,
                               json=lambda: {"choices": [{"message": {"content": json.dumps(SCRIPT)}}]})

    monkeypatch.setattr(script.requests, "post", fake_post)
    assert script.write_script("black holes", 60) == (SCRIPT, "pollinations")
